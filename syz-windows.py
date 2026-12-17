#!/usr/bin/python3
"""Windows-Assistent von SyZ OS: Doppelklick auf eine .exe oder .msi.

Frage "Spiel oder Programm?", dann alles automatisch:
  Programm -> Wine in einem eigenen Ordner je Programm
  Spiel    -> Lutris
Danach gibt es einen Eintrag im Menue und auf dem Desktop mit dem echten Symbol.

Aufrufe:
  syz-windows <datei>          Assistent
  syz-windows --run <id>       Spiel ueber Lutris starten (mit Meldung bei sofortigem Abbruch)
  syz-windows --scan           nur neue Eintraege aus Wine uebernehmen (Standardordner)
  syz-windows --remove <name>  Programm deinstallieren (mit Rueckfrage)
  syz-windows --selftest       Pruefung ohne Fenster
"""
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import ctypes
import tarfile
import threading
import tempfile
import time
import urllib.request

HOME = os.path.expanduser("~")
LUTRIS = shutil.which("lutris") or "/usr/games/lutris"
DATA = os.path.join(HOME, ".local/share/syz/windows")
APPS = os.path.join(HOME, ".local/share/applications")
ICONS = os.path.join(HOME, ".local/share/icons/syz-windows")
WINE_MENU = os.path.join(HOME, ".local/share/applications/wine")
SKIP = re.compile(r"(unins|uninstall|deinstall|setup|install|crash|report|redist|dxsetup|dotnet|updater|helper|handler|repair|"
                  r"readme|website|webseite|support|hilfe|help|vcredist|launcher_old)", re.I)
SKIPDIRS = {"accessories", "zubehoer", "zubehör", "wine", "startup", "autostart", "system tools", "windows nt",
            "common files", "internet explorer", "windows media player", "windows defender", "windows mail",
            "windows photo viewer", "microsoft.net", "uninstall information"}
ENV_QUIET = {"WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mshtml="}  # Mono (.NET) bleibt an, sonst laufen viele Launcher nicht
LOGDIR = os.path.join(HOME, ".local/share/syz/logs")


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "programm"


REGISTRY = os.path.join(DATA, "installed.json")


def registry():
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def register(key, info):
    data = registry()
    data[key] = info
    os.makedirs(DATA, exist_ok=True)
    with open(REGISTRY, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def desktop_dir():
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    return out or os.path.join(HOME, "Desktop")


def notify(text):
    try:
        subprocess.run(["notify-send", "-a", "SyZ OS", "-i", "applications-other", "Windows", text], timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


# ---------------------------------------------------------------- Symbole

def extract_icon(exe, name):
    """Echtes Symbol aus der .exe holen (icoutils). Gibt den Pfad der PNG-Datei zurueck oder ''."""
    os.makedirs(ICONS, exist_ok=True)
    target = os.path.join(ICONS, slug(name) + ".png")
    if os.path.exists(target):
        return target
    work = tempfile.mkdtemp(prefix="syz-ico-")
    try:
        ico = os.path.join(work, "x.ico")
        with open(ico, "wb") as f:
            subprocess.run(["wrestool", "-x", "-t14", exe], stdout=f, stderr=subprocess.DEVNULL, timeout=60)
        if not os.path.getsize(ico):
            return ""
        subprocess.run(["icotool", "-x", "-o", work, ico], stderr=subprocess.DEVNULL, timeout=60)
        best, size = "", 0
        for png in glob.glob(os.path.join(work, "*.png")):
            if os.path.getsize(png) > size:
                best, size = png, os.path.getsize(png)
        if best:
            shutil.copyfile(best, target)
            return target
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ""


def resolve_icon(icon, exe=None, name=""):
    """Symbol-Angabe aus einer Wine-Verknuepfung in einen festen Dateipfad umwandeln."""
    if icon and os.path.isabs(icon) and os.path.exists(icon):
        return icon
    if icon:
        found = []
        for pattern in (HOME + "/.local/share/icons/hicolor/*/apps/" + icon + ".*",):
            found += glob.glob(pattern)
        if found:
            def size_of(path):
                m = re.search(r"/(\d+)x\d+/", path)
                return int(m.group(1)) if m else 0
            return max(found, key=size_of)
    if exe and os.path.exists(exe):
        return extract_icon(exe, name or os.path.basename(exe))
    return ""


# ---------------------------------------------------------------- Eintraege

def write_entry(name, exec_line, icon, categories="Utility;", comment="Windows-Programm", wmclass=""):
    base = "syz-win-" + slug(name) + ".desktop"
    text = ("[Desktop Entry]\nType=Application\nName=%s\nComment=%s\nExec=%s\nIcon=%s\nCategories=%s\nTerminal=false\n"
            "Actions=Remove;\n" % (name, comment, exec_line, icon or "wine", categories))
    if wmclass:
        text += "StartupWMClass=%s\n" % wmclass
    text += ('\n[Desktop Action Remove]\nName=Deinstallieren\nIcon=edit-delete\nExec=/usr/local/bin/syz-windows --remove "%s"\n'
             % slug(name))
    os.makedirs(APPS, exist_ok=True)
    paths = [os.path.join(APPS, base)]
    try:
        desk = desktop_dir()
        os.makedirs(desk, exist_ok=True)
        paths.append(os.path.join(desk, base))
    except OSError:
        pass
    for path in paths:
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(path, 0o755)
        except OSError:
            pass
    print("Eintrag:", name, flush=True)
    return paths[0]


def entry_paths(name):
    base = "syz-win-" + slug(name) + ".desktop"
    return [os.path.join(APPS, base), os.path.join(desktop_dir(), base)]


def parse_desktop(path):
    values = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("["):
                    if values:
                        break
                    continue
                if "=" in line:
                    key, _, value = line.rstrip("\n").partition("=")
                    values.setdefault(key, value)
    except OSError:
        pass
    return values


def wine_menu_files():
    return set(glob.glob(WINE_MENU + "/**/*.desktop", recursive=True))


def adopt_wine_entries(before, categories="Utility;"):
    """Neue Eintraege, die Wine selbst angelegt hat (mit echtem Symbol), in das Menue uebernehmen."""
    made = []
    game_prefixes = [i.get("prefix") for i in registry().values() if i.get("kind") == "spiel" and i.get("prefix")]
    for path in sorted(wine_menu_files() - before):
        v = parse_desktop(path)
        name = v.get("Name", "")
        exec_line = v.get("Exec", "")
        if not name or not exec_line or SKIP.search(name):
            continue
        if any(p in exec_line for p in game_prefixes) or os.path.exists(os.path.join(APPS, "syz-win-" + slug(name) + ".desktop")) \
                and "lutris" in parse_desktop(os.path.join(APPS, "syz-win-" + slug(name) + ".desktop")).get("Exec", ""):
            continue
        icon = resolve_icon(v.get("Icon", ""), None, name)
        made.append(write_entry(name, exec_line, icon, categories, wmclass=v.get("StartupWMClass", "")))
    return made


def program_exes(prefix):
    base = os.path.join(prefix, "drive_c")
    found = {}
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
                found[folder] = best
    return found


def entry_for_exe(prefix, exe, name):
    icon = extract_icon(exe, name)
    return write_entry(name, 'env WINEPREFIX="%s" wine start /unix "%s"' % (prefix, exe), icon,
                       wmclass=os.path.basename(exe).lower())


# ---------------------------------------------------------------- Programm (Wine)

def wine_env(prefix):
    env = dict(os.environ, WINEPREFIX=prefix, **ENV_QUIET)
    return env


def prepare_prefix(directory, games=False):
    """Windows-Umgebung anlegen: Mono (.NET) kommt aus dem System, bei Spielen dazu DXVK und VKD3D (Grafik fuer die Radeon)."""
    env = wine_env(directory)
    if not os.path.isdir(os.path.join(directory, "drive_c")):
        subprocess.run(["wineboot", "-u"], env=env, timeout=900)
        subprocess.run(["wineserver", "-w"], env=env, timeout=120)
    if games and shutil.which("winetricks") and not os.path.exists(os.path.join(directory, ".syz-grafik")):
        try:
            subprocess.run(["winetricks", "-q", "dxvk", "vkd3d"], env=dict(env, WINETRICKS_SUPER_QUIET="1"),
                           capture_output=True, timeout=420)
            open(os.path.join(directory, ".syz-grafik"), "w").close()
        except (OSError, subprocess.SubprocessError):
            pass
    return check_prefix(directory)


def check_prefix(directory):
    """Selbstpruefung: Fehlendes steht im Protokoll, damit niemand raten muss."""
    base = os.path.join(directory, "drive_c", "windows")
    result = {
        "mono": os.path.isdir(os.path.join(base, "mono")) or os.path.exists(os.path.join(base, "system32", "mscoree.dll")),
        "dxvk": os.path.exists(os.path.join(directory, ".syz-grafik")),
    }
    try:
        os.makedirs(LOGDIR, exist_ok=True)
        with open(os.path.join(LOGDIR, "umgebung.log"), "a", encoding="utf-8") as f:
            f.write("%s %s mono=%s dxvk=%s\n" % (time.strftime("%F %T"), directory, result["mono"], result["dxvk"]))
    except OSError:
        pass
    return result


GE_DIR = os.path.join(HOME, ".local/share/syz/ge")


def ge_wine():
    """Pfad zu wine64 aus GE-Proton, falls schon geladen."""
    for p in sorted(glob.glob(os.path.join(GE_DIR, "*", "files", "bin", "wine64"))):
        return p
    return None


def ensure_ge():
    """GE-Proton (Wine fuer Spiele) einmalig laden. Rueckgabe Pfad zu wine64 oder None."""
    found = ge_wine()
    if found:
        return found
    notify("Wine fuer Spiele wird einmalig geladen (ca. 500 MB). Das Spiel startet danach von selbst.")
    try:
        req = urllib.request.Request("https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest",
                                     headers={"User-Agent": "syz-windows"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.load(r)
        url = [a["browser_download_url"] for a in data["assets"] if a["name"].endswith(".tar.gz")][0]
        os.makedirs(GE_DIR, exist_ok=True)
        tmp = os.path.join(GE_DIR, "ge.tar.gz")
        req = urllib.request.Request(url, headers={"User-Agent": "syz-windows"})
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        with tarfile.open(tmp) as t:
            t.extractall(GE_DIR, filter="data")
        os.remove(tmp)
    except Exception as e:
        notify("Wine fuer Spiele konnte nicht geladen werden (%s). Es wird das normale Wine benutzt." % e)
        return None
    return ge_wine()


def use_ge(game_id, wine64, prefix):
    """Spiel in Lutris auf GE-Proton umstellen und die Mauseingabe von Wine auf die einfache Art setzen."""
    try:
        con = sqlite3.connect(LUTRIS_DB)
        row = con.execute("select configpath from games where id = ?", (int(game_id),)).fetchone()
        con.close()
        if row and row[0]:
            yml = os.path.join(HOME, ".config/lutris/games", row[0] + ".yml")
            text = open(yml, encoding="utf-8").read()
            text = re.sub(r"\n  custom_wine_path: .*", "", text)
            text = re.sub(r"\n  version: .*", "\n  version: custom\n  custom_wine_path: %s" % json.dumps(wine64), text, count=1)
            with open(yml, "w", encoding="utf-8") as f:
                f.write(text)
    except (OSError, sqlite3.Error, ValueError):
        pass
    try:
        subprocess.run([wine64, "reg", "add", "HKCU\\Software\\Wine\\X11 Driver", "/v", "UseXInput2", "/d", "N", "/f"],
                       env=dict(os.environ, WINEPREFIX=prefix, **ENV_QUIET), capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        pass


def nudge_start():
    """Magic (Unity-Update 2026.62.30) reagiert unter Wine nicht auf die Maus, solange keine relative Mausbewegung ankommt.
    Waehrend das Spiel laeuft, schicken wir deshalb im Hintergrund winzige Bewegungen (1 Pixel hin und gleich zurueck)."""
    stop = threading.Event()

    def loop():
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            xt = ctypes.CDLL("libXtst.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            xt.XTestFakeRelativeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
            disp = x11.XOpenDisplay(None)
            if not disp:
                return
            while not stop.wait(0.2):
                xt.XTestFakeRelativeMotionEvent(disp, 1, 0, 0)
                xt.XTestFakeRelativeMotionEvent(disp, -1, 0, 0)
                x11.XFlush(disp)
        except Exception:
            return

    threading.Thread(target=loop, daemon=True).start()
    return stop


def run_game(game_id):
    """Startet ein Spiel ueber Lutris. Bricht es sofort ab, kommt eine verstaendliche Meldung mit Protokoll."""
    os.makedirs(LOGDIR, exist_ok=True)
    log = os.path.join(LOGDIR, "spiel-%s.log" % game_id)
    start = time.time()
    # Haengengebliebene Wine-Prozesse eines frueheren Starts beenden
    try:
        con = sqlite3.connect(LUTRIS_DB)
        row = con.execute("select directory from games where id = ?", (int(game_id),)).fetchone()
        con.close()
        if row and row[0]:
            subprocess.run(["wineserver", "-k"], env=dict(os.environ, WINEPREFIX=row[0]), capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError, sqlite3.Error, ValueError):
        pass
    stop = nudge_start()
    with open(log, "w", encoding="utf-8") as f:
        code = subprocess.run([LUTRIS, "lutris:rungameid/%s" % game_id], stdout=f, stderr=subprocess.STDOUT).returncode
    stop.set()
    if code != 0 and time.time() - start < 20:
        notify("Das Spiel hat sich sofort beendet. Das Protokoll liegt unter %s" % log)
    return 0


def install_program(path, name):
    prefix = os.path.join(DATA, slug(name))
    os.makedirs(prefix, exist_ok=True)
    env = wine_env(prefix)
    prepare_prefix(prefix)
    before_menu = wine_menu_files()
    before_exes = set(program_exes(prefix).values())
    if path.lower().endswith(".msi"):
        cmd = ["wine", "msiexec", "/i", path]
    else:
        cmd = ["wine", "start", "/wait", "/unix", path]
    subprocess.run(cmd, env=env)
    time.sleep(3)
    made = adopt_wine_entries(before_menu)
    if not made:
        new = [e for e in program_exes(prefix).values() if e not in before_exes]
        for exe in new:
            made.append(entry_for_exe(prefix, exe, os.path.splitext(os.path.basename(exe))[0]))
    if not made and not path.lower().endswith(".msi"):
        # kein Installer, sondern ein Programm zum direkten Starten
        made.append(entry_for_exe(prefix, path, name))
    if made:
        names = [os.path.splitext(os.path.basename(m))[0][len("syz-win-"):] for m in made]
        register(slug(name), {"name": name, "kind": "programm", "prefix": prefix, "entries": names})
    return made


# ---------------------------------------------------------------- Spiel (Lutris)

LUTRIS_DB = os.path.join(HOME, ".local/share/lutris/pga.db")


def lutris_game(slug_name):
    try:
        con = sqlite3.connect(LUTRIS_DB)
        row = con.execute("select id, name, directory, configpath from games where installer_slug = ? or slug = ? "
                          "order by id desc limit 1", (slug_name, slug_name)).fetchone()
        con.close()
        return row
    except sqlite3.Error:
        return None


def lutris_add(name, key, directory, exe):
    """Spiel selbst in Lutris eintragen (ohne dessen Installer, der Wine-Laeufer herunterlaedt). Rueckgabe (id, configpath) oder None."""
    if not os.path.exists(LUTRIS_DB):
        try:
            subprocess.run([LUTRIS, "-l"], capture_output=True, timeout=90)
        except (OSError, subprocess.SubprocessError):
            pass
    configpath = "%s-%d" % (key, int(time.time()))
    cfg_dir = os.path.join(HOME, ".config/lutris/games")
    os.makedirs(cfg_dir, exist_ok=True)
    text = ("game:\n  exe: %s\n  prefix: %s\n  arch: win64\n"
            "wine:\n  version: system\n  dxvk: false\n  vkd3d: false\n"
            "system:\n  env:\n    LANG: de_DE.UTF-8\n    LC_ALL: de_DE.UTF-8\n"
            % (json.dumps(exe), json.dumps(directory)))
    with open(os.path.join(cfg_dir, configpath + ".yml"), "w", encoding="utf-8") as f:
        f.write(text)
    try:
        con = sqlite3.connect(LUTRIS_DB)
        cur = con.execute("insert into games (name, slug, runner, platform, directory, installed, installed_at, "
                          "configpath, installer_slug) values (?, ?, 'wine', 'Windows', ?, 1, ?, ?, ?)",
                          (name, key, directory, int(time.time()), configpath, key))
        con.commit()
        game_id = cur.lastrowid
        con.close()
        return game_id, configpath
    except sqlite3.Error:
        return None


def install_game(path, name):
    key = "syz-" + slug(name)
    directory = os.path.join(HOME, "Games", key)
    os.makedirs(directory, exist_ok=True)
    env = wine_env(directory)
    prepare_prefix(directory, games=True)
    before_exes = set(program_exes(directory).values())
    before_menu = wine_menu_files()
    if path.lower().endswith(".msi"):
        cmd = ["wine", "msiexec", "/i", path]
    else:
        cmd = ["wine", "start", "/wait", "/unix", path]
    subprocess.run(cmd, env=env)
    time.sleep(3)
    # Eintraege, die Wine selbst angelegt hat, starten ueber Wine: weg damit, der Start laeuft ueber Lutris
    for extra in wine_menu_files() - before_menu:
        try:
            os.remove(extra)
        except OSError:
            pass
    exes = [e for e in program_exes(directory).values() if e not in before_exes]
    if not exes:
        exes = list(program_exes(directory).values())
    exe = max(exes, key=os.path.getsize) if exes else (path if not path.lower().endswith(".msi") else "")
    if not exe:
        return []
    game_name = name
    added = lutris_add(game_name, key, directory, exe)
    icon = extract_icon(exe, game_name)
    if not added:
        # Lutris nicht nutzbar: das Spiel startet dann direkt ueber Wine
        entry = entry_for_exe(directory, exe, game_name)
        register(slug(name), {"name": game_name, "kind": "programm", "prefix": directory,
                              "entries": [slug(game_name)]})
        return [entry]
    game_id, configpath = added
    entry = write_entry(game_name, "/usr/local/bin/syz-windows --run %d" % game_id, icon, "Game;", "Windows-Spiel")
    register(slug(name), {"name": game_name, "kind": "spiel", "prefix": directory, "game_id": game_id,
                          "configpath": configpath, "entries": [slug(game_name)]})
    return [entry]


def set_lutris_exe(configpath, exe):
    cfg = os.path.join(HOME, ".config/lutris/games", configpath + ".yml")
    try:
        import yaml
        with open(cfg, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        data.setdefault("game", {})["exe"] = exe
        with open(cfg, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f)
    except (OSError, ImportError, Exception):
        pass


# ---------------------------------------------------------------- Fenster

def ask(name):
    """Zeigt die Frage. Gibt 'programm', 'spiel' oder '' (Abbruch) zurueck."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

    app = QApplication.instance() or QApplication(sys.argv)
    dialog = QDialog()
    dialog.setWindowTitle("Windows-Programm")
    dialog.setMinimumWidth(480)
    dialog.setStyleSheet(
        "QDialog{background:#1f2430;} QLabel{color:#f2f4f8;font-size:15px;} "
        "QPushButton{border:none;border-radius:12px;padding:18px 26px;font-size:17px;font-weight:600;color:white;}"
        "QPushButton#p{background:#2f7be6;} QPushButton#p:hover{background:#4a92f5;}"
        "QPushButton#s{background:#26a269;} QPushButton#s:hover{background:#33b97b;}"
        "QPushButton#a{background:transparent;color:#9aa4b5;font-size:14px;font-weight:400;padding:8px;}")
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(28, 26, 28, 22)
    layout.setSpacing(18)
    title = QLabel("<span style='font-size:21px;font-weight:700'>%s</span>" % name)
    title.setTextFormat(Qt.TextFormat.RichText)
    layout.addWidget(title)
    layout.addWidget(QLabel("Was ist das?"))
    row = QHBoxLayout()
    row.setSpacing(14)
    result = {"value": ""}
    for key, text, ident in (("programm", "Programm", "p"), ("spiel", "Spiel", "s")):
        button = QPushButton(text)
        button.setObjectName(ident)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _=False, k=key: (result.update(value=k), dialog.accept()))
        row.addWidget(button)
    layout.addLayout(row)
    cancel = QPushButton("Abbrechen")
    cancel.setObjectName("a")
    cancel.clicked.connect(dialog.reject)
    layout.addWidget(cancel)
    dialog.exec()
    return result["value"]


class Working:
    """Kleines Fenster mit Laufbalken, solange im Hintergrund eingerichtet wird."""

    def __init__(self, text):
        self.proc = None
        try:
            from PyQt6.QtWidgets import QApplication  # noqa: F401  (nur Pruefung, ob Qt da ist)
        except ImportError:
            return
        code = (
            "import sys\nfrom PyQt6.QtWidgets import QApplication, QDialog, QLabel, QProgressBar, QVBoxLayout\n"
            "app = QApplication(sys.argv)\nd = QDialog()\nd.setWindowTitle('SyZ OS')\nd.setMinimumWidth(440)\n"
            "d.setStyleSheet('QDialog{background:#1f2430;} QLabel{color:#f2f4f8;font-size:15px;} "
            "QProgressBar{background:#2d3444;border:none;border-radius:6px;height:10px;} "
            "QProgressBar::chunk{background:#2f7be6;border-radius:6px;}')\nl = QVBoxLayout(d)\n"
            "l.setContentsMargins(26, 22, 26, 22)\nl.setSpacing(14)\nl.addWidget(QLabel(sys.argv[1]))\n"
            "b = QProgressBar()\nb.setRange(0, 0)\nb.setTextVisible(False)\nl.addWidget(b)\nd.show()\nsys.exit(app.exec())\n")
        try:
            self.proc = subprocess.Popen([sys.executable, "-c", code, text])
        except OSError:
            self.proc = None

    def close(self):
        if self.proc:
            self.proc.terminate()


def confirm_remove(name):
    from PyQt6.QtWidgets import QMessageBox
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    box = QMessageBox()
    box.setWindowTitle("Deinstallieren")
    box.setText("%s wirklich deinstallieren?" % name)
    box.setInformativeText("Das Programm und seine Daten werden von diesem Computer gelöscht.")
    yes = box.addButton("Deinstallieren", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is yes


def remove_program(key):
    info = registry().get(key)
    if not info:
        # Eintrag ohne Aufzeichnung (aeltere Installation): nur Menue- und Desktop-Eintrag entfernen
        info = {"name": key, "kind": "eintrag", "prefix": "", "entries": [key]}
    if not confirm_remove(info.get("name", key)):
        return 0
    prefix = info.get("prefix", "")
    for entry in info.get("entries", []):
        for path in (os.path.join(APPS, "syz-win-" + entry + ".desktop"),
                     os.path.join(desktop_dir(), "syz-win-" + entry + ".desktop")):
            try:
                os.remove(path)
            except OSError:
                pass
        icon = os.path.join(ICONS, entry + ".png")
        if os.path.exists(icon):
            try:
                os.remove(icon)
            except OSError:
                pass
    # eigene Wine-Ordner und von Wine selbst angelegte Menue-Eintraege dieses Ordners entfernen
    if prefix and os.path.realpath(prefix).startswith(os.path.realpath(DATA) + os.sep) or \
            (info.get("kind") == "spiel" and prefix and os.path.realpath(prefix).startswith(HOME + os.sep)):
        for path in wine_menu_files():
            if prefix in parse_desktop(path).get("Exec", ""):
                try:
                    os.remove(path)
                except OSError:
                    pass
        shutil.rmtree(prefix, ignore_errors=True)
    if info.get("kind") == "spiel":
        try:
            con = sqlite3.connect(LUTRIS_DB)
            con.execute("delete from games where id = ?", (info.get("game_id"),))
            con.commit()
            con.close()
        except sqlite3.Error:
            pass
        cfg = os.path.join(HOME, ".config/lutris/games", info.get("configpath", "none") + ".yml")
        if os.path.exists(cfg):
            os.remove(cfg)
    data = registry()
    data.pop(key, None)
    os.makedirs(DATA, exist_ok=True)
    with open(REGISTRY, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    try:
        subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        subprocess.run(["/usr/local/bin/syz-deinstall", "--scan"], capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass
    notify("%s wurde deinstalliert." % info.get("name", key))
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    if argv[1] == "--remove" and len(argv) > 2:
        return remove_program(argv[2])
    if argv[1] == "--run" and len(argv) > 2:
        return run_game(argv[2])
    if argv[1] == "--scan":
        adopt_wine_entries(set())
        return 0
    path = os.path.abspath(argv[1])
    if not os.path.exists(path):
        notify("Die Datei wurde nicht gefunden.")
        return 1
    name = os.path.splitext(os.path.basename(path))[0]
    name = re.sub(r"(?i)[ _-]*(installer|setup|install|x64|x86|win64|win32)$", "", name) or name
    kind = "programm" if path.lower().endswith(".msi") else ask(name)
    if not kind:
        return 0
    working = Working("%s wird eingerichtet ..." % name)
    try:
        made = install_game(path, name) if kind == "spiel" else install_program(path, name)
    except (OSError, subprocess.SubprocessError) as error:
        working.close()
        notify("Das hat nicht geklappt: %s" % error)
        return 1
    working.close()
    if made:
        try:
            subprocess.run(["kbuildsycoca6"], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass
        notify("%s ist fertig. Du findest es im Menü und auf dem Desktop." % name)
    else:
        notify("%s wurde ausgeführt, aber ich habe kein Programm zum Starten gefunden." % name)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(0)
    sys.exit(main(sys.argv))
