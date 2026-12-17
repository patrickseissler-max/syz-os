#!/bin/bash
# Baut das SyZ-OS-Live-ISO (laeuft als root in einem Debian-13-Container)
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
SRC=$(cd "$(dirname "$0")" && pwd)

sed -i 's/^Components: .*/Components: main contrib non-free non-free-firmware/' /etc/apt/sources.list.d/debian.sources
dpkg --add-architecture i386
apt-get update
apt-get install -y live-build librsvg2-bin wget ca-certificates python3-pyqt6 fonts-noto-core qt6-translations-l10n

PACKAGES="
kde-plasma-desktop sddm sddm-theme-breeze plasma-nm plasma-pa powerdevil bluedevil kscreen
plasma-systemmonitor pciutils plasma-firewall ufw plasma-discover plasma-discover-backend-flatpak
plasma-discover-backend-fwupd flatpak fwupd xdg-desktop-portal-kde xdg-user-dirs
dolphin konsole kate kcalc gwenview kde-spectacle okular ark partitionmanager kinfocenter
thunderbird thunderbird-l10n-de vlc timeshift inkscape
unattended-upgrades network-manager wpasupplicant wireless-regdb bluez usb-modeswitch
udisks2 ntfs-3g exfatprogs dosfstools gettext keyd zstd
print-manager cups system-config-printer printer-driver-all ipp-usb sane-airscan simple-scan
calamares calamares-settings-debian plymouth plymouth-themes
locales task-german task-german-desktop task-german-kde-desktop
pipewire-audio fonts-noto-core fonts-noto-color-emoji fonts-liberation
firmware-linux firmware-linux-nonfree firmware-misc-nonfree firmware-amd-graphics
firmware-intel-graphics firmware-intel-misc firmware-intel-sound firmware-sof-signed
firmware-iwlwifi firmware-realtek firmware-atheros firmware-brcm80211 firmware-mediatek
intel-microcode amd64-microcode mesa-vulkan-drivers mesa-va-drivers intel-media-va-driver
xserver-xorg-video-all python3-pyqt6 python3-pymupdf steam-devices kdialog wget
systemd-timesyncd kde-cli-tools qt6-translations-l10n
python3-gi gir1.2-flatpak-1.0 hdparm efibootmgr apt-utils
libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-plasma libreoffice-kf6
"

MISSING=""
for p in $PACKAGES wine wine64 wine32:i386 winetricks; do
  apt-cache show "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"
done
if [ -n "$MISSING" ]; then
  echo "FEHLENDE PAKETE:$MISSING"
  exit 1
fi

rm -rf "$SRC/build" "$SRC/out"
mkdir -p "$SRC/build" "$SRC/out"
cd "$SRC/build"

lb config noauto \
  --distribution trixie \
  --architectures amd64 \
  --binary-images iso-hybrid \
  --archive-areas "main contrib non-free non-free-firmware" \
  --debian-installer none \
  --firmware-chroot true \
  --firmware-binary true \
  --iso-volume SYZOS \
  --iso-application "SyZ OS" \
  --bootappend-live "boot=live components quiet splash locales=de_DE.UTF-8 keyboard-layouts=de timezone=Europe/Berlin utc=no noeject noprompt loglevel=3 hostname=syz-os username=syz user-fullname=SyZ"

# Startmenue des Sticks: ohne Nachfrage starten, Notfallmodus nur auf Tastendruck
BL=config/bootloaders
mkdir -p $BL
cp -a /usr/share/live/build/bootloaders/. $BL/
for f in $(grep -rlIE 'Debian|Live system' $BL); do
  sed -i -e 's/Debian GNU\/Linux/SyZ OS/g' -e 's/Debian Live/SyZ OS/g' -e 's/Live system/SyZ OS/g' "$f"
done
grep -rnIE 'Debian|Linux' $BL | head -n 40 || true
find $BL | sort
test -f $BL/grub-pc/config.cfg
printf '\nset timeout_style=hidden\nset timeout=1\n' >> $BL/grub-pc/config.cfg
for f in $(grep -RlE '^[[:space:]]*timeout[[:space:]]' $BL/isolinux $BL/syslinux_common); do
  sed -i 's/^\([[:space:]]*timeout[[:space:]]\+\).*/\110/' "$f"
done
test -e $BL/isolinux/isolinux.cfg
printf '\nmenu hidden\n' >> $BL/isolinux/isolinux.cfg
LOGOINNER=$(sed '1d;$d' "$SRC/logo.svg")
for f in $(find $BL -name 'splash.svg*'); do
  rm -f "$f"
  cat > "$f" <<EOF
<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480">
<rect width="640" height="480" fill="#0b1020"/>
<svg x="256" y="40" width="128" height="128" viewBox="0 0 512 512">$LOGOINNER</svg>
</svg>
EOF
done

mkdir -p config/package-lists config/hooks/normal
echo $PACKAGES | tr ' ' '\n' > config/package-lists/syz.list.chroot

INC=config/includes.chroot_after_packages
mkdir -p $INC/usr/share/icons/hicolor/scalable/apps $INC/usr/share/wallpapers/syz $INC/usr/share/syz
mkdir -p $INC/etc/skel/Desktop $INC/etc/skel/Downloads $INC/etc/skel/Fotos $INC/etc/skel/Videos $INC/etc/skel/Dokumente $INC/etc/skel/Musik $INC/etc/skel/.config
mkdir -p $INC/etc/xdg/autostart $INC/etc/apt/apt.conf.d $INC/etc/flatpak/remotes.d $INC/etc/sddm.conf.d $INC/usr/local/bin $INC/usr/share/applications

# Logo und Hintergrundbild
cp "$SRC/logo.svg" $INC/usr/share/icons/hicolor/scalable/apps/syz-logo.svg
# Startknopf: Logo auf abgerundetem Viereck, damit man ihn als Knopf erkennt
{ echo '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">'
  echo '<rect x="20" y="20" width="472" height="472" rx="110" fill="#ffffff" fill-opacity="0.10" stroke="#ffffff" stroke-opacity="0.9" stroke-width="16"/>'
  echo '<g transform="translate(70,88) scale(0.725)">'
  sed '1d;$d' "$SRC/logo.svg"
  echo '</g></svg>'; } > $INC/usr/share/icons/hicolor/scalable/apps/syz-start.svg
cat > $INC/usr/share/icons/hicolor/scalable/apps/syz-zahnrad.svg <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><path fill="#dfe3e8" fill-rule="evenodd" d="M53.56 27.63 L59.76 28.37 L59.76 35.63 L53.56 36.37 L50.34 44.16 L54.20 49.07 L49.07 54.20 L44.16 50.34 L36.37 53.56 L35.63 59.76 L28.37 59.76 L27.63 53.56 L19.84 50.34 L14.93 54.20 L9.80 49.07 L13.66 44.16 L10.44 36.37 L4.24 35.63 L4.24 28.37 L10.44 27.63 L13.66 19.84 L9.80 14.93 L14.93 9.80 L19.84 13.66 L27.63 10.44 L28.37 4.24 L35.63 4.24 L36.37 10.44 L44.16 13.66 L49.07 9.80 L54.20 14.93 L50.34 19.84 Z M23.00 32.00 a9 9 0 1 0 18 0 a9 9 0 1 0 -18 0 Z"/></svg>
EOF
rsvg-convert -w 160 -h 160 "$SRC/logo.svg" -o $INC/usr/share/syz/logo.png
cat > /tmp/wallpaper.svg <<EOF
<svg xmlns="http://www.w3.org/2000/svg" width="3840" height="2160" viewBox="0 0 3840 2160">
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0b1020"/><stop offset="1" stop-color="#05070d"/></linearGradient>
<radialGradient id="a" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#2dd4bf" stop-opacity="0.45"/><stop offset="1" stop-color="#2dd4bf" stop-opacity="0"/></radialGradient>
<radialGradient id="b" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#6366f1" stop-opacity="0.40"/><stop offset="1" stop-color="#6366f1" stop-opacity="0"/></radialGradient>
</defs>
<rect width="3840" height="2160" fill="url(#bg)"/>
<ellipse cx="2800" cy="500" rx="1700" ry="1200" fill="url(#a)"/>
<ellipse cx="800" cy="1800" rx="1800" ry="1200" fill="url(#b)"/>
<svg x="1536" y="696" width="768" height="768" viewBox="0 0 512 512" opacity="0.9">$LOGOINNER</svg>
</svg>
EOF
rsvg-convert /tmp/wallpaper.svg -o $INC/usr/share/wallpapers/syz/wallpaper.png
# Zwei weitere Hintergruende (Bilder 32365.png und 32366.png im Repository), auswaehlbar in den Einstellungen
for w in "syz-himmel 32367.png SyZ_Himmel" "syz-blaugruen 32366.png SyZ_Blau-Grün" "syz-schwarz 32365.png SyZ_Schwarz"; do
  set -- $w
  if [ -f "$SRC/$2" ]; then
    mkdir -p $INC/usr/share/wallpapers/$1/contents/images
    cp "$SRC/$2" $INC/usr/share/wallpapers/$1/contents/images/1672x941.png
    printf '{"KPlugin":{"Authors":[{"Name":"SyZ"}],"Id":"%s","Name":"%s"}}\n' "$1" "$(echo $3 | tr _ ' ')" > $INC/usr/share/wallpapers/$1/metadata.json
  fi
done

# Appstore: Flathub
wget -O $INC/etc/flatpak/remotes.d/flathub.flatpakrepo https://dl.flathub.org/repo/flathub.flatpakrepo

# SyZ Store: Programm, Symbole, Selbsttest
ICONDIR=$INC/usr/share/syz/store-icons
mkdir -p $ICONDIR
install -m 755 "$SRC/syz-store.py" $INC/usr/local/bin/syz-store
install -m 755 "$SRC/syz-pdf.py" $INC/usr/local/bin/syz-pdf
cat > $INC/usr/share/applications/syz-pdf.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=PDF-Viewer
GenericName=PDF-Programm
Comment=PDFs öffnen, beschriften, unterschreiben und drucken
Icon=application-pdf
Exec=/usr/local/bin/syz-pdf %f
MimeType=application/pdf;
Categories=Office;
Keywords=pdf;unterschrift;drucken;
EOF
IDS=$(cd "$SRC" && python3 -B -c 'import runpy; print(" ".join(a[0] for a in runpy.run_path("syz-store.py", run_name="x")["APPS"] if "." in a[0]))')
BAD=""
for id in $IDS; do
  if ! wget -q -O /tmp/app.json "https://flathub.org/api/v2/appstream/$id"; then
    BAD="$BAD $id"
    continue
  fi
  URL=$(python3 -c 'import json; print(json.load(open("/tmp/app.json")).get("icon") or "")')
  if [ -n "$URL" ]; then
    wget -q -O "$ICONDIR/$id.png" "$URL" || rm -f "$ICONDIR/$id.png"
  fi
done
if [ -n "$BAD" ]; then
  echo "NICHT BEI FLATHUB:$BAD"
  exit 1
fi
# Programmkatalog nur zum Pruefen der Suche laden
wget -q -O /tmp/appstream.xml.gz https://dl.flathub.org/repo/appstream/x86_64/appstream.xml.gz
# Epic Games Launcher: Download und Installierbarkeit pruefen (kommt nicht ins ISO)
wget -q -O /tmp/epic.deb https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/download/EpicGamesLauncher-x86_64.deb
dpkg-deb -f /tmp/epic.deb Package Version Depends
test "$(dpkg-deb -f /tmp/epic.deb Package)" = epic-games-launcher
apt-get install --simulate /tmp/epic.deb > /dev/null
# Das Symbol im Store ist das Logo aus Epics eigenem Paket
rm -rf /tmp/epicx && mkdir /tmp/epicx
dpkg-deb -x /tmp/epic.deb /tmp/epicx
cp /tmp/epicx/usr/share/icons/hicolor/256x256/apps/EpicGamesLauncher.png $ICONDIR/epic.png
install -m 755 "$SRC/syz-flatpak.py" $INC/usr/local/bin/syz-flatpak
mkdir -p $INC/usr/local/sbin
install -m 755 "$SRC/syz-epic.py" $INC/usr/local/sbin/syz-epic
install -m 755 "$SRC/syz-windows.py" $INC/usr/local/bin/syz-windows
install -m 755 "$SRC/syz-deinstall.py" $INC/usr/local/bin/syz-deinstall
install -m 755 "$SRC/syz-bootmenu.py" $INC/usr/local/sbin/syz-bootmenu
# Bildschirmfoto mit Druck-Taste: Auswahl, danach nur "Speichern unter" und "Kopieren"
install -m 755 "$SRC/syz-screenshot.py" $INC/usr/local/bin/syz-screenshot
python3 -B "$SRC/syz-screenshot.py" --selftest
printf '[Desktop Entry]\nType=Application\nName=Screenshot\nGenericName=Bildschirmfoto\nComment=Bildschirmfoto aufnehmen (Druck-Taste)\nIcon=spectacle\nExec=/usr/local/bin/syz-screenshot\nCategories=Utility;\nKeywords=screenshot;bildschirmfoto;ausschneiden;\n' > $INC/usr/share/applications/syz-screenshot.desktop
printf '[Desktop Entry]\nType=Application\nName=Screenshot (Bereich)\nIcon=spectacle\nExec=/usr/local/bin/syz-screenshot --bereich\nNoDisplay=true\n' > $INC/usr/share/applications/syz-screenshot-bereich.desktop
# Rechtsklick im Explorer: "ZIP-Datei erstellen" (statt "Komprimieren")
install -m 755 "$SRC/syz-arbeitsplatz.py" $INC/usr/local/bin/syz-arbeitsplatz
python3 -B "$SRC/syz-arbeitsplatz.py" --selftest
printf '[Desktop Entry]\nType=Application\nName=Arbeitsplatz\nComment=Festplatten und USB-Sticks anzeigen\nIcon=computer\nExec=/usr/local/bin/syz-arbeitsplatz\nCategories=System;\nKeywords=Computer;Laufwerke;Festplatte;USB;Stick;\n' > $INC/usr/share/applications/syz-arbeitsplatz.desktop
printf '[Desktop Entry]\nType=Application\nName=SyZ Laufwerkswache\nExec=/usr/local/bin/syz-arbeitsplatz --wache\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-laufwerkswache.desktop
install -m 755 "$SRC/syz-austausch.py" $INC/usr/local/bin/syz-austausch
timeout 120 python3 -B "$SRC/syz-austausch.py" --selftest
printf '[Desktop Entry]\nType=Application\nName=SyZ Austausch\nExec=/usr/local/bin/syz-austausch --dienst\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-austausch.desktop
install -m 755 "$SRC/syz-gwenview-leiste.py" $INC/usr/local/sbin/syz-gwenview-leiste
python3 -B "$SRC/syz-gwenview-leiste.py" --selftest
install -m 755 "$SRC/syz-bthinweis.py" $INC/usr/local/bin/syz-bthinweis
install -m 755 "$SRC/syz-orte.py" $INC/usr/local/bin/syz-orte
cat > $INC/usr/local/bin/syz-btentfernen <<'BTEEOF'
#!/bin/sh
# Bluetooth-Geraet vergessen. Aufruf ueber die Adresse "syz-btremove:AA-BB-CC-DD-EE-FF" aus der Bluetooth-Liste in der Leiste.
A=$(printf '%s' "$1" | sed 's/^syz-btremove://; s#^/*##; s#/*$##' | tr '-' ':')
printf '%s' "$A" | grep -Eq '^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$' || exit 1
NAME=$(bluetoothctl info "$A" 2>/dev/null | sed -n 's/^[[:space:]]*Name: //p' | head -n 1)
if bluetoothctl remove "$A" >/dev/null 2>&1; then
  kdialog --title "Bluetooth" --passivepopup "Gerät entfernt: ${NAME:-$A}" 5 2>/dev/null
else
  kdialog --title "Bluetooth" --passivepopup "Gerät konnte nicht entfernt werden." 5 2>/dev/null
fi
exit 0
BTEEOF
chmod 755 $INC/usr/local/bin/syz-btentfernen
# Doppelklick auf einen Rechner unter "Netzwerk" (Dolphin) startet die Anfrage
printf '[Desktop Entry]\nType=Application\nName=SyZ Austausch verbinden\nExec=/usr/local/bin/syz-austausch --verbinden %%u\nMimeType=x-scheme-handler/syz-austausch;\nNoDisplay=true\n' > $INC/usr/share/applications/syz-austausch-verbinden.desktop
printf '[Desktop Entry]\nType=Application\nName=Bluetooth-Gerät entfernen\nExec=/usr/local/bin/syz-btentfernen %%u\nMimeType=x-scheme-handler/syz-btremove;\nNoDisplay=true\n' > $INC/usr/share/applications/syz-btentfernen.desktop
cat > $INC/usr/local/bin/syz-btsenden <<'BTSEOF'
#!/bin/sh
# Dateien per Bluetooth an ein Geraet schicken (Auswahlfenster von KDE)
BIN=$(command -v bluedevil-sendfile || command -v bluedevilsendfile)
[ -n "$BIN" ] || { kdialog --error "Das Bluetooth-Programm wurde nicht gefunden."; exit 1; }
n=$#
i=0
while [ $i -lt $n ]; do f="$1"; shift; set -- "$@" -f "$f"; i=$((i+1)); done
exec "$BIN" "$@"
BTSEOF
chmod 755 $INC/usr/local/bin/syz-btsenden
mkdir -p $INC/usr/share/kio/servicemenus
cat > $INC/usr/share/kio/servicemenus/syz-bluetooth.desktop <<'BTMEOF'
[Desktop Entry]
Type=Service
MimeType=all/allfiles;
Actions=syzbt;
X-KDE-Priority=TopLevel
X-KDE-StartupNotify=false

[Desktop Action syzbt]
Name=Per Bluetooth senden
Icon=preferences-system-bluetooth
Exec=/usr/local/bin/syz-btsenden %F
BTMEOF
python3 -B "$SRC/syz-bthinweis.py" --selftest
python3 -B "$SRC/syz-orte.py" --selftest
printf '[Desktop Entry]\nType=Application\nName=SyZ Orte\nExec=/usr/local/bin/syz-orte\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-orte.desktop
printf '[Desktop Entry]\nType=Application\nName=SyZ Bluetooth-Hinweis\nExec=/usr/local/bin/syz-bthinweis\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-bthinweis.desktop
install -m 755 "$SRC/syz-zip.py" $INC/usr/local/bin/syz-zip
python3 -B "$SRC/syz-zip.py" --selftest
mkdir -p $INC/usr/share/kio/servicemenus
cat > $INC/usr/share/kio/servicemenus/syz-zip.desktop <<'ZIPEOF'
[Desktop Entry]
Type=Service
MimeType=all/all;
Actions=syzzip;
X-KDE-Priority=TopLevel
X-KDE-StartupNotify=false

[Desktop Action syzzip]
Name=ZIP-Datei erstellen
Icon=application-x-zip
Exec=/usr/local/bin/syz-zip %F
ZIPEOF
python3 "$SRC/syz-bootmenu.py" --selftest
printf '[Desktop Entry]\nType=Application\nName=SyZ Deinstallieren\nExec=sh -c "sleep 20; /usr/local/bin/syz-deinstall --scan"\nNoDisplay=true\n' > $INC/etc/xdg/autostart/syz-deinstall.desktop
# SyZ Update: Fenster, Menueeintrag, Symbol auf dem Desktop, im Hintergrund Pruefung auf Neues
install -m 755 "$SRC/syz-update.py" $INC/usr/local/bin/syz-update
echo "${BUILD_NUMBER:-0}" > $INC/etc/syz-build
printf '[Desktop Entry]\nType=Application\nName=SyZ Update\nGenericName=Aktualisieren\nComment=SyZ OS auf den neuesten Stand bringen\nIcon=syz-start\nExec=/usr/local/bin/syz-update\nCategories=System;Settings;\nKeywords=update;aktualisieren;\n' > $INC/usr/share/applications/syz-update.desktop
cp $INC/usr/share/applications/syz-update.desktop $INC/etc/skel/Desktop/syz-update.desktop
printf '[Desktop Entry]\nType=Application\nName=SyZ Update Pruefung\nExec=sh -c "sleep 120; /usr/local/bin/syz-update --check"\nNoDisplay=true\n' > $INC/etc/xdg/autostart/syz-update-check.desktop
install -m 755 "$SRC/syz-geraete.py" $INC/usr/local/bin/syz-geraete
install -m 755 "$SRC/syz-willkommen.py" $INC/usr/local/bin/syz-willkommen
printf '[Desktop Entry]\nType=Application\nName=SyZ Geraete\nExec=/usr/local/bin/syz-geraete\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-geraete.desktop
printf '[Desktop Entry]\nType=Application\nName=SyZ Willkommen\nExec=sh -c "sleep 15; /usr/local/bin/syz-willkommen"\nNoDisplay=true\nOnlyShowIn=KDE;\n' > $INC/etc/xdg/autostart/syz-willkommen.desktop
# Menuepunkt "Spiele" gibt es immer (leere Kategorien blendet das Startmenue aus)
# Auf dem Stick: Programm zum Mitnehmen der Windows-Daten (Rufus legt es in den Hauptordner des Sticks)
mkdir -p config/includes.binary
if [ -f "$SRC/transfer/Windows-SyZOS-Transfer.exe" ]; then
  cp "$SRC/transfer/Windows-SyZOS-Transfer.exe" config/includes.binary/
  echo "TRANSFER-PROGRAMM: eingebaut"
  [ -f "$SRC/transfer/SyZOS-entfernen.exe" ] && cp "$SRC/transfer/SyZOS-entfernen.exe" config/includes.binary/ && echo "ENTFERNEN-PROGRAMM: eingebaut" || echo "ENTFERNEN-PROGRAMM: FEHLT"
else
  echo "TRANSFER-PROGRAMM: FEHLT"
fi
install -m 755 "$SRC/syz-claude.py" $INC/usr/local/sbin/syz-claude
# Claude: Symbol fuer den Store aus dem offiziellen Paket (klappt das nicht, zeigt der Store einen Buchstaben)
(
  set +e
  CP=$(wget -q -O - https://downloads.claude.ai/claude-desktop/apt/stable/dists/stable/main/binary-amd64/Packages | grep -m1 '^Filename:' | cut -d' ' -f2)
  echo "CLAUDE-PAKET: $CP"
  wget -q -O /tmp/claude.deb "https://downloads.claude.ai/claude-desktop/apt/stable/$CP"
  rm -rf /tmp/claudex && mkdir /tmp/claudex
  dpkg-deb -x /tmp/claude.deb /tmp/claudex
  CI=$(find /tmp/claudex -path '*icons*' -name '*.png' -printf '%s %p\n' | sort -rn | head -n 1 | cut -d' ' -f2-)
  echo "CLAUDE-SYMBOL: $CI"
  [ -n "$CI" ] && cp "$CI" $ICONDIR/claude.png
) || true
install -m 755 "$SRC/syz-chatgpt.py" $INC/usr/local/sbin/syz-chatgpt
# ChatGPT: Paketname und Symbol aus dem offiziellen Paket (Notloesung: Name chatgpt, Buchstabe statt Logo)
(
  set +e
  wget -q -O /tmp/chatgpt.deb https://persistent.oaistatic.com/codex-app-prod/linux/deb/latest/chatgpt_amd64.deb
  GP=$(dpkg-deb -f /tmp/chatgpt.deb Package)
  echo "CHATGPT-PAKET: $GP"
  [ -n "$GP" ] || GP=chatgpt
  sed -i "s/CHATGPTPAKET/$GP/" $INC/usr/local/sbin/syz-chatgpt $INC/usr/local/bin/syz-store
  rm -rf /tmp/chatgptx && mkdir /tmp/chatgptx
  dpkg-deb -x /tmp/chatgpt.deb /tmp/chatgptx
  GI=$(find /tmp/chatgptx -path '*icons*' -name '*.png' -printf '%s %p\n' | sort -rn | head -n 1 | cut -d' ' -f2-)
  echo "CHATGPT-SYMBOL: $GI"
  [ -n "$GI" ] && cp "$GI" $ICONDIR/chatgpt.png
) || true
sed -i "s/CHATGPTPAKET/chatgpt/" $INC/usr/local/sbin/syz-chatgpt $INC/usr/local/bin/syz-store
# Fehlende Store-Symbole: erst Herstellerquellen, bei Misserfolg bleibt der Buchstabe (Ergebnis steht im Protokoll)
(
  set +e
  for pair in "chatgpt|https://chatgpt.com/apple-touch-icon.png" "web:mega|https://mega.nz/apple-touch-icon.png"; do
    K=$(echo "$pair" | cut -d'|' -f1); U=$(echo "$pair" | cut -d'|' -f2)
    if [ ! -s "$ICONDIR/$K.png" ]; then
      wget -q -O "/tmp/ico.png" "$U" && [ -s /tmp/ico.png ] && cp /tmp/ico.png "$ICONDIR/$K.png"
    fi
    if [ -s "$ICONDIR/$K.png" ]; then echo "SYMBOL-OK: $K"; else echo "SYMBOL-FEHLT: $K"; fi
  done
) || true
# Gelang der Download nicht: eigenes Symbol zeichnen (farbige Kachel mit Anfangsbuchstabe), damit nie ein leeres Symbol bleibt
QT_QPA_PLATFORM=offscreen python3 - "$ICONDIR" <<'KACHEL' || true
import os, sys
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PyQt6.QtCore import Qt, QRectF
app = QGuiApplication([])
for name, letter, color in (("chatgpt", "C", "#10a37f"), ("web:mega", "M", "#d9272e")):
    path = os.path.join(sys.argv[1], name + ".png")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        continue
    img = QImage(256, 256, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color)); p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 52, 52)
    f = QFont(); f.setPixelSize(150); f.setBold(True); p.setFont(f); p.setPen(QColor("white"))
    p.drawText(QRectF(0, 0, 256, 256), Qt.AlignmentFlag.AlignCenter, letter)
    p.end()
    img.save(path)
    print("SYMBOL-SELBST GEZEICHNET:", name)
KACHEL
# PDF-Viewer: eigenes Symbol (Blatt mit roter Ecke und PDF-Schriftzug), im Store und im Menue
QT_QPA_PLATFORM=offscreen python3 - "$ICONDIR/syz-pdf.png" <<'PYEOF' || true
import sys
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPolygonF
app = QGuiApplication(sys.argv)
img = QImage(256, 256, QImage.Format.Format_ARGB32)
img.fill(0)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor("#f5f7fb"))
p.drawPolygon(QPolygonF([QPointF(52, 20), QPointF(160, 20), QPointF(204, 64), QPointF(204, 236), QPointF(52, 236)]))
p.setBrush(QColor("#c9d2e3"))
p.drawPolygon(QPolygonF([QPointF(160, 20), QPointF(160, 64), QPointF(204, 64)]))
p.setBrush(QColor("#e11d2e"))
p.drawRoundedRect(QRectF(30, 120, 148, 70), 10, 10)
p.setPen(QColor("white"))
f = QFont("DejaVu Sans")
f.setBold(True)
f.setPixelSize(52)
p.setFont(f)
p.drawText(QRectF(30, 120, 148, 70), Qt.AlignmentFlag.AlignCenter, "PDF")
p.end()
img.save(sys.argv[1])
PYEOF
if [ -s "$ICONDIR/syz-pdf.png" ]; then
  echo "SYMBOL-OK: syz-pdf"
  mkdir -p $INC/usr/share/icons/hicolor/256x256/apps
  cp "$ICONDIR/syz-pdf.png" $INC/usr/share/icons/hicolor/256x256/apps/syz-pdf.png
  sed -i 's/^Icon=application-pdf/Icon=syz-pdf/' $INC/usr/share/applications/syz-pdf.desktop
else
  echo "SYMBOL-FEHLT: syz-pdf"
fi
SYZ_CATALOG=/tmp/appstream.xml.gz SYZ_ICONS="$PWD/$ICONDIR" QT_QPA_PLATFORM=offscreen python3 -B "$SRC/syz-store.py" --selftest "$SRC/out"
QT_QPA_PLATFORM=offscreen python3 -B "$SRC/syz-willkommen.py" --selftest
python3 -B "$SRC/syz-geraete.py" --selftest
echo "PLASMAWINDOWED: $(command -v plasmawindowed || echo FEHLT)"
python3 -B "$SRC/syz-transfer.py" --selftest
cat > $INC/usr/share/applications/syz-store.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=SyZ Store
Comment=Programme mit einem Klick installieren
Icon=syz-store
Exec=/usr/local/bin/syz-store
Categories=System;
EOF
# Menue "Spiele" bleibt sichtbar: ein Hinweis, dass installierte Spiele hier erscheinen
cat > $INC/usr/share/applications/syz-spiele.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Hier erscheinen Ihre Spiele, sobald sie installiert sind
Comment=Spiele installieren Sie zum Beispiel über den SyZ Store
Icon=input-gaming
Exec=kdialog --title "Spiele" --msgbox "Sobald Sie ein Spiel installiert haben, erscheint es hier im Menü."
Categories=Game;
EOF
cp $INC/usr/share/applications/syz-store.desktop $INC/etc/skel/Desktop/syz-store.desktop
cat > $INC/usr/share/icons/hicolor/scalable/apps/syz-store.svg <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0d9488"/><stop offset="1" stop-color="#4f46e5"/></linearGradient></defs><rect width="128" height="128" rx="28" fill="url(#g)"/><path d="M34 48h60l-6 58H40zM48 48V40a16 16 0 0 1 32 0v8" fill="none" stroke="#ffffff" stroke-width="8" stroke-linejoin="round" stroke-linecap="round"/></svg>
EOF
# Suche im Menue: nur Programme und Einstellungen anzeigen
echo '[Plugins]' > $INC/etc/xdg/krunnerrc
for r in baloosearch browserhistory browsertabs calculator locations unitconverter windows krunner_appstream krunner_bookmarksrunner krunner_charrunner krunner_dictionary krunner_kill krunner_placesrunner krunner_powerdevil krunner_recentdocuments krunner_sessions krunner_shell krunner_spellcheck krunner_webshortcuts; do
  echo "$r""Enabled=false" >> $INC/etc/xdg/krunnerrc
done

# Google Chrome: wird nach dem Start im Hintergrund direkt von Google geladen
mkdir -p $INC/usr/local/sbin $INC/etc/systemd/system $INC/usr/local/share/applications
cat > $INC/usr/local/sbin/syz-chrome <<'EOF'
#!/bin/sh
set -e
export DEBIAN_FRONTEND=noninteractive
DEB=/var/cache/apt/archives/google-chrome.deb
dpkg --configure -a
wget -q -O $DEB https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
apt-get -o DPkg::Lock::Timeout=900 update
apt-get -o DPkg::Lock::Timeout=900 install -y $DEB
rm -f $DEB
EOF
cat > $INC/etc/systemd/system/syz-chrome.service <<'EOF'
[Unit]
Description=Google Chrome einrichten
ConditionPathExists=!/usr/bin/google-chrome-stable
ConditionPathExists=!/var/lib/syz/no-chrome
[Service]
Type=oneshot
Nice=10
IOSchedulingPriority=7
ExecStart=/usr/local/sbin/syz-chrome
EOF
cat > $INC/etc/systemd/system/syz-chrome.timer <<'EOF'
[Unit]
Description=Google Chrome einrichten, sobald Internet da ist
[Timer]
OnBootSec=10s
OnUnitInactiveSec=30s
[Install]
WantedBy=timers.target
EOF
cat > $INC/usr/local/bin/syz-chrome-open <<'EOF'
#!/bin/sh
if [ -x /usr/bin/google-chrome-stable ]; then
  set -- --no-first-run --no-default-browser-check --password-store=basic "$@"
  if grep -qw boot=live /proc/cmdline && [ -n "$XDG_RUNTIME_DIR" ]; then
    set -- --disk-cache-dir="$XDG_RUNTIME_DIR/syz-chrome" --disk-cache-size=536870912 "$@"
  fi
  exec /usr/bin/google-chrome-stable "$@"
fi
if [ -e /var/lib/syz/no-chrome ]; then
  if kdialog --title "Google Chrome" --yes-label Ja --no-label Nein --yesno "Google Chrome ist entfernt. Wieder installieren?"; then
    pkexec sh -c "rm -f /var/lib/syz/no-chrome; systemctl start --no-block syz-chrome.service"
    kdialog --title "Google Chrome" --msgbox "Google Chrome wird geladen. Das dauert ein paar Minuten, öffne es danach noch einmal."
  fi
  exit 0
fi
exec kdialog --title "Google Chrome" --msgbox "Google Chrome wird gerade geladen und eingerichtet. Das dauert ein paar Minuten. Bitte mit dem Internet verbinden und danach noch einmal öffnen."
EOF
# Eintraege in /usr/local haben Vorrang vor denen aus dem Chrome-Paket
cat > $INC/usr/local/share/applications/google-chrome.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Google Chrome
Icon=/usr/share/syz/store-icons/com.google.Chrome.png
Exec=/usr/local/bin/syz-chrome-open %U
StartupWMClass=Google-chrome
Categories=Network;WebBrowser;
MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;
EOF
sed 's/^Categories=.*/NoDisplay=true/' $INC/usr/local/share/applications/google-chrome.desktop > $INC/usr/local/share/applications/com.google.Chrome.desktop
sed '/^MimeType=/d;/^Categories=/d' $INC/usr/local/share/applications/google-chrome.desktop > $INC/usr/share/applications/syz-chrome.desktop
echo NoDisplay=true >> $INC/usr/share/applications/syz-chrome.desktop
cp $INC/usr/local/share/applications/google-chrome.desktop $INC/etc/skel/Desktop/google-chrome.desktop

# Stick-Betrieb: weniger auf den USB-Stick schreiben
cat > $INC/usr/local/sbin/syz-stick <<'EOF'
#!/bin/sh
sysctl -q -w vm.dirty_background_bytes=16777216 vm.dirty_bytes=67108864
mkdir -p /var/cache/apt/archives
if mount -t tmpfs -o size=25%,mode=755 tmpfs /var/cache/apt/archives; then
  mkdir -p /var/cache/apt/archives/partial
  chown _apt /var/cache/apt/archives/partial
fi
mkdir -p /run/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\n' > /run/systemd/journald.conf.d/syz.conf
systemctl restart systemd-journald
# Ein neuer Kernel wirkt im Stick-Betrieb nicht, das Update waere nur Schreibarbeit
echo 'Unattended-Upgrade::Package-Blacklist { "linux-image-"; };' > /etc/apt/apt.conf.d/53syz-live
EOF
cat > $INC/etc/systemd/system/syz-stick.service <<'EOF'
[Unit]
Description=SyZ Stick-Betrieb
ConditionKernelCommandLine=boot=live
After=local-fs.target
Before=display-manager.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-stick
[Install]
WantedBy=multi-user.target
EOF

# Updates erst nach dem Start und mit niedriger Prioritaet
for pair in apt-daily:10min apt-daily-upgrade:20min; do
  unit=$(echo $pair | cut -d: -f1)
  delay=$(echo $pair | cut -d: -f2)
  mkdir -p $INC/etc/systemd/system/$unit.timer.d $INC/etc/systemd/system/$unit.service.d
  printf '[Timer]\nOnCalendar=\nPersistent=false\nRandomizedDelaySec=0\nOnBootSec=%s\nOnUnitActiveSec=12h\n' $delay > $INC/etc/systemd/system/$unit.timer.d/syz.conf
  printf '[Service]\nNice=10\nIOSchedulingPriority=7\n' > $INC/etc/systemd/system/$unit.service.d/syz.conf
done
cat > $INC/etc/systemd/system/syz-flatpak-update.service <<'EOF'
[Unit]
Description=Programme aus dem Store aktualisieren
[Service]
Type=oneshot
Nice=10
IOSchedulingPriority=7
ExecStart=/usr/bin/flatpak update -y --noninteractive --system
EOF
cat > $INC/etc/systemd/system/syz-flatpak-update.timer <<'EOF'
[Unit]
Description=Programme aus dem Store taeglich aktualisieren
[Timer]
OnBootSec=30min
OnUnitActiveSec=24h
[Install]
WantedBy=timers.target
EOF

# Einstellungen: Deutsch, sofort herunterfahren, keine Passwort-Meldung, keine Dateiindizierung
mkdir -p $INC/etc/skel/.config/autostart $INC/etc/systemd/system.conf.d $INC/etc/default/grub.d
printf '[Formats]\nLANG=de_DE.UTF-8\n\n[Translations]\nLANGUAGE=de\n' > $INC/etc/skel/.config/plasma-localerc
printf '[General]\nconfirmLogout=false\nloginMode=emptySession\n' | tee $INC/etc/skel/.config/ksmserverrc > $INC/etc/xdg/ksmserverrc
printf '[Wallet]\nEnabled=false\nFirst Use=false\n' | tee $INC/etc/skel/.config/kwalletrc > $INC/etc/xdg/kwalletrc
printf '[Basic Settings]\nIndexing-Enabled=false\n' > $INC/etc/skel/.config/baloofilerc
printf '[Desktop Entry]\nHidden=true\n' > $INC/etc/skel/.config/autostart/org.kde.discover.notifier.desktop
printf '[Manager]\nDefaultTimeoutStopSec=10s\n' > $INC/etc/systemd/system.conf.d/syz.conf
printf 'GRUB_TIMEOUT=0\nGRUB_TIMEOUT_STYLE=hidden\nGRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\n' > $INC/etc/default/grub.d/90-syz.cfg

# Taskmanager: Strg+Alt+Entf und Strg+Umschalt+Esc
cat > $INC/etc/skel/.config/kglobalshortcutsrc <<'EOF'
[ksmserver]
Log Out=none,Ctrl+Alt+Del,Show Logout Screen
Lock Session=Meta+L\tCtrl+Alt+L,Meta+L\tCtrl+Alt+L,Lock Session

[kwin]
Show Desktop=Meta+D,Meta+D,Show Desktop

[services][org.kde.plasma-systemmonitor.desktop]
_launch=Ctrl+Shift+Esc\tCtrl+Alt+Del\tMeta+Esc

[services][org.kde.spectacle.desktop]
_launch=none
RectangularRegionScreenShot=none
ActiveWindowScreenShot=none
CurrentMonitorScreenShot=none
FullScreenScreenShot=none
OpenWithoutScreenshot=none
WindowUnderCursorScreenShot=none

[services][syz-screenshot.desktop]
_launch=Print

[services][syz-screenshot-bereich.desktop]
_launch=Meta+Shift+S\tMeta+Shift+Print

[services][org.kde.dolphin.desktop]
_launch=Meta+E
EOF

# Ladebild nach der Anmeldung: wie der Startbildschirm, nur mit SyZ-Logo
SPLASH=$INC/usr/share/plasma/look-and-feel/de.syz.splash
mkdir -p $SPLASH/contents/splash
printf '{"KPackageStructure": "Plasma/LookAndFeel", "KPlugin": {"Id": "de.syz.splash", "Name": "SyZ"}, "X-Plasma-APIVersion": "2"}\n' > $SPLASH/metadata.json
cat > $SPLASH/contents/splash/Splash.qml <<'EOF'
import QtQuick

Rectangle {
    color: "black"
    property int stage

    Image {
        id: logo
        anchors.centerIn: parent
        source: "file:///usr/share/syz/logo.png"
    }
    Canvas {
        width: 32
        height: 32
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: logo.bottom
        anchors.topMargin: 16
        onPaint: {
            var c = getContext("2d");
            c.strokeStyle = "white";
            c.lineWidth = 3;
            c.beginPath();
            c.arc(16, 16, 13, 0, 4.5);
            c.stroke();
        }
        RotationAnimator on rotation {
            from: 0
            to: 360
            duration: 1000
            loops: Animation.Infinite
            running: true
        }
    }
}
EOF
printf '[KSplash]\nEngine=none\nTheme=None\n' | tee $INC/etc/skel/.config/ksplashrc > $INC/etc/xdg/ksplashrc
# Kein Begruessungsfenster von KDE
printf '[General]\nLiveEnvironment=false\nLastSeenVersion=6.99.0\nShowUpdatePage=false\n' | tee $INC/etc/skel/.config/plasma-welcomerc > $INC/etc/xdg/plasma-welcomerc

# Ordner
cat > $INC/etc/skel/.config/user-dirs.dirs <<'EOF'
XDG_DESKTOP_DIR="$HOME/Desktop"
XDG_DOWNLOAD_DIR="$HOME/Downloads"
XDG_PICTURES_DIR="$HOME/Fotos"
XDG_VIDEOS_DIR="$HOME/Videos"
XDG_DOCUMENTS_DIR="$HOME/Dokumente"
XDG_MUSIC_DIR="$HOME/Musik"
XDG_TEMPLATES_DIR="$HOME/"
XDG_PUBLICSHARE_DIR="$HOME/"
EOF
echo de_DE > $INC/etc/skel/.config/user-dirs.locale

cat > $INC/etc/skel/Desktop/arbeitsplatz.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Arbeitsplatz
Icon=computer
Exec=/usr/local/bin/syz-arbeitsplatz
EOF
cat > $INC/etc/skel/Desktop/papierkorb.desktop <<'EOF'
[Desktop Entry]
Type=Link
Name=Papierkorb
Icon=user-trash-full
EmptyIcon=user-trash
URL=trash:/
EOF

# Automatische Updates
cat > $INC/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
echo 'Unattended-Upgrade::Origins-Pattern { "origin=Debian,codename=trixie-updates"; };' > $INC/etc/apt/apt.conf.d/52syz-upgrades
echo 'Unattended-Upgrade::Origins-Pattern { "origin=Google LLC"; };' >> $INC/etc/apt/apt.conf.d/52syz-upgrades

# Windows-Programme (.exe / .msi): nach der Installation erscheinen sie im Menue und auf dem Desktop
cat > $INC/usr/local/bin/syz-windows-menu <<'EOF'
#!/usr/bin/python3
"""Legt fuer neu installierte Windows-Programme (Wine) Eintraege im Menue und auf dem Desktop an."""
import glob
import json
import os
import re
import subprocess

HOME = os.path.expanduser("~")
PFX = os.environ.get("WINEPREFIX") or os.path.join(HOME, ".wine")
APPS = os.path.join(HOME, ".local/share/applications")
STATE = os.path.join(HOME, ".local/share/syz/windows-menu.json")
SKIP = re.compile(r"(unins|uninstall|deinstall|setup|install|crash|report|redist|dxsetup|dotnet|updater|helper|handler|repair|readme|website|webseite|support|hilfe|help)", re.I)
SKIPDIRS = {"accessories", "zubehoer", "zubehör", "wine", "startup", "autostart", "system tools", "windows nt", "common files",
            "internet explorer", "windows media player", "windows defender", "uninstall information", "windows mail", "windows photo viewer"}


def desktop_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return out or os.path.join(HOME, "Desktop")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "programm"


def lnk_files():
    base = os.path.join(PFX, "drive_c")
    patterns = [base + "/ProgramData/Microsoft/Windows/Start Menu/Programs/**/*.lnk",
                base + "/users/*/Start Menu/Programs/**/*.lnk",
                base + "/users/*/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/**/*.lnk",
                base + "/users/*/Desktop/*.lnk", base + "/users/Public/Desktop/*.lnk"]
    for pattern in patterns:
        for path in glob.glob(pattern, recursive=True):
            parts = [x.lower() for x in os.path.relpath(path, base).split(os.sep)[:-1]]
            if any(x in SKIPDIRS for x in parts) or SKIP.search(os.path.basename(path)):
                continue
            yield path, os.path.splitext(os.path.basename(path))[0]


def exe_files():
    base = os.path.join(PFX, "drive_c")
    for root in ("Program Files", "Program Files (x86)"):
        top = os.path.join(base, root)
        if not os.path.isdir(top):
            continue
        for folder in sorted(os.listdir(top)):
            if folder.lower() in SKIPDIRS or folder.lower().startswith("microsoft"):
                continue
            best, size = None, -1
            for dirpath, dirs, files in os.walk(os.path.join(top, folder)):
                if dirpath[len(top):].count(os.sep) > 3:
                    dirs[:] = []
                    continue
                for f in files:
                    if f.lower().endswith(".exe") and not SKIP.search(f):
                        full = os.path.join(dirpath, f)
                        try:
                            if os.path.getsize(full) > size:
                                best, size = full, os.path.getsize(full)
                        except OSError:
                            pass
            if best:
                yield best, os.path.splitext(os.path.basename(best))[0]


def write_entry(key, name, target):
    entry = os.path.join(APPS, "syz-win-" + slug(name) + ".desktop")
    text = ("[Desktop Entry]\nType=Application\nName=%s\nComment=Windows-Programm\nIcon=wine\nCategories=Utility;\n"
            "Exec=env WINEPREFIX=%s wine start /unix %s\nStartupWMClass=%s\n") % (
        name, '"' + PFX + '"', '"' + target + '"', os.path.basename(target).lower())
    os.makedirs(APPS, exist_ok=True)
    with open(entry, "w") as f:
        f.write(text)
    os.chmod(entry, 0o755)
    try:
        desk = desktop_dir()
        os.makedirs(desk, exist_ok=True)
        copy = os.path.join(desk, "syz-win-" + slug(name) + ".desktop")
        with open(copy, "w") as f:
            f.write(text)
        os.chmod(copy, 0o755)
    except OSError:
        pass
    print("Eintrag:", name, "->", target)


def main():
    try:
        with open(STATE) as f:
            done = set(json.load(f))
    except (OSError, ValueError):
        done = set()
    made = 0
    for path, name in lnk_files():
        if path not in done:
            write_entry(path, name, path)
            done.add(path)
            made += 1
    if not made:
        for path, name in exe_files():
            if path not in done:
                write_entry(path, name, path)
                done.add(path)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(sorted(done), f)
    try:
        subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Fehler:", error)
EOF
cat > $INC/usr/local/bin/syz-windows-run <<'EOF'
#!/bin/sh
wine start /wait /unix "$@"
/usr/local/bin/syz-windows-menu > /dev/null 2>&1
exit 0
EOF
cat > $INC/etc/xdg/autostart/syz-windows-menu.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Windows-Programme im Menue
Exec=sh -c "sleep 45; /usr/local/bin/syz-windows-menu"
NoDisplay=true
EOF
cat > $INC/usr/share/applications/syz-exe.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Windows-Programm
Icon=wine
Exec=/usr/local/bin/syz-windows %f
NoDisplay=true
MimeType=application/x-ms-dos-executable;application/x-msdownload;application/vnd.microsoft.portable-executable;application/x-msi;
EOF
cat > $INC/etc/xdg/mimeapps.list <<'EOF'
[Default Applications]
application/x-ms-dos-executable=syz-exe.desktop
application/x-msdownload=syz-exe.desktop
application/vnd.microsoft.portable-executable=syz-exe.desktop
application/x-msi=syz-exe.desktop
x-scheme-handler/mailto=thunderbird.desktop
x-scheme-handler/syz-btremove=syz-btentfernen.desktop
x-scheme-handler/syz-austausch=syz-austausch-verbinden.desktop
x-scheme-handler/http=google-chrome.desktop
x-scheme-handler/https=google-chrome.desktop
text/html=google-chrome.desktop
application/pdf=syz-pdf.desktop;org.kde.okular.desktop;
EOF

# Anmeldebildschirm und Systeminfo
printf '[Theme]\nCurrent=breeze\n' > $INC/etc/sddm.conf.d/syz.conf
printf '[General]\nName=SyZ OS\nVersion=0.5\nLogoPath=/usr/share/icons/hicolor/scalable/apps/syz-logo.svg\n' > $INC/etc/xdg/kcm-about-distrorc

# Aussehen beim ersten Start
cat > $INC/usr/local/bin/syz-firstrun <<'EOF'
#!/bin/sh
MARK="$HOME/.config/syz-firstrun.done"
[ -e "$MARK" ] && exit 0
for i in $(seq 90); do
  busctl --user status org.kde.plasmashell > /dev/null 2>&1 && break
  sleep 2
done
sleep 8
plasma-apply-lookandfeel -a org.kde.breezedark.desktop
plasma-apply-colorscheme BreezeDark
kwriteconfig6 --file ksplashrc --group KSplash --key Engine none
kwriteconfig6 --file ksplashrc --group KSplash --key Theme None
plasma-apply-colorscheme --accent-color '#2dd4bf'
if [ -f /usr/share/wallpapers/syz-himmel/contents/images/1672x941.png ]; then
  # Als Hintergrund-Paket setzen, damit die Einstellungen es als ausgewaehlten Eintrag kennen (sonst fragen sie beim Seitenwechsel ständig nach Anwenden)
  plasma-apply-wallpaperimage /usr/share/wallpapers/syz-himmel || plasma-apply-wallpaperimage /usr/share/wallpapers/syz-himmel/contents/images/1672x941.png
else
  plasma-apply-wallpaperimage /usr/share/wallpapers/syz/wallpaper.png
fi
# Taskleiste: Menueknopf und Symbole in der Mitte, Uhr und Statussymbole rechts
JS='var old = panels(); for (var i = old.length - 1; i >= 0; i--) { old[i].remove(); }
var p = new Panel; p.location = "bottom"; p.height = 2 * Math.ceil(gridUnit * 2.5 / 2); p.floating = false;
p.addWidget("org.kde.plasma.panelspacer");
var menu = p.addWidget("org.kde.plasma.kickoff"); menu.currentConfigGroup = ["General"]; menu.writeConfig("icon", "syz-start"); menu.writeConfig("favorites", ["applications:syz-chrome.desktop", "applications:syz-store.desktop", "applications:org.kde.dolphin.desktop", "applications:syz-arbeitsplatz.desktop", "applications:systemsettings.desktop"]); menu.currentConfigGroup = ["Shortcuts"]; menu.writeConfig("global", "Alt+F1");
var tasks = p.addWidget("org.kde.plasma.icontasks"); tasks.currentConfigGroup = ["General"]; tasks.writeConfig("fill", false); tasks.writeConfig("launchers", ["applications:syz-chrome.desktop", "applications:syz-store.desktop", "applications:org.kde.dolphin.desktop", "applications:systemsettings.desktop"]);
var rest = ["panelspacer", "marginsseparator", "systemtray", "digitalclock", "showdesktop"]; for (var j = 0; j < rest.length; j++) { p.addWidget("org.kde.plasma." + rest[j]); }
var d = desktops(); for (var k = 0; k < d.length; k++) { d[k].currentConfigGroup = ["General"]; d[k].writeConfig("iconSize", 2); d[k].reloadConfig(); }'
busctl --user call org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell evaluateScript s "$JS" && touch "$MARK"
EOF
cat > $INC/etc/xdg/autostart/syz-firstrun.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=SyZ Einrichtung
Exec=/usr/local/bin/syz-firstrun
OnlyShowIn=KDE;
EOF

cat > config/hooks/normal/9000-syz.hook.chroot <<'EOF'
#!/bin/sh
set -e
export DEBIAN_FRONTEND=noninteractive

# Wine inklusive 32-Bit
dpkg --add-architecture i386
apt-get update
apt-get install -y wine wine64 wine32:i386 winetricks
# Windows-Assistent: Symbole aus .exe-Dateien holen, Spiele ueber Lutris
apt-get install -y icoutils
apt-get install -y lutris || echo "LUTRIS NICHT EINGEBAUT"
apt-get install -y plasma-session-x11 || echo "X11-SITZUNG NICHT EINGEBAUT"
# Wine Mono (.NET) fest einbauen: Wine installiert es beim Anlegen jeder Windows-Umgebung selbst aus diesem Ordner
mkdir -p /usr/share/wine/mono
for v in 10.0.0 9.4.0; do
  if wget -q -O /usr/share/wine/mono/wine-mono-$v-x86.msi "https://dl.winehq.org/wine/wine-mono/$v/wine-mono-$v-x86.msi" && [ -s /usr/share/wine/mono/wine-mono-$v-x86.msi ]; then
    echo "MONO-OK $v"
  else
    rm -f /usr/share/wine/mono/wine-mono-$v-x86.msi
    echo "MONO-FEHLT $v"
  fi
done

# Firewall: Austausch nur aus dem eigenen Heimnetz erlauben (Suche per UDP, Dateien per TCP)
for netz in 192.168.0.0/16 10.0.0.0/8 172.16.0.0/12; do
  ufw allow from $netz to any port 47474 proto udp || true
  ufw allow from $netz to any port 47475 proto tcp || true
done
ufw status verbose 2>&1 | head -20 | sed 's/^/UFW: /' || true
# Firewall
sed -i 's/^ENABLED=.*/ENABLED=yes/' /etc/ufw/ufw.conf
systemctl enable ufw

# Deutsch
sed -i 's/^# *de_DE.UTF-8 UTF-8/de_DE.UTF-8 UTF-8/' /etc/locale.gen
locale-gen
update-locale LANG=de_DE.UTF-8
sed -i 's/^XKBLAYOUT=.*/XKBLAYOUT="de"/' /etc/default/keyboard || true
update-locale LANGUAGE=de_DE:de
flatpak config --system --set languages 'de;en' || true

# Uhrzeit: Berlin, Hardware-Uhr in Ortszeit wie bei Windows, Abgleich ueber das Internet
ln -sf /usr/share/zoneinfo/Europe/Berlin /etc/localtime
echo Europe/Berlin > /etc/timezone
printf '0.0 0 0.0\n0\nLOCAL\n' > /etc/adjtime
systemctl enable systemd-timesyncd

# Grafik fuer 32-Bit-Spiele
apt-get install -y mesa-vulkan-drivers:i386 libgl1-mesa-dri:i386 libgl1:i386 libvulkan1:i386

# KDE-Begruessungsfenster entfernen, wenn dabei nichts anderes verschwindet
if [ "$(apt-get purge --simulate plasma-welcome | grep -cE '^(Purg|Remv) ')" = 1 ]; then
  apt-get purge -y plasma-welcome
else
  apt-get purge --simulate plasma-welcome | grep -E '^(Purg|Remv) ' || true
fi

# Stick-Betrieb und Updates
chmod +x /usr/local/bin/syz-windows-menu /usr/local/bin/syz-windows-run /usr/local/bin/syz-windows /usr/local/bin/syz-deinstall /usr/local/bin/syz-update
chmod +x /usr/local/sbin/syz-stick /usr/local/sbin/syz-epic /usr/local/sbin/syz-claude /usr/local/sbin/syz-chatgpt
chmod +x /usr/local/bin/syz-geraete /usr/local/bin/syz-willkommen
systemctl enable syz-stick.service syz-flatpak-update.timer

# Pruefen, ob alle Programme da sind, die der Store startet
command -v kioclient
for f in /usr/share/applications/thunderbird.desktop /usr/share/applications/vlc.desktop /usr/share/applications/org.kde.plasma-systemmonitor.desktop /usr/share/applications/libreoffice-startcenter.desktop /usr/share/applications/libreoffice-writer.desktop /usr/share/applications/libreoffice-calc.desktop /usr/share/applications/libreoffice-impress.desktop; do
  test -f $f || { echo "FEHLT: $f"; ls /usr/share/applications; exit 1; }
done

chmod +x /usr/local/bin/syz-firstrun
chmod +x /etc/skel/Desktop/arbeitsplatz.desktop /etc/skel/Desktop/papierkorb.desktop

# Chrome als Hauptbrowser, Firefox nur auf Wunsch ueber den Store
apt-get purge -y firefox-esr || true
chmod +x /usr/local/sbin/syz-chrome /usr/local/bin/syz-chrome-open /etc/skel/Desktop/google-chrome.desktop
systemctl enable syz-chrome.timer
# Chrome gleich fest in die ISO einbauen. Klappt das nicht, laedt der Timer es wie bisher nach dem Start
(
  set +e
  wget -q -O /tmp/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  DEBIAN_FRONTEND=noninteractive apt-get install -y /tmp/google-chrome.deb
  rm -f /tmp/google-chrome.deb
  if [ -x /usr/bin/google-chrome-stable ]; then echo "CHROME EINGEBAUT"; else echo "CHROME NICHT EINGEBAUT"; fi
) || true

# FUSE fuer AppImage-Programme (ohne dieses Modul meldet sich jedes AppImage mit einem Fehler). Klappt es nicht, bleibt der Bau trotzdem heil
(
  set +e
  DEBIAN_FRONTEND=noninteractive apt-get install -y libfuse2t64 fuse3
  if dpkg -s libfuse2t64 > /dev/null 2>&1; then echo "FUSE EINGEBAUT"; else echo "FUSE NICHT EINGEBAUT"; fi
) || true

# Appstore: nur der SyZ Store ist sichtbar, Discover bleibt fuer Updates im Hintergrund
chmod +x /usr/local/bin/syz-store /etc/skel/Desktop/syz-store.desktop /etc/skel/Desktop/syz-update.desktop
mkdir -p /var/lib/flatpak/exports/share/applications
STORE=/usr/share/applications/org.kde.discover.desktop
if [ -f $STORE ]; then
  sed -i '/^NoDisplay=/d' $STORE
  sed -i '/^\[Desktop Entry\]/a NoDisplay=true' $STORE
fi
find /usr/lib -path '*plugins/discover/kns-backend.so' -delete

# Anmelde- und Startbildschirm
if [ -d /usr/share/sddm/themes/breeze ]; then
  BG=/usr/share/wallpapers/syz/wallpaper.png
  [ -f /usr/share/wallpapers/syz-himmel/contents/images/1672x941.png ] && BG=/usr/share/wallpapers/syz-himmel/contents/images/1672x941.png
  printf '[General]\nbackground=%s\n' "$BG" > /usr/share/sddm/themes/breeze/theme.conf.user
fi
# Startbildschirm: Logo in der Mitte, Ladekreis direkt darunter
THEME=/usr/share/plymouth/themes/syz
cp -r /usr/share/plymouth/themes/spinner $THEME
mv $THEME/spinner.plymouth $THEME/syz.plymouth
cp /usr/share/syz/logo.png $THEME/watermark.png
sed -i -e 's/^Name\(\[[^]]*\]\)\?=.*/Name\1=SyZ/' -e "s|^ImageDir=.*|ImageDir=$THEME|" $THEME/syz.plymouth
for kv in HorizontalAlignment=.5 VerticalAlignment=.62 WatermarkHorizontalAlignment=.5 WatermarkVerticalAlignment=.5; do
  key=$(echo $kv | cut -d= -f1)
  if grep -q "^$key=" $THEME/syz.plymouth; then
    sed -i "s/^$key=.*/$kv/" $THEME/syz.plymouth
  else
    sed -i "/^\[two-step\]/a $kv" $THEME/syz.plymouth
  fi
done
cat $THEME/syz.plymouth
plymouth-set-default-theme syz
update-initramfs -u -k all
gtk-update-icon-cache -f /usr/share/icons/hicolor || true
EOF
chmod +x config/hooks/normal/9000-syz.hook.chroot

. "$SRC/syz-system.sh"

lb build

mv ./*.iso "$SRC/out/syz-os.iso"

# Pruefen: Startet der Stick ohne Menue?
apt-get install -y xorriso
for f in /boot/grub/config.cfg /boot/grub/grub.cfg /isolinux/isolinux.cfg /isolinux/live.cfg; do
  echo "=== $f"
  xorriso -osirrox on -indev "$SRC/out/syz-os.iso" -extract $f /tmp/check.cfg 2>/dev/null && cat /tmp/check.cfg
  rm -f /tmp/check.cfg
done
ls -lh "$SRC/out"
