#!/bin/bash
# Gera o pacote .deb do TurBoy2.   Uso: packaging/build_deb.sh <versão> [pasta-de-saída]
#   ex.: packaging/build_deb.sh 75   ->   ./turboy2_75_all.deb
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
VERSION="${1:?informe a versão (ex.: 75)}"
OUT="${2:-$ROOT}"
# shellcheck source=project.conf
source packaging/project.conf

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/usr/lib/$PKG_NAME"

# --- código (somente o que o programa usa) ---
install -d "$APP" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/share/doc/$PKG_NAME" "$STAGE/DEBIAN"
cp -r ./*.py engine requirements.txt README.md "$APP/"
find "$APP" -name __pycache__ -type d -prune -exec rm -rf {} +
touch "$APP/PACKAGED"                     # marca: instalado pelo pacote (ver paths.py)

# --- comando, menu, ícones ---
install -m 755 packaging/turboy2.sh "$STAGE/usr/bin/$PKG_NAME"
install -m 644 packaging/turboy2.desktop "$STAGE/usr/share/applications/$PKG_NAME.desktop"
install -D -m 644 packaging/icons/turboy2.svg "$STAGE/usr/share/icons/hicolor/scalable/apps/$PKG_NAME.svg"
for n in 16 24 32 48 64 128 256 512; do
    install -D -m 644 "packaging/icons/turboy2_$n.png" "$STAGE/usr/share/icons/hicolor/${n}x${n}/apps/$PKG_NAME.png"
done

# --- documentação / copyright ---
cat > "$STAGE/usr/share/doc/$PKG_NAME/copyright" <<COPY
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: TurBoy2
Source: ${PKG_HOMEPAGE:-unknown}

Files: *
Copyright: TurBoy2 authors
License: ${PKG_LICENSE}
COPY
printf 'turboy2 (%s) stable; urgency=medium\n\n  * Build %s.\n\n -- %s  %s\n' \
    "$VERSION" "$VERSION" "$PKG_MAINTAINER" "$(date -R)" | gzip -9n > "$STAGE/usr/share/doc/$PKG_NAME/changelog.gz"

# --- controle ---
SIZE=$(du -sk "$STAGE/usr" | cut -f1)
cat > "$STAGE/DEBIAN/control" <<CTRL
Package: $PKG_NAME
Version: $VERSION
Architecture: all
Maintainer: $PKG_MAINTAINER
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-venv, ffmpeg, wget
Recommends: ffmpegthumbnailer, mediainfo, aria2, gstreamer1.0-libav, gstreamer1.0-plugins-bad
Section: $PKG_SECTION
Priority: optional
${PKG_HOMEPAGE:+Homepage: $PKG_HOMEPAGE}
Description: $PKG_SHORT_DESC
 TurBoy2 downloads videos, audio and entire websites, with built-in
 mechanisms to avoid being blocked by servers on high download volumes.
 Runs in the terminal; configuration is kept in ~/.config/turboy2.
CTRL
sed -i '/^$/d' "$STAGE/DEBIAN/control"; echo >> "$STAGE/DEBIAN/control"
install -m 755 packaging/postinst packaging/prerm "$STAGE/DEBIAN/"

find "$STAGE" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group --build "$STAGE" "$OUT/${PKG_NAME}_${VERSION}_all.deb" >/dev/null
echo "OK: $OUT/${PKG_NAME}_${VERSION}_all.deb"
