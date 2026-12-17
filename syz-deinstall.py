#!/usr/bin/env python3
"""SyZ OS: Rechtsklick > Deinstallieren fuer jedes Programm.

  syz-deinstall --scan          fehlenden Menuepunkt bei allen Programmen nachtragen
  syz-deinstall --remove <id>   Programm deinstallieren (mit Rueckfrage)
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
APPS = os.path.join(HOME, ".local/share/applications")
SOURCES = ["/usr/share/applications", "/var/lib/flatpak/exports/share/applications",
           os.path.join(HOME, ".local/share/flatpak/exports/share/applications")]
# Diese Programme gehoeren zum System und werden nicht angeboten
PROTECTED = re.compile(r"^(plasma|kde|kf6|systemsettings|dolphin|konsole|kwin|sddm|syz|calamares|xdg|"
                       r"qt6|libqt|python3|bash|coreutils|debian|apt|dpkg|network|bluedevil|powerdevil|"
                       r"kscreen|ksysguard|plasma-systemmonitor|flatpak|wine|lutris|firefox|discover|"
                       r"khelpcenter|ark|kate|gwenview|okular|spectacle)")
SKIP_IDS = {"syz-store", "syz-exe", "syz-hardware", "org.kde.dolphin", "org.kde.konsole", "systemsettings"}


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def field(text, key):
    for line in text.split("\n"):
        if line.startswith("[Desktop Action"):
            break
        if line.startswith(key + "="):
            return line[len(key) + 1:].strip()
    return ""


def visible(text):
    return (text.startswith("[Desktop Entry]") and field(text, "Type") == "Application"
            and field(text, "NoDisplay").lower() != "true" and field(text, "Hidden").lower() != "true")


def with_action(text, app_id):
    if "[Desktop Action Remove]" in text:
        return text
    lines = text.rstrip("\n").split("\n")
    out, done = [], False
    for line in lines:
        if line.startswith("Actions=") and not done:
            line, done = line.rstrip(";") + ";Remove;", True
        out.append(line)
        if line.startswith("[Desktop Action") and not done:
            pass
    if not done:
        for i, line in enumerate(out):
            if line.startswith("[Desktop Entry]"):
                out.insert(i + 1, "Actions=Remove;")
                break
    out += ["", "[Desktop Action Remove]", "Name=Deinstallieren", "Icon=edit-delete",
            'Exec=/usr/local/bin/syz-deinstall --remove "%s"' % app_id]
    return "\n".join(out) + "\n"


def dead(path):
    """Eintrag zeigt auf ein Programm, das es nicht mehr gibt?"""
    exec_line = field(read(path), "Exec")
    words = exec_line.replace('"', "").split()
    if not words:
        return False
    if os.path.basename(words[0]) == "flatpak" and "run" in words:
        rest = [w for w in words[words.index("run") + 1:] if not w.startswith("-") and "." in w]
        if rest:
            ident = rest[0]
            return not (os.path.isdir("/var/lib/flatpak/app/" + ident)
                        or os.path.isdir(os.path.join(HOME, ".local/share/flatpak/app", ident)))
        return False
    if os.path.isabs(words[0]):
        return not os.path.exists(words[0])
    return False


def scan():
    os.makedirs(APPS, exist_ok=True)
    changed = False
    for path in glob.glob(os.path.join(APPS, "*.desktop")) + glob.glob(os.path.join(HOME, "Desktop", "*.desktop")) \
            + glob.glob(os.path.join(HOME, "Schreibtisch", "*.desktop")):
        if dead(path) and not os.path.basename(path).startswith("syz-win-"):
            try:
                os.remove(path)
                changed = True
            except OSError:
                pass
    for folder in SOURCES + [APPS]:
        for path in glob.glob(os.path.join(folder, "*.desktop")):
            app_id = os.path.basename(path)[:-8]
            if app_id in SKIP_IDS or app_id.startswith("syz-store"):
                continue
            text = read(path)
            if not visible(text) or "[Desktop Action Remove]" in text:
                continue
            if "syz-windows --remove" in text:
                continue
            if folder != APPS and kind(app_id, path)[0] == "geschuetzt":
                continue
            target = os.path.join(APPS, app_id + ".desktop")
            try:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(with_action(text, app_id))
                changed = True
            except OSError:
                pass
    for folder in (os.path.join(HOME, "Desktop"), os.path.join(HOME, "Schreibtisch")):
        for path in glob.glob(os.path.join(folder, "*.desktop")):
            text = read(path)
            app_id = os.path.basename(path)[:-8]
            if visible(text) and "[Desktop Action Remove]" not in text and app_id not in SKIP_IDS \
                    and not app_id.startswith("syz-store"):
                try:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(with_action(text, app_id))
                except OSError:
                    pass
    if changed and shutil.which("kbuildsycoca6"):
        subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=120)
    clean_favorites()
    return 0


RC = os.path.join(HOME, ".config/plasma-org.kde.plasma.desktop-appletsrc")


def desktop_exists(app_id):
    return any(os.path.exists(os.path.join(f, app_id + ".desktop")) for f in SOURCES + [APPS])


def clean_favorites(app_id=None):
    """Favoriten und Taskleiste: entfernte Programme austragen (nur diese Kennung oder alle fehlenden)."""
    text = read(RC)
    if not text:
        return False
    changed = False
    out = []
    for line in text.split("\n"):
        key = line.split("=", 1)[0]
        if key in ("favorites", "launchers") and "applications:" in line:
            head, value = line.split("=", 1)
            keep = []
            for item in value.split(","):
                if item.startswith("applications:"):
                    ident = item[len("applications:"):]
                    ident = ident[:-8] if ident.endswith(".desktop") else ident
                    if (app_id is not None and ident == app_id) or (app_id is None and not desktop_exists(ident)):
                        changed = True
                        continue
                keep.append(item)
            line = head + "=" + ",".join(keep)
        out.append(line)
    if changed:
        subprocess.run(["kquitapp6", "plasmashell"], capture_output=True, timeout=30)
        time.sleep(2)
        with open(RC, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
        subprocess.Popen(["kstart", "plasmashell"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return changed


def kind(app_id, path):
    """Woher kommt das Programm? Rueckgabe (Art, Paket oder Kennung)."""
    if os.path.exists("/var/lib/flatpak/exports/share/applications/%s.desktop" % app_id):
        return ("flatpak", app_id)
    system = "/usr/share/applications/%s.desktop" % app_id
    if os.path.exists(system):
        out = subprocess.run(["dpkg", "-S", system], capture_output=True, text=True).stdout
        package = out.split(":")[0].strip() if out else ""
        if not package or PROTECTED.match(package):
            return ("geschuetzt", package)
        return ("apt", package)
    return ("eintrag", app_id)


def ask(name, icon):
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from PyQt6.QtCore import Qt
    app = QApplication.instance() or QApplication(sys.argv)
    box = QMessageBox()
    box.setWindowTitle("Deinstallieren")
    box.setText(name + " wirklich deinstallieren?")
    pix = QPixmap(icon) if icon and os.path.isabs(icon) else QPixmap()
    if pix.isNull():
        from PyQt6.QtGui import QIcon
        pix = QIcon.fromTheme(icon or "application-x-executable").pixmap(64, 64)
    box.setIconPixmap(pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    yes = box.addButton("Deinstallieren", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is yes, app


def info(app, title, text):
    from PyQt6.QtWidgets import QMessageBox
    QMessageBox.information(None, title, text)


def remove(app_id):
    own = os.path.join(APPS, app_id + ".desktop")
    path = own if os.path.exists(own) else ""
    text = read(path)
    name = field(text, "Name") or app_id
    icon = field(text, "Icon")
    art, what = kind(app_id, path)
    ok, app = ask(name, icon)
    if not ok:
        return 0
    if art == "flatpak":
        code = subprocess.run(["flatpak", "uninstall", "-y", "--system", what], capture_output=True).returncode
        if code != 0:
            code = subprocess.run(["flatpak", "uninstall", "-y", "--user", what], capture_output=True).returncode
    elif art == "apt":
        try:
            free = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            free = False
        cmd = ["sudo", "-n"] if free else ["pkexec"]
        code = subprocess.run(cmd + ["apt-get", "remove", "-y", what], capture_output=True).returncode
    elif art == "geschuetzt":
        info(app, "Nicht möglich", name + " gehört zum System und kann nicht entfernt werden.")
        return 0
    else:
        code = 0
        # AppImage-Programme (vom Arbeitsplatz gestartet): die kopierte Datei gleich mit entfernen
        for wort in field(text, "Exec").replace('"', "").split():
            if os.path.isabs(wort) and os.path.dirname(wort) == os.path.join(HOME, ".local/share/syz-appimages") and os.path.isfile(wort):
                try:
                    os.remove(wort)
                except OSError:
                    pass
    if code != 0:
        info(app, "Hat nicht geklappt", name + " konnte nicht entfernt werden.")
        return 1
    for folder in (APPS, os.path.join(HOME, "Desktop"), os.path.join(HOME, "Schreibtisch")):
        for path in glob.glob(os.path.join(folder, app_id + ".desktop")):
            os.remove(path)
    if shutil.which("kbuildsycoca6"):
        subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=120)
    clean_favorites(app_id)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "SyZ OS", name + " wurde deinstalliert."])
    return 0


LOG = os.path.join(HOME, ".local/share/syz/deinstall.log")


def fehler_melden(app_id, exc):
    """Jeder Fehler kommt in eine Protokolldatei und als Meldung auf den Bildschirm (statt dass einfach nichts passiert)."""
    import traceback
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s  --remove %s\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), app_id, text))
    except OSError:
        pass
    print(text, file=sys.stderr)
    for cmd in (["kdialog", "--error", "Das Deinstallieren hat nicht geklappt.\n\n%s\n\nDetails stehen in %s" % (str(exc)[:200], LOG)],
                ["notify-send", "SyZ OS", "Das Deinstallieren hat nicht geklappt: %s" % str(exc)[:120]]):
        try:
            subprocess.run(cmd, timeout=60)
            break
        except (OSError, subprocess.SubprocessError):
            continue


def main(argv):
    if len(argv) > 1 and argv[1] == "--scan":
        return scan()
    if len(argv) > 2 and argv[1] == "--remove":
        try:
            return remove(argv[2])
        except Exception as exc:  # noqa: BLE001
            fehler_melden(argv[2], exc)
            return 1
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
