#!/usr/bin/env bash
# Stage ZeroControl for scripts/pack-deb.sh, which exports STAGE,
# INSTALL_PREFIX, APP_INSTALL_DIR and PKG_NAME and already creates the
# APPLaunch directories, the icon and the launcher entry.
set -euo pipefail

# The packaging directory sits at app/packaging, one level below the repo
# root, so CI can find it; the Python package is at the root.
APP_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PKG_DIR="$APP_SRC/app/packaging"

install -d -m 0755 \
    "$STAGE/usr/lib/systemd/system" \
    "$STAGE/usr/lib/udev/rules.d" \
    "$STAGE/usr/lib/$PKG_NAME"

# The Python package, copied once, without bytecode.
cp -R "$APP_SRC/zerocontrol" "$STAGE$APP_INSTALL_DIR/zerocontrol"
find "$STAGE$APP_INSTALL_DIR" -name '__pycache__' -type d -prune -exec rm -rf {} +

# Entry point for the launcher and for the service. With no arguments it runs
# the mapper. If the user starts it while the service already owns the
# gamepads, it says so instead of adding a second mapper and a second virtual
# keyboard. INVOCATION_ID is set by systemd, so a start by the service itself
# always gets past this check.
cat > "$STAGE$INSTALL_PREFIX/bin/$PKG_NAME" <<EOF
#!/bin/sh
if [ \$# -eq 0 ] && [ -z "\${INVOCATION_ID:-}" ] && systemctl is-active --quiet $PKG_NAME.service 2>/dev/null; then
    echo "$PKG_NAME: already running (systemctl status $PKG_NAME)"
    exit 0
fi
exec env PYTHONPATH="$APP_INSTALL_DIR" python3 -m zerocontrol "\$@"
EOF
chmod 0755 "$STAGE$INSTALL_PREFIX/bin/$PKG_NAME"

# usr/lib/systemd/system is the current unit path and the one the store's
# install-path policy prefers.
install -m 0644 "$PKG_DIR/zerocontrol.service" "$STAGE/usr/lib/systemd/system/$PKG_NAME.service"
install -m 0644 "$PKG_DIR/zerocontrol.rules" "$STAGE/usr/lib/udev/rules.d/60-$PKG_NAME-uinput.rules"
# The modules-load file stays under the package directory. postinst copies it
# to /etc/modules-load.d, because the store does not allow a package to install
# files straight into that shared directory.
install -m 0644 "$PKG_DIR/zerocontrol.modules.conf" "$STAGE/usr/lib/$PKG_NAME/$PKG_NAME.modules.conf"
