# Systemeinstellungen von SyZ OS, wird von build.sh eingebunden (Variablen: SRC, INC)

mkdir -p $INC/usr/local/sbin $INC/etc/systemd/system $INC/etc/systemd/logind.conf.d $INC/etc/udev/rules.d
mkdir -p $INC/etc/X11/xorg.conf.d $INC/etc/wireplumber/wireplumber.conf.d $INC/etc/apt/apt.conf.d
mkdir -p $INC/etc/default/grub.d $INC/etc/skel/.config $INC/etc/xdg

# ---------- Energie und Sperre: nichts schaltet von selbst ab ----------
for profil in AC Battery LowBattery; do
  printf '[%s][Display]\nDimDisplayWhenIdle=false\nTurnOffDisplayWhenIdle=false\nLockBeforeTurnOffDisplay=false\n\n' $profil
  printf '[%s][SuspendAndShutdown]\nAutoSuspendAction=0\nLidAction=0\n\n' $profil
done | tee $INC/etc/skel/.config/powerdevilrc > $INC/etc/xdg/powerdevilrc
printf '[Daemon]\nAutolock=false\nLockOnResume=false\nTimeout=0\n' | tee $INC/etc/skel/.config/kscreenlockerrc > $INC/etc/xdg/kscreenlockerrc
# Bildschirmecken: keine Aktion (die Uebersicht links oben stoerte, wenn die Maus in die Ecke kam)
printf '[Effect-overview]\nBorderActivate=9\n\n[Effect-windowview]\nBorderActivate=9\nBorderActivateAll=9\n\n[Effect-cube]\nBorderActivate=9\n\n[Desktops]\nNumber=1\nRows=1\n\n[ElectricBorders]\nTopLeft=None\nTopRight=None\nBottomLeft=None\nBottomRight=None\nTop=None\nBottom=None\nLeft=None\nRight=None\n' | tee $INC/etc/skel/.config/kwinrc > $INC/etc/xdg/kwinrc
printf '[Login]\nIdleAction=ignore\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\n' > $INC/etc/systemd/logind.conf.d/syz.conf
# Anmeldebildschirm: Bildschirm bleibt an
cat > $INC/etc/X11/xorg.conf.d/10-syz-bildschirm.conf <<'EOF'
Section "ServerFlags"
    Option "BlankTime" "0"
    Option "StandbyTime" "0"
    Option "SuspendTime" "0"
    Option "OffTime" "0"
EndSection
EOF
# Festplatten laufen weiter
# Tastatur-Zusatzanschluesse (Multimedia-Tasten) nicht als Maus melden, damit in den Einstellungen die echte Maus vorausgewaehlt ist
cat > $INC/etc/udev/rules.d/91-syz-eingabegeraete.rules <<'EOF'
SUBSYSTEM=="input", ATTRS{name}=="*Consumer Control*", ENV{ID_INPUT_MOUSE}="", ENV{ID_INPUT_POINTINGSTICK}="", ENV{ID_INPUT_TOUCHPAD}=""
SUBSYSTEM=="input", ATTRS{name}=="*System Control*", ENV{ID_INPUT_MOUSE}="", ENV{ID_INPUT_POINTINGSTICK}="", ENV{ID_INPUT_TOUCHPAD}=""
EOF
cat > $INC/etc/udev/rules.d/90-syz-festplatten.rules <<'EOF'
ACTION=="add", SUBSYSTEM=="block", KERNEL=="sd[a-z]", ENV{DEVTYPE}=="disk", ATTR{queue/rotational}=="1", RUN+="/usr/sbin/hdparm -q -B 254 -S 0 /dev/%k"
EOF

# ---------- Ton: Bluetooth/USB vor Line-Ausgang vor Bildschirm ----------
cat > $INC/etc/wireplumber/wireplumber.conf.d/50-syz.conf <<'EOF'
wireplumber.settings = {
  # Programme starten immer hoerbar, ein altes "stumm" wird nicht wiederhergestellt
  node.stream.restore-props = false
}

# Eingebaute Soundkarte: Stereo-Ausgang einschalten
device.profile.priority.rules = [
  {
    matches = [ { device.name = "~alsa_card.pci-.*" } ]
    actions = {
      update-props = {
        priorities = [ "output:analog-stereo+input:analog-stereo", "output:analog-stereo" ]
      }
    }
  }
]

# Hoehere Zahl gewinnt. Nicht eingesteckte Ausgaenge werden uebersprungen.
monitor.alsa.rules = [
  {
    matches = [ { node.name = "~alsa_output.*" } ]
    actions = { update-props = { priority.session = 1500 } }
  }
  {
    matches = [ { node.name = "~alsa_output.*iec958.*" } ]
    actions = { update-props = { priority.session = 500 } }
  }
  {
    matches = [ { node.name = "~alsa_output.*hdmi.*" } ]
    actions = { update-props = { priority.session = 1000 } }
  }
  {
    matches = [ { node.name = "~alsa_output.pci-.*analog.*" } ]
    actions = { update-props = { priority.session = 2000 } }
  }
  {
    matches = [ { node.name = "~alsa_output.usb-.*" } ]
    actions = { update-props = { priority.session = 2500 } }
  }
  {
    # Spielecontroller sind keine Lautsprecher
    matches = [ { node.name = "~alsa_output.usb-Sony.*Wireless_Controller.*" } ]
    actions = { update-props = { node.disabled = true } }
  }
]

monitor.bluez.rules = [
  {
    matches = [ { node.name = "~bluez_output.*" } ]
    actions = { update-props = { priority.session = 3000 } }
  }
]
EOF

# ---------- Ohne Passwort: direkt zum Schreibtisch ----------
cat > $INC/usr/local/sbin/syz-login <<'EOF'
#!/bin/sh
# Hat der einzige Benutzer kein Passwort, wird er ohne Anmeldung angemeldet
CONF=/etc/sddm.conf.d/zz-syz-autologin.conf
users=$(awk -F: '$3 >= 1000 && $3 < 60000 && $7 !~ /(nologin|false)$/ {print $1}' /etc/passwd)
if [ "$(printf '%s\n' "$users" | grep -c .)" = 1 ]; then
  hash=$(getent shadow "$users" | cut -d: -f2)
  # Das Installationsprogramm speichert ein leeres Passwort verschluesselt, hier wird das Feld geleert
  if [ -n "$hash" ] && perl -e 'my $h = $ARGV[0]; exit((crypt("", $h) // "") eq $h ? 0 : 1)' "$hash"; then
    passwd -q -d "$users" && hash=""
  fi
  if [ -z "$hash" ]; then
    printf '[Autologin]\nUser=%s\nSession=plasma\n' "$users" > $CONF
    exit 0
  fi
fi
rm -f $CONF
EOF
cat > $INC/etc/systemd/system/syz-login.service <<'EOF'
[Unit]
Description=SyZ Anmeldung ohne Passwort
ConditionKernelCommandLine=!boot=live
After=local-fs.target
Before=display-manager.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-login
[Install]
WantedBy=multi-user.target
EOF

# ---------- Ohne Passwort: Systemaenderungen mit einem Klick auf OK bestaetigen ----------
cat > $INC/usr/local/sbin/syz-hat-passwort <<'EOF'
#!/bin/sh -p
# Aus PAM aufgerufen: Erfolg, wenn der Benutzer ein Passwort hat
feld=$(getent shadow "$PAM_USER" | cut -d: -f2)
[ -n "$feld" ]
EOF
cat > $INC/usr/local/sbin/syz-polkit <<'EOF'
#!/bin/sh
# Ohne Passwort wuerde die Rueckfrage bei Systemaenderungen sonst sofort und unsichtbar bestaetigt
set -e
SRC=/etc/pam.d/polkit-1
[ -f $SRC ] || SRC=/usr/lib/pam.d/polkit-1
test -f $SRC
grep -q '^@include common-auth' $SRC
awk '/^@include common-auth/ && !fertig {
  print "# SyZ OS: Wer kein Passwort hat, bestaetigt Systemaenderungen mit einem Klick auf OK"
  print "auth [success=2 default=ignore] pam_exec.so quiet seteuid /usr/local/sbin/syz-hat-passwort"
  print "auth optional pam_echo.so Zum Bestätigen auf OK klicken."
  print "auth requisite pam_exec.so quiet expose_authtok /bin/true"
  fertig = 1
}
{ print }' $SRC > /etc/pam.d/polkit-1.neu
mv /etc/pam.d/polkit-1.neu /etc/pam.d/polkit-1
grep -q syz-hat-passwort /etc/pam.d/polkit-1
EOF

# ---------- Startauswahl des PCs: Eintrag "SyZ OS" ----------
cat > $INC/usr/local/sbin/syz-efi <<'EOF'
#!/bin/sh
# Der Eintrag im UEFI heisst sonst nach der Grundlage des Systems
set -e
[ -d /sys/firmware/efi/efivars ] || exit 0
[ -f /boot/efi/EFI/debian/shimx64.efi ] || exit 0
entries() {
  efibootmgr | sed -n "s/^Boot\([0-9A-Fa-f]\{4\}\)\*\{0,1\} $1\(\t.*\)\{0,1\}\$/\1/p"
}
old=$(entries debian)
[ -n "$old" ] || exit 0
part=$(findmnt -no SOURCE /boot/efi | tail -n 1)
disk=$(lsblk -no PKNAME "$part")
number=$(cat "/sys/class/block/$(basename "$part")/partition")
for n in $(entries 'SyZ OS'); do efibootmgr -q -b "$n" -B; done
efibootmgr -q -c -d "/dev/$disk" -p "$number" -L 'SyZ OS' -l '\EFI\debian\shimx64.efi'
for n in $old; do efibootmgr -q -b "$n" -B; done
EOF
cat > $INC/etc/systemd/system/syz-efi.service <<'EOF'
[Unit]
Description=SyZ Starteintrag benennen
ConditionKernelCommandLine=!boot=live
ConditionPathExists=/sys/firmware/efi/efivars
After=local-fs.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-efi
[Install]
WantedBy=multi-user.target
EOF

# ---------- Epic Games Launcher aktuell halten ----------
cat > $INC/etc/systemd/system/syz-epic-update.service <<'EOF'
[Unit]
Description=Epic Games Launcher aktualisieren
ConditionPathExists=/usr/bin/EpicGamesLauncher
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
Nice=10
IOSchedulingPriority=7
ExecStart=/usr/local/sbin/syz-epic update
EOF
cat > $INC/etc/systemd/system/syz-epic-update.timer <<'EOF'
[Unit]
Description=Epic Games Launcher taeglich pruefen
[Timer]
OnBootSec=25min
OnUnitActiveSec=24h
[Install]
WantedBy=timers.target
EOF

# ---------- Name SyZ OS, auch nach Updates ----------
cat > $INC/usr/local/sbin/syz-brand <<'EOF'
#!/bin/sh
# Setzt den Namen SyZ OS ein, laeuft beim Bau und nach jedem Paket-Update
F=/usr/lib/os-release
if [ -f $F ]; then
  sed -i -e 's|^PRETTY_NAME=.*|PRETTY_NAME="SyZ OS 0.4"|' -e 's|^NAME=.*|NAME="SyZ OS"|' \
    -e 's|^VERSION=.*|VERSION="0.4"|' \
    -e 's#^\(HOME_URL\|SUPPORT_URL\|BUG_REPORT_URL\)=.*#\1="https://github.com/patrickseissler-max/syz-os"#' $F
fi
# Im Stick-Betrieb legt das Bau-Werkzeug hier zuletzt eine eigene Datei mit dem alten Namen ab
E=/etc/os-release
if [ -f $F ] && [ -f $E ] && [ ! -L $E ]; then
  zusatz=$(grep -E '^(IMAGE_ID|BUILD_ID)=' $E)
  { cat $F; [ -z "$zusatz" ] || printf '%s\n' "$zusatz"; } > $E
fi
printf 'SyZ OS \\l\n\n' > /etc/issue
printf 'SyZ OS\n' > /etc/issue.net
: > /etc/motd
[ -f /etc/update-motd.d/10-uname ] && chmod -x /etc/update-motd.d/10-uname
# Mitgelieferte Hintergrundbilder und Menueeintraege der Grundlage ausblenden
for d in /usr/share/wallpapers/*; do
  [ -e "$d" ] || [ -L "$d" ] || continue
  case "$(readlink -f "$d")" in
    /usr/share/desktop-base/*) rm -rf "$d"; continue ;;
  esac
  if [ -n "$(find "$d" -lname '*desktop-base*' 2>/dev/null | head -n 1)" ]; then rm -rf "$d"; fi
done
for f in /usr/share/applications/debian-*.desktop /usr/share/applications/calamares.desktop /usr/share/applications/org.kde.plasma.emojier.desktop /usr/share/applications/org.kde.konsole.desktop /usr/share/applications/org.kde.kate.desktop /usr/share/applications/org.kde.kinfocenter.desktop /usr/share/applications/org.kde.partitionmanager.desktop; do
  [ -f "$f" ] || continue
  sed -i '/^NoDisplay=/d' "$f"
  sed -i '/^\[Desktop Entry\]/a NoDisplay=true' "$f"
done
for f in /usr/share/applications/systemsettings.desktop /usr/share/applications/org.kde.systemsettings.desktop; do
  [ -f "$f" ] && sed -i 's/^Icon=.*/Icon=syz-zahnrad/' "$f"
done
# Dolphin heisst bei SyZ OS "Explorer"
f=/usr/share/applications/org.kde.dolphin.desktop
if [ -f "$f" ]; then
  sed -i -E '/^\[Desktop Entry\]/,/^\[/{/^(Name|GenericName)(\[[^]]*\])?=/d}' "$f"
  sed -i '/^\[Desktop Entry\]/a Name=Explorer\nGenericName=Dateiverwaltung' "$f"
fi
# Programmnamen: erst die Aufgabe, dann (wo hilfreich) der Name des Programms. Alte Namen verschwinden auch aus der Suche.
ren() {
  # ren DATEI "Name" "Beschreibung" "Suchworte"
  f="/usr/share/applications/$1"
  [ -f "$f" ] || { echo "UMBENENNEN-FEHLT: $1"; return 0; }
  sed -i -E '/^\[Desktop Entry\]/,/^\[/{/^(Name|GenericName|Keywords)(\[[^]]*\])?=/d}' "$f"
  sed -i "/^\[Desktop Entry\]/a Name=$2\nGenericName=$3\nKeywords=$4" "$f"
  echo "UMBENANNT: $1 -> $2"
}
ren org.kde.gwenview.desktop "Bilderanzeige" "Bilder ansehen" "bilder;fotos;bild;foto;"
ren org.kde.kwrite.desktop "Texteditor" "Einfache Texte bearbeiten" "editor;notepad;text;txt;schreiben;"
ren org.kde.kcalc.desktop "Rechner" "Taschenrechner" "rechner;taschenrechner;"
ren org.kde.ark.desktop "ZIP-Dateien entpacken" "Archive" "zip;entpacken;rar;archiv;"
ren thunderbird.desktop "Email" "Email" "mail;email;e-mail;post;outlook;"
ren org.mozilla.thunderbird.desktop "Email" "Email" "mail;email;e-mail;post;outlook;"
ren vlc.desktop "Videos (VLC)" "Videos und Musik" "video;film;musik;player;"
ren timeshift-gtk.desktop "Sicherung" "Sicherung und Wiederherstellung" "sicherung;backup;wiederherstellen;"
ren org.kde.plasma-systemmonitor.desktop "Task-Manager" "Programme beenden, Leistung" "task;manager;taskmanager;prozesse;"
ren simple-scan.desktop "Scanner" "Dokumente scannen" "scannen;scanner;"
ren system-config-printer.desktop "Drucker" "Drucker einrichten" "drucker;drucken;"
ren libreoffice-writer.desktop 'Textverarbeitung ("Word")' "Texte schreiben" "word;text;brief;dokument;docx;"
ren libreoffice-calc.desktop 'Tabellen ("Excel")' "Tabellen berechnen" "excel;tabelle;xlsx;"
ren libreoffice-impress.desktop 'Präsentationen ("PowerPoint")' "Folien erstellen" "powerpoint;praesentation;folien;pptx;"
ren org.inkscape.Inkscape.desktop "Grafikprogramm" "Zeichnen, Logos, Vektorgrafiken" "grafik;zeichnen;logo;vektor;corel;illustrator;inkscape;svg;"
ren inkscape.desktop "Grafikprogramm" "Zeichnen, Logos, Vektorgrafiken" "grafik;zeichnen;logo;vektor;corel;illustrator;inkscape;svg;"
# Alles ausblenden, was man nicht von Hand aufrufen muss oder was von selbst laeuft
for f in /usr/share/applications/wine*.desktop /usr/share/applications/winetricks.desktop /usr/share/applications/org.kde.discover*.desktop \
         /usr/share/applications/org.kde.plasma.emojier.desktop /usr/share/applications/org.kde.kdeconnect*.desktop \
         /usr/share/applications/org.kde.kwalletmanager*.desktop /usr/share/applications/org.freedesktop.systemd1*.desktop \
         /usr/share/applications/nm-connection-editor.desktop /usr/share/applications/org.kde.plasma.fallback-session*.desktop \
         /usr/share/applications/cups.desktop /usr/share/applications/hplip*.desktop /usr/share/applications/org.kde.print-queue.desktop \
         /usr/share/applications/libreoffice-startcenter.desktop /usr/share/applications/org.kde.okular.desktop /usr/share/applications/libreoffice-draw.desktop /usr/share/applications/libreoffice-math.desktop \
         /usr/share/applications/org.kde.ark.desktop /usr/share/applications/org.kde.spectacle.desktop /usr/share/applications/org.kde.gwenview.desktop /usr/share/applications/org.kde.gwenview*.desktop /usr/share/applications/org.kde.konqueror.desktop /usr/share/applications/konqueror.desktop /usr/share/applications/kfmclient*.desktop /usr/share/applications/org.rncbc.qsynth.desktop /usr/share/applications/qsynth.desktop /usr/share/applications/net.lutris.Lutris.desktop /usr/share/applications/lutris.desktop \
         /usr/share/applications/org.kde.kmenuedit.desktop /usr/share/applications/system-config-printer.desktop /usr/share/applications/timeshift-gtk.desktop /usr/share/applications/org.kde.kde-add-printer.desktop \
         /usr/share/applications/org.kde.kfind.desktop /usr/share/applications/org.kde.drkonqi*.desktop /usr/share/applications/org.kde.keditfiletype.desktop; do
  [ -f "$f" ] || continue
  sed -i '/^NoDisplay=/d' "$f"
  sed -i '/^\[Desktop Entry\]/a NoDisplay=true' "$f"
done
# Zusaetzlich nach Inhalt suchen (Konqueror, Hilfe-Zentrum, ImageMagick): Dateiname und Ordner sind nicht immer die erwarteten
( set +e +o pipefail
  python3 - <<'VERSTECKEN'
import glob, os, re
muster = re.compile(r"^Exec=\s*(\S*/)?(konqueror|kfmclient|khelpcenter|display(-im7\S*)?|import(-im7\S*)?|compare(-im7\S*)?|animate(-im7\S*)?|montage(-im7\S*)?|stream(-im7\S*)?|identify(-im7\S*)?|conjure(-im7\S*)?|composite(-im7\S*)?|mogrify(-im7\S*)?)(\s|$)", re.M)
orte = ["/usr/share/applications", "/usr/local/share/applications", "/usr/share/applications/kde4", "/usr/share/kservices5", "/var/lib/flatpak/exports/share/applications"]
n = 0
for ort in orte:
    for f in glob.glob(ort + "/**/*.desktop", recursive=True):
        try:
            t = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "NoDisplay=true" in t or not muster.search(t) or "syz-" in os.path.basename(f):
            continue
        t = re.sub(r"^NoDisplay=.*\n?", "", t, flags=re.M)
        t = t.replace("[Desktop Entry]", "[Desktop Entry]\nNoDisplay=true", 1)
        open(f, "w", encoding="utf-8").write(t)
        print("VERSTECKT:", f)
        n += 1
print("VERSTECKT INSGESAMT:", n)
VERSTECKEN
) || true
# Rechtsklick: das englisch-technische "Komprimieren" von Ark entfaellt, dafuer gibt es "ZIP-Datei erstellen" (syz-zip)
find /usr/lib -name 'compressfileitemaction.so' -print -delete
# Bilderanzeige: Fenster mindestens so breit, dass die ganze Werkzeugleiste sichtbar bleibt (auch bei kleinen Bildern)
mkdir -p /etc/skel/.config
cat > /etc/skel/.config/kwinrulesrc <<'KWR'
[General]
count=1
rules=syz-gwenview-breite

[syz-gwenview-breite]
Description=Bilderanzeige: Mindestbreite
wmclass=gwenview
wmclasscomplete=false
wmclassmatch=2
minsize=760,420
minsizerule=2
KWR
# Bilderanzeige (Gwenview): Werkzeugleiste mit Bearbeitung statt Haus/Ansehen/Seitenleiste
( set +e; python3 /usr/local/sbin/syz-gwenview-leiste ) || true
# Rechtsklick-Menue aufraeumen: Zusatzmodule fuer Teilen, Stichwoerter, Aktivitaeten, "In neuen Ordner verschieben"
( set +e +o pipefail
echo "KFILEITEMACTIONS VORHER:"; find /usr/lib /usr/share/kio/servicemenus /usr/share/kservices5 -ipath '*fileitemaction*' -o -ipath '*servicemenus*' 2>/dev/null | sort | sed 's/^/  /'
) || true
find /usr/lib -ipath '*kfileitemaction*' \( -iname '*tags*' -o -iname '*share*' -o -iname '*activit*' -o -iname '*newfolder*' -o -iname '*movetonew*' -o -iname '*folderwithselection*' -o -iname '*compress*' -o -iname '*kdeconnect*' \) -print -delete
find /usr/share/kio/servicemenus /usr/share/kservices5/ServiceMenus -iname '*ark*' -o -iname '*compress*' -o -iname '*extract*' 2>/dev/null | grep -v syz | while read f; do echo "SERVICEMENU ENTFERNT: $f"; rm -f "$f"; done
# Eigene Eintraege im Dateimanager-Menue ausblenden: Adresse kopieren, Hier duplizieren, Terminal hier oeffnen
mkdir -p /etc/skel/.config; printf '[ContextMenu]\nShowCopyLocation=false\nShowOpenTerminal=false\n' > /etc/skel/.config/dolphinrc
# Menuekategorie "Dienstprogramme" heisst bei Windows "Zubehoer"
for f in /usr/share/desktop-directories/*utilities*.directory /usr/share/desktop-directories/*Utility*.directory; do
  [ -f "$f" ] || continue
  sed -i -E '/^Name(\[[^]]*\])?=/d' "$f"
  sed -i '/^\[Desktop Entry\]/a Name=Zubehör' "$f"
done
# Thunderbird heisst auch im Programm selbst (Fenstertitel, Ueber-Dialog) "Email": Markentexte in omni.ja und Sprachpaket aendern
python3 - <<'PYMAIL' || echo "EMAIL-NAME-FEHLER"
import glob, os, re, shutil, zipfile
ziele = []
for wurzel in ("/usr/lib/thunderbird", "/usr/share/thunderbird", "/usr/lib/mozilla", "/usr/share/mozilla"):
    for d, _, fs in os.walk(wurzel, followlinks=True):
        for f in fs:
            if f.endswith(".xpi") or f == "omni.ja":
                ziele.append(os.path.realpath(os.path.join(d, f)))
ziele = sorted(set(ziele))
print("EMAIL-NAME: gefundene Pakete", ziele)
muster = re.compile(r"(^|/)(brand\.(properties|dtd|ftl)|brand-[a-z]+\.ftl)$")
for z in ziele:
    try:
        with zipfile.ZipFile(z) as zf:
            namen = [n for n in zf.namelist() if muster.search(n) or (z.endswith('.xpi') and n.endswith(('.ftl', '.dtd', '.properties')))]
            if not namen:
                continue
            daten = {n: zf.read(n) for n in namen}
        neu = {}
        for n, d in daten.items():
            t = d.decode("utf-8", "replace")
            t2 = re.sub(r"(?i)(?<![A-Za-z/.])(Mozilla )?Thunderbird(?![A-Za-z./-])", lambda m: "Email", t) if ("Thunderbird" in t) else t
            if t2 != t:
                neu[n] = t2.encode("utf-8")
        if not neu:
            print("EMAIL-NAME: schon angepasst", z); continue
        tmp = z + ".neu"
        with zipfile.ZipFile(z) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            for i in src.infolist():
                dst.writestr(i, neu.get(i.filename, src.read(i.filename)))
        shutil.move(tmp, z)
        print("EMAIL-NAME: angepasst", z, list(neu))
    except Exception as e:
        print("EMAIL-NAME-FEHLER", z, e)
PYMAIL
rm -rf /root/.cache/thunderbird /home/*/.cache/thunderbird 2>/dev/null || true
[ -x /usr/local/sbin/syz-mo ] && /usr/local/sbin/syz-mo > /dev/null 2>&1 || true
exit 0
EOF
echo 'DPkg::Post-Invoke { "if [ -x /usr/local/sbin/syz-brand ]; then /usr/local/sbin/syz-brand; fi"; };' > $INC/etc/apt/apt.conf.d/99syz-brand
cat > $INC/etc/systemd/system/syz-name.service <<'EOF'
[Unit]
Description=SyZ Name
After=local-fs.target
Before=display-manager.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-brand
[Install]
WantedBy=multi-user.target
EOF
printf 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash loglevel=3 nowatchdog"\nGRUB_RECORDFAIL_TIMEOUT=0\nGRUB_DISABLE_RECOVERY=true\n' > $INC/etc/default/grub.d/92-syz-fast.cfg
printf 'GRUB_DISTRIBUTOR="Debian"\nGRUB_BACKGROUND=""\n' > $INC/etc/default/grub.d/91-syz-name.cfg

# ---------- Deinstallieren im Startmenue ----------
mkdir -p $INC/usr/local/bin
cat > $INC/usr/local/bin/syz-uninstall <<'EOF'
#!/usr/bin/env python3
"""Deinstallieren aus dem Startmenue: fragt, entfernt, egal woher das Programm kommt."""
import os
import subprocess
import sys
import urllib.parse

FLATPAK_DIR = "/var/lib/flatpak/exports/share/applications"
DIRS = ["/usr/local/share/applications", "/usr/share/applications", FLATPAK_DIR,
        os.path.expanduser("~/.local/share/applications")]
# Diese Programme gehoeren zum System und bleiben
PROTECTED = {"systemsettings", "org.kde.dolphin", "syz-store", "org.kde.plasma-systemmonitor",
             "org.kde.discover", "org.kde.plasma.discover", "syz-pdf"}
PROTECTED_PACKAGES = {"dolphin", "systemsettings", "plasma-systemmonitor", "plasma-discover",
                      "kde-plasma-desktop", "plasma-desktop", "plasma-workspace", "calamares", "kio", "sddm"}
CHROME_MARK = "/var/lib/syz/no-chrome"


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def desktop_file(name):
    for folder in DIRS:
        path = os.path.join(folder, name + ".desktop")
        if os.path.isfile(path):
            return path
    low = name.lower()
    for folder in DIRS:
        try:
            files = sorted(os.listdir(folder))
        except OSError:
            continue
        for f in files:
            if f.lower().endswith(".desktop") and f.lower().startswith(low):
                return os.path.join(folder, f)
    return ""


def display_name(path, fallback):
    best = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if line.startswith("Name[de]="):
                    return line.split("=", 1)[1].strip()
                if line.startswith("Name=") and not best:
                    best = line.split("=", 1)[1].strip()
    except OSError:
        pass
    return best or fallback


def ask(text, title="Deinstallieren", yesno=False):
    if os.environ.get("SYZ_UNINSTALL_YES"):
        print(text)
        return True
    if yesno:
        return subprocess.run(["kdialog", "--title", title, "--yes-label", "Ja", "--no-label", "Nein",
                               "--yesno", text]).returncode == 0
    subprocess.run(["kdialog", "--title", title, "--msgbox", text])
    return True


def elevated(args):
    if os.geteuid() == 0:
        return args
    free = run(["sudo", "-n", "true"]).returncode == 0
    return (["sudo", "-n"] if free else ["pkexec"]) + args


def package_of(path):
    result = run(["dpkg", "-S", path])
    if result.returncode != 0 or not result.stdout:
        return ""
    return result.stdout.split(":", 1)[0].strip()


def removal_size(package):
    result = run(["apt-get", "-s", "remove", package])
    return sum(1 for line in result.stdout.splitlines() if line.startswith("Remv "))


def main():
    args = [a for a in sys.argv[1:] if a != "--assume-yes"]
    if "--assume-yes" in sys.argv:
        os.environ["SYZ_UNINSTALL_YES"] = "1"
    if not args:
        return 2
    name = urllib.parse.unquote(args[-1])
    for prefix in ("appstream://", "appstream:"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    if name.endswith(".desktop"):
        name = name[:-len(".desktop")]
    path = desktop_file(name)
    if not path:
        ask("Dieses Programm wurde nicht gefunden. Es kann hier nicht entfernt werden.")
        return 1
    ident = os.path.basename(path)[:-len(".desktop")]
    shown = display_name(path, ident)
    if ident in PROTECTED or name in PROTECTED:
        ask(shown + " gehört zu SyZ OS und kann nicht entfernt werden.")
        return 1
    flatpak = path.startswith(FLATPAK_DIR) or "/flatpak/exports/" in path
    package = "" if flatpak else package_of(path)
    if not flatpak and not package:
        ask(shown + " wurde nicht über die Paketverwaltung installiert und kann hier nicht entfernt werden.")
        return 1
    if package in PROTECTED_PACKAGES or (package and removal_size(package) > 3):
        ask(shown + " gehört zum System. Wenn du es entfernst, fehlt dir danach etwas Wichtiges.")
        return 1
    if not ask(shown + " wirklich entfernen?", yesno=True):
        return 0
    if flatpak:
        command = ["flatpak", "uninstall", "-y", "--noninteractive", "--system", ident]
    elif package == "google-chrome-stable":
        command = ["sh", "-c", "apt-get remove -y google-chrome-stable && mkdir -p /var/lib/syz && touch " + CHROME_MARK]
    else:
        command = ["apt-get", "remove", "-y", package]
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    result = subprocess.run(elevated(command), capture_output=True, text=True, env=env)
    if result.returncode != 0:
        print(result.stdout[-1500:], result.stderr[-1500:])
        ask(shown + " konnte nicht entfernt werden.")
        return 1
    # Verknuepfungen auf dem Schreibtisch und im Benutzerordner mit entfernen
    for folder in (os.path.expanduser("~/Desktop"), os.path.expanduser("~/Schreibtisch"),
                   os.path.expanduser("~/.local/share/applications")):
        for link in (os.path.join(folder, ident + ".desktop"), os.path.join(folder, name + ".desktop")):
            if os.path.lexists(link):
                try:
                    os.remove(link)
                except OSError:
                    pass
    subprocess.run(["kbuildsycoca6", "--noincremental"], capture_output=True)
    ask(shown + " wurde entfernt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF
cat > $INC/usr/local/sbin/syz-mo <<'EOF'
#!/usr/bin/env python3
"""Ersetzt im deutschen Startmenue den Text 'Deinstallieren oder Erweiterungen verwalten' durch 'Deinstallieren'."""
import glob
import os
import struct
import sys

KEY = b"Uninstall or Manage Add-Ons"
NEW = "Deinstallieren".encode("utf-8")


def patch(path):
    data = open(path, "rb").read()
    if KEY not in data or len(data) < 28:
        return 0
    magic = struct.unpack("<I", data[:4])[0]
    if magic == 0x950412de:
        e = "<"
    elif magic == 0xde120495:
        e = ">"
    else:
        return 0
    _, _, count, o_off, t_off, _, _ = struct.unpack(e + "7I", data[:28])
    entries, changed = [], 0
    for i in range(count):
        ol, oo = struct.unpack(e + "II", data[o_off + 8 * i:o_off + 8 * i + 8])
        tl, to = struct.unpack(e + "II", data[t_off + 8 * i:t_off + 8 * i + 8])
        orig, trans = data[oo:oo + ol], data[to:to + tl]
        if KEY in orig.split(b"\0")[0]:
            trans, changed = NEW, changed + 1
        entries.append((orig, trans))
    if not changed:
        return 0
    entries.sort(key=lambda item: item[0])
    n = len(entries)
    start = 28 + 16 * n
    blob, o_table, t_table = b"", [], []
    for orig, _ in entries:
        o_table.append((len(orig), start + len(blob)))
        blob += orig + b"\0"
    for _, trans in entries:
        t_table.append((len(trans), start + len(blob)))
        blob += trans + b"\0"
    out = struct.pack(e + "7I", magic, 0, n, 28, 28 + 8 * n, 0, start)
    for length, offset in o_table + t_table:
        out += struct.pack(e + "II", length, offset)
    out += blob
    tmp = path + ".syz-tmp"
    with open(tmp, "wb") as handle:
        handle.write(out)
    os.replace(tmp, path)
    return changed


def main():
    files = sys.argv[1:] or glob.glob("/usr/share/locale/de/LC_MESSAGES/*.mo")
    total = 0
    for path in files:
        try:
            total += patch(path)
        except OSError as error:
            print("Fehler:", path, error)
    print("syz-mo: %d Eintraege geaendert" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF

# ---------- Installationsprogramm ----------
mkdir -p $INC/usr/share/syz/installer
cat > $INC/usr/share/syz/installer/branding.desc <<'EOF'
---
componentName:  debian
welcomeStyleCalamares: false
welcomeExpandingLogo: true
windowExpanding: normal
windowSize: 900px,600px
windowPlacement: center
sidebar: widget
navigation: widget
strings:
    productName:         "SyZ OS"
    shortProductName:    "SyZ OS"
    version:             "0.4"
    shortVersion:        "0.4"
    versionedName:       "SyZ OS 0.4"
    shortVersionedName:  "SyZ OS 0.4"
    bootloaderEntryName: "SyZ OS"
    productUrl:          "https://github.com/patrickseissler-max/syz-os"
    supportUrl:          "https://github.com/patrickseissler-max/syz-os"
    knownIssuesUrl:      "https://github.com/patrickseissler-max/syz-os"
    releaseNotesUrl:     "https://github.com/patrickseissler-max/syz-os"
images:
    productIcon:         "syz.png"
    productLogo:         "syz.png"
    productWelcome:      "welcome.png"
slideshow:               "show.qml"
slideshowAPI:            2
style:
    SidebarBackground:        "#0b1020"
    SidebarText:              "#ffffff"
    SidebarTextCurrent:       "#07101c"
    SidebarBackgroundCurrent: "#2dd4bf"
EOF
cat > $INC/usr/share/syz/installer/show.qml <<'EOF'
import QtQuick 2.0
import calamares.slideshow 1.0

Presentation {
    id: presentation
    function onActivate() { }
    function onLeave() { }

    Slide {
        Rectangle {
            width: presentation.width
            height: presentation.height
            anchors.centerIn: parent
            color: "#0b1020"
            Image {
                id: logo
                source: "syz.png"
                width: 160
                height: 160
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.verticalCenter: parent.verticalCenter
                anchors.verticalCenterOffset: -50
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.top: logo.bottom
                anchors.topMargin: 28
                color: "white"
                font.pixelSize: 20
                horizontalAlignment: Text.AlignHCenter
                text: "SyZ OS wird installiert.\nBitte warten und den Stick eingesteckt lassen."
            }
        }
    }
}
EOF
cat > /tmp/welcome.svg <<EOF
<svg xmlns="http://www.w3.org/2000/svg" width="800" height="360" viewBox="0 0 800 360">
<rect width="800" height="360" rx="24" fill="#0b1020"/>
<svg x="260" y="40" width="280" height="280" viewBox="0 0 512 512">$LOGOINNER</svg>
</svg>
EOF
rsvg-convert /tmp/welcome.svg -o $INC/usr/share/syz/installer/welcome.png
rsvg-convert -w 256 -h 256 "$SRC/logo.svg" -o $INC/usr/share/syz/installer/syz.png

cat > $INC/usr/share/syz/installer/bootloader-config <<'EOF'
#!/bin/bash
# Installiert den Startlader aus den mitgelieferten Paketen, ohne Internet
set -e
CHROOT=$(mount | grep proc | grep calamares | awk '{print $3}' | sed -e "s#/proc##g")
test -n "$CHROOT"
mkdir -p "$CHROOT/tmp/syz-apt/partial"
APT=(chroot "$CHROOT" env DEBIAN_FRONTEND=noninteractive apt-get -y
     -o Dir::Etc::sourcelist=/usr/share/syz/repo.list -o Dir::Etc::sourceparts=-
     -o Dir::State::Lists=/tmp/syz-apt -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= -o APT::Sandbox::User=root)
"${APT[@]}" update
if [ "$(mount | grep "$CHROOT " | cut -c -16)" = "/dev/mapper/luks" ]; then
    echo "UMASK=0077" > "$CHROOT/etc/initramfs-tools/conf.d/initramfs-permissions"
    "${APT[@]}" install cryptsetup-initramfs cryptsetup keyutils
fi
if [ -d /sys/firmware/efi/efivars ]; then
    echo " * Startlader fuer UEFI"
    # Mit signiertem Startprogramm (shim + signiertes GRUB), damit der PC auch mit eingeschaltetem Secure Boot startet
    "${APT[@]}" install grub-efi grub-efi-amd64-signed shim-signed efibootmgr os-prober
else
    echo " * Startlader fuer BIOS"
    "${APT[@]}" install grub-pc os-prober
fi
rm -rf "$CHROOT/tmp/syz-apt"
# Andere Betriebssysteme im Startmenue anbieten
sed -i "s/#GRUB_DISABLE_OS_PROBER=false/GRUB_DISABLE_OS_PROBER=false/g" "$CHROOT/etc/default/grub"
chroot "$CHROOT" /usr/sbin/update-grub
EOF

cat > config/hooks/normal/9100-syz-system.hook.chroot <<'EOF'
#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
chmod +x /usr/local/sbin/syz-hat-passwort /usr/local/sbin/syz-polkit /usr/local/sbin/syz-login /usr/local/sbin/syz-efi /usr/local/sbin/syz-brand /usr/local/sbin/syz-epic /usr/local/bin/syz-flatpak
# Laufwerke einhaengen ohne Berechtigungsfenster (angemeldeter Nutzer am eigenen Rechner)
mkdir -p /etc/polkit-1/rules.d
cat > /etc/polkit-1/rules.d/49-syz-laufwerke.rules <<'POLEOF'
polkit.addRule(function(action, subject) {
    if (subject.local && subject.active &&
        (action.id == "org.freedesktop.udisks2.filesystem-mount" ||
         action.id == "org.freedesktop.udisks2.filesystem-mount-system" ||
         action.id == "org.freedesktop.udisks2.filesystem-mount-other-seat")) {
        return polkit.Result.YES;
    }
});
POLEOF
/usr/local/sbin/syz-polkit
cat /etc/pam.d/polkit-1
systemctl enable syz-name.service syz-login.service syz-efi.service syz-epic-update.timer
python3 -c 'import gi; gi.require_version("Flatpak", "1.0"); from gi.repository import Flatpak'

# Startlader mitliefern: Pakete liegen im System und werden bei der Installation von dort geholt
REPO=/usr/share/syz/repo
mkdir -p $REPO /tmp/syz-dl/partial
apt-get update
for pakete in "grub-efi grub-efi-amd64-signed shim-signed efibootmgr" "grub-pc" "cryptsetup-initramfs cryptsetup keyutils"; do
  apt-get -y --download-only -o Dir::Cache::archives=/tmp/syz-dl -o APT::Sandbox::User=root install $pakete
done
# Dazu die Hauptpakete, auch wenn sie beim Bauen schon installiert sind
(
  cd /tmp/syz-dl
  for p in grub-common grub2-common grub-pc grub-pc-bin grub-efi grub-efi-amd64 grub-efi-amd64-bin \
      grub-efi-amd64-signed grub-efi-amd64-unsigned shim-signed shim-signed-common shim-unsigned \
      shim-helpers-amd64-signed efibootmgr mokutil os-prober cryptsetup cryptsetup-bin cryptsetup-initramfs keyutils; do
    if apt-cache show "$p" > /dev/null 2>&1; then apt-get -o APT::Sandbox::User=root download "$p"; else echo "OHNE: $p"; fi
  done
)
cp /tmp/syz-dl/*.deb $REPO/
rm -rf /tmp/syz-dl
(cd $REPO && apt-ftparchive packages . > Packages)
echo "deb [trusted=yes] file:$REPO ./" > /usr/share/syz/repo.list
ls $REPO
# Pruefen: Reicht der mitgelieferte Vorrat ohne andere Quellen?
mkdir -p /tmp/syz-pruef/partial
OFF=(apt-get -o Dir::Etc::sourcelist=/usr/share/syz/repo.list -o Dir::Etc::sourceparts=- -o Dir::State::Lists=/tmp/syz-pruef -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=)
"${OFF[@]}" update
"${OFF[@]}" install --simulate grub-efi > /dev/null
"${OFF[@]}" install --simulate grub-pc > /dev/null
"${OFF[@]}" install --simulate cryptsetup-initramfs cryptsetup keyutils > /dev/null
rm -rf /tmp/syz-pruef

# Installationsprogramm: Aussehen, Name, Passwort freiwillig
SRCI=/usr/share/syz/installer
HELPER=/usr/share/calamares/helpers/calamares-bootloader-config
test -f $HELPER
install -m 755 $SRCI/bootloader-config $HELPER
BRAND=/etc/calamares/branding/debian
test -f $BRAND/branding.desc
cp $SRCI/branding.desc $SRCI/show.qml $SRCI/syz.png $SRCI/welcome.png $BRAND/
# Passwort-Satz im Installationsprogramm: "(optional)" einfuegen (eigene Uebersetzungsdatei, fehlerfrei auch wenn es nicht klappt)
(
  set +e
  mkdir -p $BRAND/lang
  cat > /tmp/syz-pw.ts <<'TS'
<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="de">
<context><name>Page_UserSetup</name><message><source>Choose a password to keep your account safe.</source><translation>Wählen Sie (optional) ein Passwort, um Ihr Konto zu sichern.</translation></message></context>
</TS>
TS
  LR=""
  for c in /usr/lib/qt6/bin/lrelease /usr/bin/lrelease6 /usr/bin/lrelease-qt6; do [ -x "$c" ] && LR="$c" && break; done
  NEU=0
  if [ -z "$LR" ]; then
    apt-get update -qq; apt-get install -y qt6-l10n-tools && NEU=1
    for c in /usr/lib/qt6/bin/lrelease /usr/bin/lrelease6 /usr/bin/lrelease-qt6; do [ -x "$c" ] && LR="$c" && break; done
  fi
  echo "LRELEASE: $LR"
  [ -n "$LR" ] && "$LR" /tmp/syz-pw.ts -qm $BRAND/lang/calamares-debian_de.qm
  [ "$NEU" = 1 ] && apt-get purge -y qt6-l10n-tools
  ls -l $BRAND/lang
  python3 - <<'CHK'
import sys
from PyQt6.QtCore import QCoreApplication, QTranslator
app = QCoreApplication(sys.argv)
t = QTranslator()
ok = t.load("/etc/calamares/branding/debian/lang/calamares-debian_de.qm")
print("PASSWORT-UEBERSETZUNG:", ok, t.translate("Page_UserSetup", "Choose a password to keep your account safe."))
CHK
  # Calamares' eigene Uebersetzung hat Vorrang vor der Branding-Uebersetzung. Daher den Quelltext im Benutzer-Modul gleich lang auf Deutsch ersetzen (ohne Uebersetzung wird er unveraendert angezeigt)
  python3 - <<'PWPATCH'
import os
alt = b"Choose a password to keep your account safe."
neu = "Passwort zum Sichern des Kontos (optional).".encode("utf-8")
assert len(neu) <= len(alt), (len(neu), len(alt))
neu = neu + b"\0" * (len(alt) - len(neu))
n = 0
for root in ("/usr/lib", "/usr/share/calamares", "/etc/calamares"):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) or ".so" not in f or "calamares" not in p.lower():
                continue
            try:
                b = open(p, "rb").read()
            except Exception:
                continue
            if alt in b:
                open(p, "wb").write(b.replace(alt, neu))
                n += 1
                print("PASSWORT-SATZ GEPATCHT:", p)
print("PASSWORT-SATZ DATEIEN:", n)
PWPATCH
) || true
# Hinweis bei "Parallel dazu installieren": gross und deutlich, dass man den Platz fuer SyZ OS selbst einstellen muss
(
  set +e
  python3 - <<'PLATZPATCH'
import os, re
muster = re.compile(rb"Select (?:a )?partition to shrink[^\0]*")
n = 0
for root in ("/usr/lib", "/usr/share/calamares", "/etc/calamares"):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) or ".so" not in f or "calamares" not in p.lower():
                continue
            try:
                b = open(p, "rb").read()
            except Exception:
                continue
            fund = muster.findall(b)
            if not fund:
                continue
            for alt in set(fund):
                for text in ("<h2>SyZ-Platz: Partition anklicken, Regler ziehen!</h2>",
                             "<h2>Partition anklicken, Platz einstellen!</h2>",
                             "<b>Partition anklicken, Platz einstellen!</b>"):
                    neu = text.encode("utf-8")
                    if len(neu) <= len(alt):
                        break
                else:
                    print("PLATZ-HINWEIS: zu kurz fuer", alt); continue
                b = b.replace(alt, neu + b"\0" * (len(alt) - len(neu)))
                print("PLATZ-HINWEIS GEPATCHT:", p, alt, "->", text)
                n += 1
            open(p, "wb").write(b)
print("PLATZ-HINWEIS DATEIEN:", n)
PLATZPATCH
) || true
# Partitionsseite: die beiden Auswahlpunkte heissen "Parallel zu Windows installieren" und "Festplatte loeschen und nur SyZ OS installieren".
# Gleich langer Austausch im englischen Quelltext (dann greift Calamares' eigene Uebersetzung nicht mehr und der Text bleibt, wie er ist)
(
  set +e
  python3 - <<'TITELPATCH'
import os, re
ERSATZ = [
    (re.compile(rb"<strong>Install alongside</strong><br/>[^\0]*"), [
        "<strong>Empfohlen: Parallel zu Windows installieren</strong><br/>Windows bleibt erhalten.",
        "<strong>Empfohlen: Parallel zu Windows installieren</strong>",
        "<strong>Parallel zu Windows installieren</strong>"]),
    (re.compile(rb"<strong>Replace a partition</strong><br/>[^\0]*"), [
        "<strong>Nicht empfohlen: Partition ersetzen</strong><br/>Nur Experten!",
        "<strong>Nicht empfohlen: Partition ersetzen</strong>",
        "<strong>Nicht empfohlen: Ersetzen</strong>"]),
    (re.compile(rb"<strong>Erase disk</strong><br/>[^\0]*"), [
        '<strong>Festplatte löschen und nur SyZ OS installieren</strong><br/>Alle Daten gehen <font color="red">verloren</font>.',
        '<strong>Festplatte löschen und nur SyZ OS installieren</strong><br/>Alle Daten gehen verloren.',
        "<strong>Festplatte löschen und nur SyZ OS installieren</strong>"]),
]
n = 0
for root in ("/usr/lib", "/usr/share/calamares", "/etc/calamares"):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) or ".so" not in f or "calamares" not in p.lower():
                continue
            try:
                b = open(p, "rb").read()
            except Exception:
                continue
            geaendert = False
            for muster, varianten in ERSATZ:
                for alt in set(muster.findall(b)):
                    for v in varianten:
                        neu = v.encode("utf-8")
                        if len(neu) <= len(alt):
                            b = b.replace(alt, neu + b"\0" * (len(alt) - len(neu)))
                            print("AUSWAHL-TITEL GEPATCHT:", p, len(alt), "->", len(neu), v[:60])
                            n += 1
                            geaendert = True
                            break
                    else:
                        print("AUSWAHL-TITEL ZU KURZ:", p, alt[:80])
            if geaendert:
                open(p, "wb").write(b)
print("AUSWAHL-TITEL INSGESAMT:", n)
TITELPATCH
) || true
# Seitenleiste im Dateimanager: "Wechselmedien" heisst hier "Laufwerke" (Übersetzungsdateien neu erzeugen)
(
  set +e
  for mo in $(grep -rl --include=*.mo "Wechselmedien" /usr/share/locale/de/LC_MESSAGES 2>/dev/null); do
    if msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null; then
      sed -i 's/^msgstr "Wechselmedien"$/msgstr "Laufwerke"/' /tmp/syz-t.po
      if msgfmt /tmp/syz-t.po -o /tmp/syz-t.mo 2>/dev/null; then cp /tmp/syz-t.mo "$mo"; echo "LAUFWERKE GEPATCHT: $mo"; fi
    fi
  done
  # Ueberschrift "Fremdgeraet" in der Seitenleiste heisst "Netzwerk"
  for mo in $(grep -rl -a --include=*.mo "Fremdgerät" /usr/share/locale/de/LC_MESSAGES 2>/dev/null); do
    if msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null; then
      perl -0pi -e 's/(msgid "Remote"\nmsgstr )"Fremdgerät"/$1"Netzwerk"/g' /tmp/syz-t.po
      if msgfmt /tmp/syz-t.po -o /tmp/syz-t.mo 2>/dev/null && ! cmp -s /tmp/syz-t.mo "$mo"; then cp /tmp/syz-t.mo "$mo"; echo "NETZWERK-UEBERSCHRIFT GEPATCHT: $mo"; fi
    fi
  done
  # Der Ordner heisst auf der Platte "Desktop", also soll er auch so in der Seitenleiste stehen
  for mo in $(ls /usr/share/locale/de/LC_MESSAGES/kio*.mo /usr/share/locale/de/LC_MESSAGES/dolphin*.mo /usr/share/locale/de/LC_MESSAGES/libkonq*.mo 2>/dev/null); do
    if msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null; then
      perl -0pi -e 's/(msgid "Desktop"\nmsgstr )"Arbeitsfläche"/$1"Desktop"/g' /tmp/syz-t.po
      if grep -q 'msgid "Desktop"' /tmp/syz-t.po && msgfmt /tmp/syz-t.po -o /tmp/syz-t.mo 2>/dev/null && ! cmp -s /tmp/syz-t.mo "$mo"; then cp /tmp/syz-t.mo "$mo"; echo "DESKTOP-NAME GEPATCHT: $mo"; fi
    fi
  done
  # Das Hauptlaufwerk heisst "C:" statt "Root"
  for mo in $(ls /usr/share/locale/de/LC_MESSAGES/kio*.mo /usr/share/locale/de/LC_MESSAGES/dolphin*.mo /usr/share/locale/de/LC_MESSAGES/solid*.mo /usr/share/locale/de/LC_MESSAGES/libkonq*.mo 2>/dev/null); do
    if msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null; then
      perl -0pi -e 's/(msgid "Root"\nmsgstr )"[^"\n]*"/$1"C:"/g' /tmp/syz-t.po
      if msgfmt /tmp/syz-t.po -o /tmp/syz-t.mo 2>/dev/null && ! cmp -s /tmp/syz-t.mo "$mo"; then cp /tmp/syz-t.mo "$mo"; echo "ROOT-NAME GEPATCHT: $mo"; fi
    fi
  done
  rm -f /tmp/syz-t.po /tmp/syz-t.mo
) || true
# "Root" (Laufwerksname in der Seitenleiste): alle deutschen Uebersetzungen durchsuchen und anpassen, Fundstellen protokollieren
(
  set +e +o pipefail
  for mo in $(grep -rl -a --include=*.mo -e "Root" -e "root" /usr/share/locale/de/LC_MESSAGES 2>/dev/null); do
    msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null || continue
    if grep -q -i -E '^msgid "root"$|^msgstr "root"$|^msgid "Root"$' /tmp/syz-t.po; then
      echo "ROOT-FUNDSTELLE: $mo"; grep -n -i -B2 -A1 -E '^msgid "root"$|^msgstr "root"$' /tmp/syz-t.po | head -12 | sed 's/^/    /'
    fi
  done
  rm -f /tmp/syz-t.po /tmp/syz-t.mo
  echo "ROOT-QUELLEN (nicht uebersetzt):"; grep -rl -a -e '"Root"' /usr/lib/x86_64-linux-gnu/libSolid* /usr/lib/x86_64-linux-gnu/libKF6KIO* /usr/bin/dolphin 2>/dev/null | head
) || true
# Meldung "Neues Geraet erkannt": Ereignis in den Benachrichtigungsdateien suchen und die allgemeine Meldung abschalten
# (der Bluetooth-Hinweis "Verbunden: <Name>" zeigt den Geraetenamen selbst)
( set +e +o pipefail
  python3 - <<'MELDUNG'
import glob, re, os
gefunden = []
for f in glob.glob("/usr/share/knotifications6/*.notifyrc") + glob.glob("/usr/share/knotifications5/*.notifyrc"):
    t = open(f, encoding="utf-8", errors="replace").read()
    for m in re.finditer(r"^\[Event/([^\]]+)\]\n(.*?)(?=^\[|\Z)", t, re.S | re.M):
        block = m.group(2)
        if re.search(r"^Name(\[de\])?=.*(Neues Gerät|New device|Gerät erkannt|Device detected|Device plugged in|Gerät angeschlossen)", block, re.M | re.I):
            gefunden.append((os.path.basename(f), m.group(1)))
            print("MELDUNG-EREIGNIS:", f, m.group(1), [l for l in block.splitlines() if l.startswith("Name")][:2])
if not gefunden:
    print("MELDUNG-EREIGNIS: keines gefunden")
os.makedirs("/etc/skel/.config", exist_ok=True)
for datei, ereignis in gefunden:
    rc = "/etc/skel/.config/" + datei
    with open(rc, "a", encoding="utf-8") as fh:
        fh.write("\n[Event/%s]\nAction=\n" % ereignis)
    print("MELDUNG ABGESCHALTET:", rc, ereignis)
MELDUNG
) || true
# Ueberall "Desktop" statt "Arbeitsflaeche" (Uebersetzungsdateien und Menueeintraege)
(
  set +e
  n=0
  for mo in $(grep -rl --include=*.mo "Arbeitsfl" /usr/share/locale/de/LC_MESSAGES 2>/dev/null); do
    if msgunfmt "$mo" -o /tmp/syz-t.po 2>/dev/null; then
      perl -0pi -e 's/Arbeitsflächen(?=[a-zäöüß-])/Desktop/g; s/Arbeitsflächen/Desktops/g; s/Arbeitsfläche(?=[a-zäöüß])/Desktop/g; s/Arbeitsfläche/Desktop/g; s/arbeitsfläche/desktop/g' /tmp/syz-t.po
      if msgfmt /tmp/syz-t.po -o /tmp/syz-t.mo 2>/dev/null; then cp /tmp/syz-t.mo "$mo"; n=$((n+1)); fi
    fi
  done
  rm -f /tmp/syz-t.po /tmp/syz-t.mo
  echo "DESKTOP-WORT: Uebersetzungsdateien geaendert: $n"
  for f in $(grep -rl "Arbeitsfl" /usr/share/applications /usr/share/kservices5 /usr/share/kglobalaccel 2>/dev/null); do
    perl -pi -e 's/Arbeitsflächen/Desktops/g; s/Arbeitsfläche/Desktop/g' "$f"
  done
  echo "DESKTOP-WORT: Rest mit Arbeitsfl in Menueeintraegen: $(grep -rl 'Arbeitsfl' /usr/share/applications 2>/dev/null | wc -l)"
) || true
# Strg + Alt wirkt wie die Alt-Gr-Taste (@, €, Klammern ...) - genau wie bei Windows
(
  set +e
  mkdir -p /etc/keyd
  cat > /etc/keyd/default.conf <<'KEYDEOF'
[ids]
*

[control+alt]
q = G-q
e = G-e
2 = G-2
3 = G-3
7 = G-7
8 = G-8
9 = G-9
0 = G-0
minus = G-minus
rightbrace = G-rightbrace
102nd = G-102nd
m = G-m
KEYDEOF
  KEYD=$(command -v keyd || ls /usr/bin/keyd /usr/bin/keyd.rvaiya /usr/sbin/keyd /usr/local/bin/keyd 2>/dev/null | head -1)
  echo "KEYD-DIENST: $(grep -h ExecStart /usr/lib/systemd/system/keyd.service 2>/dev/null)"
  if [ -n "$KEYD" ] && [ ! -e /usr/bin/keyd ]; then ln -s "$KEYD" /usr/bin/keyd; fi
  echo "KEYD-DATEIEN: $(dpkg -L keyd 2>/dev/null | grep -E 'bin/keyd|keyd.service' | tr '\n' ' ')"
  if [ -n "$KEYD" ]; then
    echo "KEYD: $KEYD $($KEYD --version 2>&1 | head -1)"
    $KEYD check /etc/keyd/default.conf 2>&1 | head -5 | sed 's/^/KEYD-PRUEFUNG: /'
    systemctl enable keyd.service 2>&1 | head -2
  else
    echo "KEYD FEHLT"
  fi
) || true
# Ordner "Netzwerk" im Dateimanager: nur noch Windows-Freigaben, kein Apple/Bluetooth/MTP
(
  set +e
  python3 - <<'NETZPATCH'
import glob, os, re
dateien = sorted(glob.glob("/usr/share/remoteview/*.desktop"))
print("REMOTEVIEW-VORHER:", [os.path.basename(f) for f in dateien])
for f in dateien:
    t = open(f, encoding="utf-8", errors="replace").read()
    namen = " ".join(re.findall(r"^Name(?:\[[^\]]*\])?=(.*)$", t, re.M)).lower()
    base = os.path.basename(f).lower()
    if re.search(r"bluetooth|mtp|apple|afp|airplay|bonjour", base + " " + namen):
        os.remove(f)
        print("REMOTEVIEW ENTFERNT:", f)
    elif re.search(r"smb|samba|windows|freigegeben", base + " " + namen):
        t = re.sub(r"^Name(\[[^\]]*\])?=.*\n", "", t, flags=re.M)
        t = t.replace("[Desktop Entry]\n", "[Desktop Entry]\nName=Windows-Freigaben\nName[de]=Windows-Freigaben\n", 1)
        open(f, "w", encoding="utf-8").write(t)
        print("REMOTEVIEW UMBENANNT:", f)
print("REMOTEVIEW-NACHHER:", [os.path.basename(f) for f in sorted(glob.glob("/usr/share/remoteview/*.desktop"))])
NETZPATCH
) || true
# Ordnerstruktur unter C: (Wurzelverzeichnis): sichtbar nur Benutzer, Programme, Laufwerke
(
  set +e
  # Nur Anzeige: die technischen Ordner werden im Dateimanager ausgeblendet (Strg+H zeigt sie wieder)
  printf '%s\n' bin boot dev etc lib lib32 lib64 libx32 lost+found media mnt opt proc root run sbin srv sys tmp usr var live > /.hidden
  mkdir -p /Programme
  chmod 755 /Programme
  ln -sfn /run/media /Laufwerke
  mkdir -p /run/media
  printf '[Desktop Entry]\nName=Benutzer\nName[de]=Benutzer\nIcon=user-home\n' > /home/.directory
  printf '[Desktop Entry]\nName=Programme\nName[de]=Programme\nIcon=applications-all\n' > /Programme/.directory
  printf 'd /run/media 0755 root root -\n' > /etc/tmpfiles.d/syz-laufwerke.conf
  # /Programme wird von einem Dienst mit den Startsymbolen aller sichtbaren Programme gefuellt
  cat > /usr/local/sbin/syz-programme <<'PROGEOF'
#!/usr/bin/env python3
"""Fuellt /Programme mit Startsymbolen aller sichtbaren Programme (wie im Startmenue)."""
import glob, os, re, shutil, sys

ZIEL = "/Programme"
QUELLEN = ["/usr/share/applications", "/var/lib/flatpak/exports/share/applications", "/usr/local/share/applications"]


def sichtbar(text):
    kopf = text.split("\n[Desktop Action", 1)[0]
    if not re.search(r"^Type=Application\s*$", kopf, re.M):
        return False
    if re.search(r"^(NoDisplay|Hidden)=true\s*$", kopf, re.M | re.I):
        return False
    m = re.search(r"^OnlyShowIn=(.*)$", kopf, re.M)
    if m and "KDE" not in m.group(1):
        return False
    return bool(re.search(r"^Exec=", kopf, re.M)) and bool(re.search(r"^Name(\[de\])?=", kopf, re.M))


def name(text):
    m = re.search(r"^Name\[de\]=(.*)$", text, re.M) or re.search(r"^Name=(.*)$", text, re.M)
    return re.sub(r"[/\0]", "-", m.group(1).strip()) if m else "Programm"


def main():
    os.makedirs(ZIEL, exist_ok=True)
    gewuenscht = {}
    for q in QUELLEN:
        for f in sorted(glob.glob(q + "/*.desktop")):
            try:
                t = open(f, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if sichtbar(t):
                n = name(t)
                if n in gewuenscht:
                    continue
                gewuenscht[n] = t
    for alt in os.listdir(ZIEL):
        if alt.endswith(".desktop") and alt[:-8] not in gewuenscht:
            os.remove(os.path.join(ZIEL, alt))
    for n, t in gewuenscht.items():
        pfad = os.path.join(ZIEL, n + ".desktop")
        if os.path.exists(pfad) and open(pfad, encoding="utf-8", errors="replace").read() == t:
            continue
        open(pfad, "w", encoding="utf-8").write(t)
        os.chmod(pfad, 0o755)
    print("PROGRAMME:", len(gewuenscht))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        assert sichtbar("[Desktop Entry]\nType=Application\nName=Test\nExec=test\n")
        assert not sichtbar("[Desktop Entry]\nType=Application\nName=Test\nExec=test\nNoDisplay=true\n")
        assert name("[Desktop Entry]\nName=A\nName[de]=B/C\n") == "B-C"
        print("PROGRAMME-OK")
    else:
        main()
PROGEOF
  chmod 755 /usr/local/sbin/syz-programme
  python3 -B /usr/local/sbin/syz-programme --selftest
  cat > /etc/systemd/system/syz-programme.service <<'PSVEOF'
[Unit]
Description=Ordner Programme aktualisieren

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-programme
PSVEOF
  cat > /etc/systemd/system/syz-programme.path <<'PPEOF'
[Unit]
Description=Beobachtet die Programmliste

[Path]
PathChanged=/usr/share/applications
PathChanged=/var/lib/flatpak/exports/share/applications
Unit=syz-programme.service

[Install]
WantedBy=multi-user.target
PPEOF
  cat > /etc/systemd/system/syz-programme-start.service <<'PSTEOF'
[Unit]
Description=Ordner Programme beim Start fuellen
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-programme

[Install]
WantedBy=multi-user.target
PSTEOF
  systemctl enable syz-programme.path syz-programme-start.service
  /usr/local/sbin/syz-programme
) || true
# Diagnose fuer spaeter: Aufbau des Bluetooth-Symbols in der Leiste (QML-Dateien)
( set +e +o pipefail
echo "BLUETOOTH-APPLET:"; find /usr/share/plasma/plasmoids/org.kde.plasma.bluetooth -type f 2>/dev/null | sort | sed 's/^/  /'
for f in $(find /usr/share/plasma/plasmoids/org.kde.plasma.bluetooth -name 'DeviceItem.qml' 2>/dev/null); do echo "BLUETOOTH-DEVICEITEM: $f"; grep -n -i "action\|remove\|forget\|unpair" "$f" | head -40 | sed 's/^/  /'; done
) || true
# Bluetooth-Liste in der Leiste: Eintrag "Gerät entfernen" (mit Sicherung; nur wenn die erwarteten Stellen gefunden werden)
(
  set +e
  python3 - <<'BTQML'
import glob, re
for f in glob.glob("/usr/share/plasma/plasmoids/org.kde.plasma.bluetooth/contents/ui/DeviceItem.qml"):
    t = open(f, encoding="utf-8").read()
    if "Gerät entfernen" in t:
        print("BLUETOOTH-ENTFERNEN SCHON DA:", f)
        continue
    m = re.search(r"contextualActions\s*:\s*\[", t)
    if not m or "Device" not in t or "QQC2.Action" not in t:
        print("BLUETOOTH-ENTFERNEN NICHT MOEGLICH (Anker fehlt):", f)
        continue
    aktion = ('QQC2.Action {\n            text: "Gerät entfernen"\n            icon.name: "edit-delete"\n'
              '            onTriggered: Qt.openUrlExternally("syz-btremove:" + String(root.model.Address).replace(/:/g, "-"))\n        }')
    t2 = t[:m.end()] + "\n        " + aktion + "," + t[m.end():]
    # (additionalActions gibt es in dieser Plasma-Version nicht: Build 38 zeigte deshalb einen Ladefehler)
    if t2.count("{") != t2.count("}") or t2.count("[") != t2.count("]"):
        print("BLUETOOTH-ENTFERNEN ABGEBROCHEN (Klammern):", f)
        continue
    open(f + ".orig", "w", encoding="utf-8").write(t)
    open(f, "w", encoding="utf-8").write(t2)
    print("BLUETOOTH-ENTFERNEN EINGEBAUT:", f)
BTQML
) || true
# Startmenue: Standard-Favoriten (Discover ...) ersetzen, damit sie schon beim ersten Start stimmen
(
  set +e
  python3 - <<'KICKFAV'
import glob, re
FAV = "syz-chrome.desktop,syz-store.desktop,org.kde.dolphin.desktop,syz-arbeitsplatz.desktop,systemsettings.desktop"
for f in glob.glob("/usr/share/plasma/plasmoids/org.kde.plasma.kickoff/contents/config/main.xml") + glob.glob("/usr/share/plasma/plasmoids/org.kde.plasma.kicker/contents/config/main.xml"):
    t = open(f, encoding="utf-8").read()
    m = re.search(r'(<entry name="favorites"[^>]*>(?:(?!</entry>).)*?<default>)(.*?)(</default>)', t, re.S)
    if not m:
        print("KICKOFF-FAVORITEN: Eintrag nicht gefunden:", f)
        for z in t.splitlines():
            if "avorit" in z or "iscover" in z:
                print("  XML:", z.strip()[:200])
        import subprocess
        print(subprocess.run("grep -rIn -i 'discover' /usr/share/plasma/plasmoids/org.kde.plasma.kickoff /usr/share/plasma/plasmoids/org.kde.plasma.kicker 2>/dev/null | cut -c1-220 | head -20; ls /usr/share/plasma/plasmoids/org.kde.plasma.kickoff/contents/config", shell=True, capture_output=True, text=True).stdout)
        continue
    print("KICKOFF-FAVORITEN ALT:", m.group(2).strip())
    open(f + ".orig", "w", encoding="utf-8").write(t)
    open(f, "w", encoding="utf-8").write(t[:m.start(2)] + FAV + t[m.end(2):])
    print("KICKOFF-FAVORITEN GESETZT:", f)
KICKFAV
) || true
# Letzte Seite der Installation: kurzer deutscher Hinweis zum Neustart und zum USB-Stick (gleich langer Austausch im Quelltext, wie oben)
(
  set +e
  python3 - <<'FERTIGPATCH'
import os, re
VARIANTEN = [
    "<h1>Fertig!</h1><h1>Starten Sie jetzt neu und entfernen Sie den USB-Stick, wenn Sie dazu aufgefordert werden.</h1>",
    "<h1>Fertig!</h1><h1>Neu starten und USB-Stick entfernen, wenn Sie dazu aufgefordert werden.</h1>",
    "<h1>Fertig!<br/>USB-Stick entfernen, wenn Sie dazu aufgefordert werden.</h1>",
    "<h1>Fertig! USB-Stick entfernen, wenn gefragt.</h1>",
]
muster = re.compile(rb"<h1>All done\.</h1>[^\0]*")
n = 0
for root in ("/usr/lib", "/usr/share/calamares", "/etc/calamares"):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) or ".so" not in f or "calamares" not in p.lower():
                continue
            try:
                b = open(p, "rb").read()
            except Exception:
                continue
            def ersetzen(m):
                global n
                alt = m.group(0)
                for v in VARIANTEN:
                    neu = v.encode("utf-8")
                    if len(neu) <= len(alt):
                        n += 1
                        print("FERTIG-HINWEIS GEPATCHT:", p, len(alt), "->", len(neu))
                        return neu + b"\0" * 0 + b" " * (len(alt) - len(neu))
                print("FERTIG-HINWEIS ZU KURZ:", p, len(alt))
                return alt
            b2 = muster.sub(ersetzen, b)
            if b2 != b:
                open(p, "wb").write(b2)
print("FERTIG-HINWEIS DATEIEN:", n)
FERTIGPATCH
  # Haken "Jetzt neu starten" gleich gesetzt
  f=/etc/calamares/modules/finished.conf
  [ -f $f ] && sed -i -E 's/^(restartNowEnabled:).*/\1 true/; s/^(restartNowChecked:).*/\1 true/' $f
  grep -n "restartNow" $f 2>/dev/null
) || true
python3 - <<'PY'
import os
import re
def edit(name, drop, add):
    path = "/etc/calamares/modules/" + name
    text = open(path).read() if os.path.exists(path) else ""
    for key in drop:
        # Schluessel samt eingerueckten Folgezeilen entfernen
        text = re.sub(r"(?m)^%s:.*\n(?:(?:[ \t]+.*|[ \t]*)\n)*" % key, "", text.rstrip("\n") + "\n")
    open(path, "w").write(text.rstrip("\n") + "\n" + add)
    print("=====", path)
    print(open(path).read())
edit("users.conf", ["passwordRequirements", "hostname", "allowWeakPasswords", "allowWeakPasswordsDefault"],
     'passwordRequirements: {}\nhostname:\n    location: EtcFile\n    writeHostsFile: true\n    template: "SyZ-PC"\n')
edit("bootloader.conf", ["efiBootloaderId"], 'efiBootloaderId: "debian"\n')
# Manuelle Partitionierung ausblenden (die Auswahl bleibt: parallel zu Windows oder Festplatte loeschen)
edit("partition.conf", ["allowManualPartitioning"], 'allowManualPartitioning: false\n')
# Ohne Internet gibt es keine Ortung: dann gilt Berlin (sonst New York und amerikanische Formate)
edit("locale.conf", ["region", "zone"], 'region: "Europe"\nzone: "Berlin"\n')
PY
sed -i 's/^\( *show[A-Za-z]*Url:\).*/\1 false/' /etc/calamares/modules/welcome.conf
for f in /usr/share/applications/*install-debian*.desktop; do
  test -f "$f"
  sed -i -E '/^(Name|GenericName|Comment|Icon|Keywords)(\[[^]]*\])?=/d' "$f"
  sed -i '/^\[Desktop Entry\]/a Name=SyZ OS installieren\nGenericName=Installationsprogramm\nComment=SyZ OS auf diesem PC installieren\nIcon=syz-logo\nKeywords=installieren;installation;syz;' "$f"
  cat "$f"
done

# Startmenue auf der Festplatte: nur der Name SyZ OS, keine Textmeldungen
dpkg-divert --local --rename --divert /usr/share/syz/10_linux.original --add /etc/grub.d/10_linux
cat > /etc/grub.d/10_linux <<'WRAP'
#!/bin/sh
tmp=$(mktemp)
sed -e 's/^quiet_boot=.*/quiet_boot="1"/' \
    -e 's|OS="${GRUB_DISTRIBUTOR} GNU/Linux"|OS="SyZ OS"|' \
    -e 's/%s, with Linux %s/%s %s/g' \
    /usr/share/syz/10_linux.original > "$tmp"
sh "$tmp"
result=$?
rm -f "$tmp"
exit $result
WRAP
chmod 755 /etc/grub.d/10_linux
grep -qF 'OS="${GRUB_DISTRIBUTOR} GNU/Linux"' /usr/share/syz/10_linux.original
grep -q '^quiet_boot=' /usr/share/syz/10_linux.original

# Deinstallieren im Startmenue: eigener Dialog statt Discover
chmod 755 /usr/local/bin/syz-uninstall /usr/local/sbin/syz-mo
test -x /usr/bin/plasma-discover
dpkg-divert --local --rename --divert /usr/bin/plasma-discover.real --add /usr/bin/plasma-discover
cat > /usr/bin/plasma-discover <<'WRAP2'
#!/bin/sh
for a in "$@"; do
  case "$a" in appstream:*) exec /usr/local/bin/syz-uninstall "$a" ;; esac
done
exec /usr/bin/plasma-discover.real "$@"
WRAP2
chmod 755 /usr/bin/plasma-discover
test -x /usr/bin/plasma-discover.real
# Installationsprogramm: der USB-Stick, von dem SyZ OS laeuft, wird nicht zur Auswahl angeboten (schreibgeschuetzte Laufwerke blendet es aus)
test -x /usr/bin/calamares
dpkg-divert --local --rename --divert /usr/bin/calamares.real --add /usr/bin/calamares
cat > /usr/bin/calamares <<'WRAP3'
#!/bin/sh
# Ganz am Anfang: Hinweis auf das Programm zum Mitnehmen der Windows-Daten (liegt auf dem Stick)
kdialog --title "SyZ OS installieren" --yes-label "Weiter zur Installation" --no-label "Abbrechen" --yesno "Dateien und Programme von Windows mitnehmen?

Das geht ganz einfach: Starten Sie Ihren PC wie gewohnt in Windows und stecken Sie diesen Stick an. Öffnen Sie dort den Stick und doppelklicken Sie auf Windows-SyZOS-Transfer. Wählen Sie aus, was Sie mitnehmen wollen. Danach starten Sie hier wieder vom Stick.

Haben Sie das schon gemacht oder brauchen Sie es nicht? Dann geht es mit „Weiter zur Installation“ los.

Achtung: Wenn Sie Windows ersetzen, sind alle Dateien auf diesem PC danach gelöscht." 2>/dev/null
[ "$?" = 1 ] && exit 0
# Windows nicht sauber heruntergefahren (Schnellstart/Ruhezustand)? Dann kann das Verkleinern spaeter scheitern: vorher verstaendlich sagen, was zu tun ist
if command -v ntfs-3g.probe >/dev/null 2>&1; then
  UNSAUBER=""
  for DEV in $(lsblk -rno PATH,FSTYPE 2>/dev/null | awk '$2=="ntfs"{print $1}'); do
    findmnt -n "$DEV" >/dev/null 2>&1 && continue
    ntfs-3g.probe --readwrite "$DEV" >/dev/null 2>&1 || UNSAUBER="$UNSAUBER $DEV"
  done
  if [ -n "$UNSAUBER" ]; then
    kdialog --title "SyZ OS installieren" --yes-label "Trotzdem fortfahren" --no-label "Abbrechen" --warningyesno "Windows wurde nicht sauber heruntergefahren.

Wenn Sie SyZ OS neben Windows installieren, kann es hier einen Fehler geben. So vermeiden Sie das:

1. Starten Sie Windows.
2. Halten Sie die Umschalttaste gedrückt und klicken Sie auf „Herunterfahren“.
3. Starten Sie danach wieder von diesem Stick.

Wenn Sie Windows ersetzen und nichts davon behalten möchten, können Sie trotzdem fortfahren." 2>/dev/null
    [ "$?" = 1 ] && exit 0
  fi
fi
STICK=""
QUELLE=$(findmnt -n -o SOURCE /run/live/medium 2>/dev/null || findmnt -n -o SOURCE /usr/lib/live/mount/medium 2>/dev/null)
if [ -n "$QUELLE" ] && [ -b "$QUELLE" ]; then
  P=$(lsblk -n -o PKNAME "$QUELLE" 2>/dev/null | head -n 1)
  [ -z "$P" ] && P=$(basename "$QUELLE")
  case "$P" in sr*|loop*|"") ;; *) [ "$(blockdev --getro /dev/$P 2>/dev/null)" = 0 ] && STICK=/dev/$P ;; esac
fi
[ -n "$STICK" ] && blockdev --setro "$STICK" 2>/dev/null
/usr/bin/calamares.real "$@"
RC=$?
[ -n "$STICK" ] && blockdev --setrw "$STICK" 2>/dev/null
exit $RC
WRAP3
chmod 755 /usr/bin/calamares
test -x /usr/bin/calamares.real
/usr/local/sbin/syz-mo
# Installationsprogramm: wo steht der Passwort-Text? (nur Diagnose)
python3 - <<'DIAG'
import os
for root in ("/usr/lib", "/usr/share/calamares", "/etc/calamares"):
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try:
                data = open(p, "rb").read()
            except OSError:
                continue
            for enc in ("utf-8", "utf-16-be", "utf-16-le"):
                if "ein Passwort".encode(enc) in data:
                    print("PASSWORT-TEXT:", p, enc)
DIAG

# Seite "Hardware" in der Systemueberwachung (Strg+Alt+Entf)
SMDIR=$(dirname "$(dpkg -L plasma-systemmonitor | grep '/overview\.page$' | head -n 1)")
test -d "$SMDIR"
cat > "$SMDIR/hardware.page" <<'HWPAGE'
[page]
actionsFace=
icon=hwinfo
loadType=
margin=2
version=1
Title=Hardware

[page][row-0]
Title=
heightMode=balanced
isTitle=false
name=row-0

[page][row-0][column-0]
name=column-0
noMargins=
showBackground=true

[page][row-0][column-0][section-0]
face=Face-7000000000001
isSeparator=false
name=section-0

[page][row-0][column-0][section-1]
face=Face-7000000000004
isSeparator=false
name=section-1

[page][row-0][column-1]
name=column-1
noMargins=
showBackground=true

[page][row-0][column-1][section-0]
face=Face-7000000000002
isSeparator=false
name=section-0

[page][row-0][column-1][section-1]
face=Face-7000000000005
isSeparator=false
name=section-1

[page][row-0][column-2]
name=column-2
noMargins=
showBackground=true

[page][row-0][column-2][section-0]
face=Face-7000000000003
isSeparator=false
name=section-0

[page][row-0][column-2][section-1]
face=Face-7000000000006
isSeparator=false
name=section-1

[Face-7000000000001][Appearance]
chartFace=org.kde.ksysguard.linechart
Title=Prozessor

[Face-7000000000001][Sensors]
highPrioritySensorIds=["cpu/all/usage"]
totalSensors=["cpu/all/usage"]

[Face-7000000000004][Appearance]
chartFace=org.kde.ksysguard.textonly
Title=

[Face-7000000000004][Sensors]
highPrioritySensorIds=["cpu/all/usage","cpu/all/averageFrequency","cpu/all/maximumFrequency","cpu/all/coreCount","cpu/all/averageTemperature"]
totalSensors=["cpu/all/usage"]

[Face-7000000000002][Appearance]
chartFace=org.kde.ksysguard.linechart
Title=Arbeitsspeicher

[Face-7000000000002][Sensors]
highPrioritySensorIds=["memory/physical/used"]
totalSensors=["memory/physical/total"]

[Face-7000000000005][Appearance]
chartFace=org.kde.ksysguard.textonly
Title=

[Face-7000000000005][Sensors]
highPrioritySensorIds=["memory/physical/used","memory/physical/total","memory/physical/free"]
totalSensors=["memory/physical/used","memory/physical/total"]

[Face-7000000000003][Appearance]
chartFace=org.kde.ksysguard.linechart
Title=Grafikkarte

[Face-7000000000003][Sensors]
highPrioritySensorIds=["gpu/(?!all).*/usage"]
totalSensors=["gpu/all/usage"]

[Face-7000000000006][Appearance]
chartFace=org.kde.ksysguard.textonly
Title=

[Face-7000000000006][Sensors]
highPrioritySensorIds=["gpu/(?!all).*/usage","gpu/(?!all).*/usedVram","gpu/(?!all).*/totalVram","gpu/(?!all).*/coreFrequency","gpu/(?!all).*/memoryFrequency","gpu/(?!all).*/temperature"]
totalSensors=["gpu/all/usage"]
HWPAGE
echo "HARDWARE-SEITE: $SMDIR/hardware.page"
# Modellnamen von Prozessor und Grafikkarte beim Start in die Ueberschriften der Hardware-Seite schreiben
echo "$SMDIR/hardware.page" > /usr/share/syz-hardware-page
cat > /usr/local/sbin/syz-hardware <<'HWSET'
#!/usr/bin/python3 -I
import re
import subprocess

try:
    page = open("/usr/share/syz-hardware-page").read().strip()
    text = open(page, encoding="utf-8").read()
except OSError:
    raise SystemExit(0)


def clean_cpu(name):
    name = re.sub(r"\(R\)|\(TM\)|\(tm\)|\bCPU\b|\bProcessor\b|\b\d+-Core\b|@.*", "", name)
    return re.sub(r"\s+", " ", name).strip()


cpu = ""
try:
    for line in open("/proc/cpuinfo"):
        if line.startswith("model name"):
            cpu = clean_cpu(line.split(":", 1)[1])
            break
except OSError:
    pass

gpu = ""
# AMD: der genaue Verkaufsname steht in der Liste des Grafiktreibers (Chip-Nummer + Revision)
try:
    import glob
    ids = {}
    for entry in open("/usr/share/libdrm/amdgpu.ids", encoding="utf-8", errors="replace"):
        parts = [x.strip() for x in entry.split(",", 2)]
        if len(parts) == 3 and not entry.startswith("#"):
            ids[(parts[0].lower(), parts[1].lower())] = parts[2]
    for card in sorted(glob.glob("/sys/class/drm/card[0-9]/device")):
        vendor = open(card + "/vendor").read().strip().lower()
        if vendor != "0x1002":
            continue
        dev = open(card + "/device").read().strip().lower()[2:]
        rev = open(card + "/revision").read().strip().lower()[2:]
        name = ids.get((dev, rev), "")
        if name:
            gpu = re.sub(r"^AMD ", "", name)
            break
except OSError:
    pass

try:
    out = "" if gpu else subprocess.run(["lspci"], capture_output=True, text=True, timeout=20).stdout
    for line in out.splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            desc = re.sub(r"\s*\(rev [^)]*\)", "", line.split(": ", 1)[-1])
            groups = re.findall(r"\[([^\]]+)\]", desc)
            name = groups[-1] if groups else desc
            if name.upper().startswith(("AMD/ATI", "NVIDIA", "INTEL")) and len(groups) > 1:
                name = groups[-2]
            gpu = re.sub(r"\s+", " ", name.split(" / ")[0].split("/")[0]).strip()
            break
except (OSError, subprocess.SubprocessError):
    pass

if cpu:
    text = re.sub(r"(?m)^Title=Prozessor.*$", "Title=Prozessor: " + cpu, text)
if gpu:
    text = re.sub(r"(?m)^Title=Grafikkarte.*$", "Title=Grafikkarte: " + gpu, text)
open(page, "w", encoding="utf-8").write(text)
print("HARDWARE-NAMEN:", cpu, "|", gpu)
HWSET
chmod 755 /usr/local/sbin/syz-hardware
cat > /etc/systemd/system/syz-hardware.service <<'HWSVC'
[Unit]
Description=Namen der Hardware in der Systemueberwachung
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-hardware

[Install]
WantedBy=multi-user.target
HWSVC
systemctl enable syz-hardware.service
# Startauswahl Windows/SyZ OS (nur wenn Windows auf dem PC ist), laeuft nach dem Start im Hintergrund
cat > /etc/systemd/system/syz-bootmenu.service <<'BMSVC'
[Unit]
Description=SyZ Startauswahl fuer Windows und SyZ OS
ConditionKernelCommandLine=!boot=live
After=multi-user.target

[Service]
Type=oneshot
ExecStartPre=/bin/sleep 60
ExecStart=/usr/local/sbin/syz-bootmenu

[Install]
WantedBy=multi-user.target
BMSVC
systemctl enable syz-bootmenu.service
# Beim Herunterfahren/Neustart vom Stick: Meldung, dass der USB-Stick entfernt werden soll (nur im Live-System)
cat > /usr/local/sbin/syz-stickhinweis <<'SHEOF'
#!/bin/bash
# Beim Herunterfahren/Neustart vom Stick: Hinweis mit sichtbarem Countdown (Logo bleibt stehen, Text darunter),
# danach wird hart neu gestartet bzw. ausgeschaltet - auch wenn der Stick schon gezogen ist.
SEK=${SYZ_SEKUNDEN:-15}
SYSRQ=${SYZ_SYSRQ:-/proc/sysrq-trigger}
SYSRQ_EIN=${SYZ_SYSRQ_EIN:-/proc/sys/kernel/sysrq}
AKTION=neu
systemctl list-jobs 2>/dev/null | grep -qE 'poweroff.target|halt.target' && AKTION=aus
sync
# Programme jetzt in den Speicher holen: nach dem Ziehen des Sticks koennen sie nicht mehr von ihm gelesen werden
cat "$(command -v plymouth)" /usr/lib/*/libplymouth.so* /usr/lib/*/libply*.so* >/dev/null 2>&1
mkfifo /run/syz-stick-warten 2>/dev/null
exec 3<>/run/syz-stick-warten 2>/dev/null
warten() { read -r -t 1 -u 3 2>/dev/null; [ $? -gt 128 ] || sleep 1; }
N=0
while [ $N -lt 20 ]; do
  plymouth --ping >/dev/null 2>&1 && break
  warten; N=$((N+1))
done
if plymouth --ping >/dev/null 2>&1; then PLY=1; else PLY=0; chvt 1 >/dev/null 2>&1; fi
if [ "$AKTION" = aus ]; then ZIEL="Ausschalten"; else ZIEL="Neustart"; fi
while [ "$SEK" -gt 0 ]; do
  TEXT="USB-Stick jetzt entfernen. $ZIEL in $SEK Sekunden"
  if [ "$PLY" = 1 ]; then
    plymouth display-message --text="$TEXT" >/dev/null 2>&1
  else
    printf '\033[2J\033[H\n\n\n   ===================================\n   USB-STICK JETZT ENTFERNEN\n   ===================================\n\n   %s\n' "$ZIEL in $SEK Sekunden" > /dev/tty1 2>/dev/null
  fi
  warten
  SEK=$((SEK-1))
done
echo 1 > "$SYSRQ_EIN" 2>/dev/null
if [ "$AKTION" = aus ]; then echo o > "$SYSRQ" 2>/dev/null; else echo b > "$SYSRQ" 2>/dev/null; fi
exit 0
SHEOF
chmod 755 /usr/local/sbin/syz-stickhinweis
cat > /etc/systemd/system/syz-stickhinweis.service <<'SHSVC'
[Unit]
Description=Hinweis: USB-Stick entfernen
ConditionKernelCommandLine=boot=live
After=local-fs.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/true
ExecStop=/usr/local/sbin/syz-stickhinweis
TimeoutStopSec=60
[Install]
WantedBy=multi-user.target
SHSVC
systemctl enable syz-stickhinweis.service
# Ganz am Ende des Herunterfahrens (nach allen Diensten, wenn der Bildschirm sonst nur das Logo zeigt): gleiche Meldung noch einmal
mkdir -p /usr/lib/systemd/system-shutdown
cat > /usr/lib/systemd/system-shutdown/syz-stick.shutdown <<'SDEOF'
#!/bin/sh
grep -q boot=live /proc/cmdline 2>/dev/null || exit 0
case "$1" in reboot|poweroff|halt|kexec) ;; *) exit 0 ;; esac
for T in /dev/tty1 /dev/console; do
  printf '\033[2J\033[H\n\n\n   ===================================\n   USB-STICK JETZT ENTFERNEN\n   ===================================\n\n   Danach startet der Rechner neu.\n   Passiert das nicht von selbst: Ein-/Aus-Taste\n   ca. 5 Sekunden halten, dann den Rechner\n   wieder einschalten.\n' > $T 2>/dev/null
done
sleep 6
# Sicherheitsnetz: bleibt der Rechner danach haengen (manche Geraete tun das mit dem Stick als Systemlaufwerk), hart neu starten bzw. ausschalten
sleep 4
sync
case "$1" in
  poweroff|halt) echo o > /proc/sysrq-trigger 2>/dev/null ;;
  *) echo b > /proc/sysrq-trigger 2>/dev/null ;;
esac
exit 0
SDEOF
chmod 755 /usr/lib/systemd/system-shutdown/syz-stick.shutdown
# Installiertes System: das Hauptlaufwerk heisst im Dateimanager "C:" statt "root" (Name des Dateisystems, wird einmal gesetzt)
cat > /usr/local/sbin/syz-laufwerksname <<'LWEOF'
#!/bin/sh
grep -qw boot=live /proc/cmdline && exit 0
[ -e /var/lib/syz-laufwerksname ] && exit 0
DEV=$(findmnt -no SOURCE / 2>/dev/null)
FS=$(findmnt -no FSTYPE / 2>/dev/null)
[ -b "$DEV" ] || exit 0
ALT=$(lsblk -no LABEL "$DEV" 2>/dev/null | head -n 1)
[ "$ALT" = "C:" ] && { mkdir -p /var/lib; : > /var/lib/syz-laufwerksname; exit 0; }
# nur umbenennen, wenn nirgends nach dem alten Namen gesucht wird
if [ -n "$ALT" ] && grep -qs "LABEL=$ALT" /etc/fstab /boot/grub/grub.cfg /proc/cmdline; then exit 0; fi
case "$FS" in
  ext4|ext3|ext2) e2label "$DEV" "C:" ;;
  btrfs) btrfs filesystem label / "C:" ;;
  xfs) xfs_admin -L "C:" "$DEV" ;;
  *) exit 0 ;;
esac
# Das System merkt sich den alten Namen (udev-Datenbank): neu einlesen lassen, sonst zeigt Dolphin bis zum naechsten Start "root"
udevadm trigger --action=change --subsystem-match=block >/dev/null 2>&1
udevadm settle --timeout=10 >/dev/null 2>&1
NEU=$(blkid -o value -s LABEL "$DEV" 2>/dev/null)
if [ "$NEU" = "C:" ]; then
  mkdir -p /var/lib
  : > /var/lib/syz-laufwerksname
fi
exit 0
LWEOF
chmod 755 /usr/local/sbin/syz-laufwerksname
cat > /etc/systemd/system/syz-laufwerksname.service <<'LWSVC'
[Unit]
Description=Hauptlaufwerk als C: benennen
ConditionKernelCommandLine=!boot=live
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-laufwerksname

[Install]
WantedBy=multi-user.target
LWSVC
systemctl enable syz-laufwerksname.service
# Sprache: Programme starten in der Sprache, in der das System installiert wurde (Systemsprache aus /etc/default/locale)
cat > /usr/local/sbin/syz-sprache <<'SPRACHE'
#!/bin/sh
# Flatpak-Programme (Store) bekommen die Systemsprache plus Englisch
L=$(sed -n 's/^LANG=\([a-z][a-z]\).*/\1/p' /etc/default/locale 2>/dev/null | head -n 1)
[ -n "$L" ] || L=de
flatpak config --system --set languages "$L;en" > /dev/null 2>&1
exit 0
SPRACHE
chmod 755 /usr/local/sbin/syz-sprache
cat > /etc/systemd/system/syz-sprache.service <<'SPRSVC'
[Unit]
Description=Systemsprache fuer Programme setzen
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/syz-sprache

[Install]
WantedBy=multi-user.target
SPRSVC
systemctl enable syz-sprache.service
# Steam fragt die Sprache nicht aus dem System ab: beim Anmelden einmal passend zur Systemsprache voreinstellen
cat > /usr/local/bin/syz-sprache-steam <<'SPRSTEAM'
#!/bin/sh
[ -e "$HOME/.steam/registry.vdf" ] && exit 0
case "$(echo "$LANG" | cut -c1-2)" in
  de) S=german ;; fr) S=french ;; es) S=spanish ;; it) S=italian ;; pt) S=brazilian ;;
  nl) S=dutch ;; pl) S=polish ;; ru) S=russian ;; tr) S=turkish ;; *) exit 0 ;;
esac
mkdir -p "$HOME/.steam"
printf '"Registry"\n{\n\t"HKCU"\n\t{\n\t\t"Software"\n\t\t{\n\t\t\t"Valve"\n\t\t\t{\n\t\t\t\t"Steam"\n\t\t\t\t{\n\t\t\t\t\t"language"\t\t"%s"\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n' "$S" > "$HOME/.steam/registry.vdf"
exit 0
SPRSTEAM
chmod 755 /usr/local/bin/syz-sprache-steam
cat > /etc/xdg/autostart/syz-sprache-steam.desktop <<'SPRD'
[Desktop Entry]
Type=Application
Name=Steam-Sprache
Exec=/usr/local/bin/syz-sprache-steam
NoDisplay=true
SPRD
# Schriften: Programme mit eigener, alter Oberflaeche (z.B. Steam-Startfenster) bekommen eine moderne Schrift statt der Standard-Serifenschrift
cat > /etc/fonts/conf.d/60-syz-schrift.conf <<'FONTCONF'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <alias binding="same"><family>Tahoma</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias binding="same"><family>Verdana</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias binding="same"><family>MS Sans Serif</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias binding="same"><family>Helvetica</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias binding="same"><family>Sans</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias binding="same"><family>Segoe UI</family><prefer><family>Noto Sans</family></prefer></alias>
</fontconfig>
FONTCONF
# Grosse Programme nach der Anmeldung im Hintergrund vorladen (erstes Oeffnen geht dann schneller)
cat > /usr/local/bin/syz-warm <<'WARM'
#!/bin/sh
sleep 2
find /opt/google/chrome /usr/local/bin/syz-store /usr/bin/systemsettings /usr/bin/dolphin /usr/bin/plasma-systemmonitor /usr/lib/x86_64-linux-gnu/qt6/qml -type f -size +0 -print0 2>/dev/null | head -z -n 6000 | ionice -c3 nice -n 19 xargs -0 -r cat > /dev/null 2>&1
# Per Store installierte Programme (Flatpak, z.B. Opera) samt Laufzeitpaketen ebenfalls vorladen, aber nur bei genug freiem Arbeitsspeicher
FREI=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
if [ -n "$FREI" ] && [ "$FREI" -gt 6000 ]; then
  find /var/lib/flatpak/app /var/lib/flatpak/runtime -type f -size +0 -print0 2>/dev/null | head -z -n 20000 | ionice -c3 nice -n 19 xargs -0 -r cat > /dev/null 2>&1
fi
exit 0
WARM
chmod 755 /usr/local/bin/syz-warm
# Schon beim Hochfahren vorladen (waehrend der Anmeldebildschirm noch da ist), nicht erst nach der Anmeldung
cat > /etc/systemd/system/syz-warm.service <<'WARMSVC'
[Unit]
Description=Grosse Programme vorladen
After=local-fs.target

[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
ExecStart=/usr/local/bin/syz-warm

[Install]
WantedBy=multi-user.target
WARMSVC
systemctl enable syz-warm.service
cat > /etc/xdg/autostart/syz-warm.desktop <<'WARMD'
[Desktop Entry]
Type=Application
Name=SyZ Vorladen
Exec=/usr/local/bin/syz-warm
NoDisplay=true
X-KDE-autostart-after=panel
WARMD
# Schneller Start: nichts mehr, was beim Einschalten nicht gebraucht wird
for unit in NetworkManager-wait-online.service e2scrub_reap.service cups-browsed.service cups.service avahi-daemon.service avahi-daemon.socket; do
  systemctl disable "$unit" 2>&1 || true
done
systemctl mask ModemManager.service 2>&1 || true
echo "== Autostart"
ls /etc/xdg/autostart
for a in print-applet org.kde.kdeconnect.daemon geoclue-demo-agent org.kde.xwaylandvideobridge pulseaudio; do
  f=/etc/xdg/autostart/$a.desktop
  [ -f "$f" ] || continue
  grep -q '^Hidden=true' "$f" || sed -i '/^\[Desktop Entry\]/a Hidden=true' "$f"
  echo "ausgeschaltet: $a"
done
/usr/local/sbin/syz-brand
grep -E 'NAME|VERSION' /usr/lib/os-release
echo "== Eintraege, die noch fremde Namen zeigen"
grep -L '^NoDisplay=true' /usr/share/applications/*.desktop | xargs grep -HE '^(Name|GenericName|Comment)(\[de\])?=.*(Debian|Linux)' || true
ls /usr/share/wallpapers
EOF
chmod +x config/hooks/normal/9100-syz-system.hook.chroot
