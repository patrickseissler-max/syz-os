#!/usr/bin/env python3
"""SyZ Store: ein Eintrag pro Programm, ein Knopf."""
import gzip
import os
import shutil
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET

from PyQt6.QtCore import QLibraryInfo, QProcess, Qt, QTimer, QTranslator, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QProgressBar, QSizePolicy, QPushButton, QScrollArea, QVBoxLayout, QWidget)

ICONS = os.environ.get("SYZ_ICONS", "/usr/share/syz/store-icons")
EXPORTS = "/var/lib/flatpak/exports/share/applications"
CATALOG = "/var/lib/flatpak/appstream/flathub/x86_64/active"
EPIC = "epic-games-launcher"
# Programme mit eigenem Installationshelfer: Kennung -> (Paketname, Helfer)
SPECIAL = {"epic": (EPIC, "/usr/local/sbin/syz-epic"), "claude": ("claude-desktop", "/usr/local/sbin/syz-claude"),
           "chatgpt": ("CHATGPTPAKET", "/usr/local/sbin/syz-chatgpt")}
FLATPAK_HELPER = "/usr/local/bin/syz-flatpak"
EVERY = "Alle Programme"
MINE = "Installiert"
PAGE = 60
# Startdateien der mitgelieferten Programme
LAUNCH = {
    "com.google.Chrome": "/usr/local/share/applications/google-chrome.desktop",
    "thunderbird": "/usr/share/applications/thunderbird.desktop",
    "vlc": "/usr/share/applications/vlc.desktop",
    "org.libreoffice.LibreOffice": "/usr/share/applications/libreoffice-startcenter.desktop",
    "syz-pdf": "/usr/share/applications/syz-pdf.desktop",
}

# (Kennung, Name, Kategorie, Beschreibung, Suchworte, mitgelieferter Befehl)
APPS = [
    ("com.google.Chrome", "Google Chrome", "Internet", "Der Webbrowser von Google", "browser", "syz-chrome-open"),
    ("org.mozilla.firefox", "Firefox", "Internet", "Der Webbrowser von Mozilla", "browser mozilla", ""),
    ("com.brave.Browser", "Brave", "Internet", "Browser mit Werbeblocker", "browser", ""),
    ("com.opera.Opera", "Opera", "Internet", "Webbrowser von Opera", "browser", ""),
    ("thunderbird", "Thunderbird", "Internet", "E-Mail-Programm", "mail email e-mail outlook", "thunderbird"),
    ("com.valvesoftware.Steam", "Steam", "Spiele", "Spiele kaufen und spielen", "games valve", ""),
    ("epic", "Epic Games Launcher", "Spiele", "Der offizielle Launcher von Epic", "epic fortnite", ""),
    ("claude", "Claude", "Chat", "Der KI-Assistent von Anthropic: fragen, schreiben, programmieren",
     "ki ai assistent anthropic chatbot kuenstliche intelligenz", ""),
    ("chatgpt", "ChatGPT", "Chat", "Der KI-Assistent von OpenAI: fragen, schreiben, programmieren",
     "ki ai assistent openai chatbot kuenstliche intelligenz", ""),
    ("com.discordapp.Discord", "Discord", "Chat", "Chat und Sprachanrufe", "", ""),
    ("org.telegram.desktop", "Telegram", "Chat", "Nachrichten-App", "messenger", ""),
    ("us.zoom.Zoom", "Zoom", "Chat", "Videokonferenzen", "meeting video", ""),
    ("com.spotify.Client", "Spotify", "Medien", "Musik und Podcasts", "musik", ""),
    ("vlc", "VLC", "Medien", "Spielt Videos und Musik ab", "video player", "vlc"),
    ("com.obsproject.Studio", "OBS Studio", "Medien", "Aufnehmen und live streamen", "stream aufnahme", ""),
    ("org.kde.kdenlive", "Kdenlive", "Medien", "Videos schneiden", "videoschnitt", ""),
    ("org.audacityteam.Audacity", "Audacity", "Medien", "Ton aufnehmen und schneiden", "audio", ""),
    ("org.libreoffice.LibreOffice", "LibreOffice", "Büro", "Texte, Tabellen, Präsentationen", "office word excel powerpoint", "libreoffice"),
    ("org.gimp.GIMP", "GIMP", "Kreativ", "Bilder bearbeiten", "foto photoshop", ""),
    ("org.inkscape.Inkscape", "Inkscape", "Kreativ", "Vektorgrafiken zeichnen", "zeichnen svg", ""),
    ("org.blender.Blender", "Blender", "Kreativ", "3D-Modelle und Animationen", "3d", ""),
    ("com.anydesk.Anydesk", "AnyDesk", "Werkzeuge", "Fernwartung", "remote teamviewer", ""),
    ("web:mega", "Mega", "Internet", "Cloud-Speicher mit Sync-Programm, Download beim Hersteller",
     "cloud sync megasync speicher dateien online backup", ""),
    ("com.dropbox.Client", "Dropbox", "Internet", "Cloud-Speicher: Dateien auf allen Geräten", "cloud sync speicher dateien online backup", ""),
    ("io.github.benjamimgois.goverlay", "GOverlay (FPS-Anzeige)", "Spiele",
     "FPS und Leistung im Spiel anzeigen (MangoHud)", "fps bildrate bilder pro sekunde leistung overlay mangohud hud anzeige temperatur", ""),
    ("com.bitwarden.desktop", "Bitwarden", "Werkzeuge", "Passwörter sicher speichern", "passwort passwoerter sicherheit manager tresor", ""),
    ("fr.handbrake.ghb", "HandBrake", "Medien", "Videos umwandeln und verkleinern", "video konvertieren umwandeln film", ""),
    ("syz-pdf", "PDF-Viewer", "Büro", "PDFs öffnen, beschriften, unterschreiben und drucken",
     "pdf unterschrift acrobat lesen drucken dokument", "syz-pdf"),
]
# Programme, die es nur beim Hersteller gibt: der Knopf oeffnet die offizielle Seite
WEB = {"web:mega": "https://mega.nz/desktop"}
CATEGORIES = ["Empfohlen", "Internet", "Spiele", "Chat", "Medien", "Büro", "Kreativ", "Werkzeuge"]
COLORS = ["#0d9488", "#4f46e5", "#c2410c", "#0369a1", "#7c3aed", "#15803d"]

STYLE = """
QWidget { background: #0d1220; color: #f5f7fb; font-size: 14px; }
QLabel { background: transparent; }
QLineEdit { background: #1a2236; border: 1px solid #2c3854; border-radius: 22px; padding: 11px 20px; font-size: 16px; }
QLineEdit:focus { border-color: #2dd4bf; }
QPushButton { background: #1a2236; border: 0; border-radius: 18px; padding: 9px 18px; font-weight: 600; }
QPushButton:hover { background: #263252; }
QPushButton:disabled { color: #8c96ad; }
QPushButton#primary, QPushButton:checked { background: #2dd4bf; color: #07101c; }
QPushButton#link { background: transparent; color: #8c96ad; padding: 4px; font-weight: 400; }
QFrame#card { background: #151c2e; border-radius: 16px; }
QFrame#card QWidget { background: transparent; }
QFrame#card QPushButton { background: #263252; }
QFrame#card QPushButton#primary { background: #2dd4bf; }
QFrame#card QPushButton#link { background: transparent; }
QFrame#card QProgressBar { background: #263252; }
QProgressBar { background: #263252; border: 0; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #2dd4bf; border-radius: 3px; }
QScrollArea { border: 0; }
"""


def search(query, category="Empfohlen"):
    """Namenstreffer zuerst; Suchworte nur, wenn kein Name passt."""
    q = query.strip().lower()
    if not q:
        return [a for a in APPS if category in ("Empfohlen", a[2])]
    by_name = [a for a in APPS if q in a[1].lower()]
    if by_name:
        return by_name
    starts = [a for a in APPS if any(w.startswith(q) for w in a[4].split())]
    if starts:
        return starts
    # Suche nach Zweck: jedes getippte Wort kommt in Name, Beschreibung oder Suchworten vor
    words = q.split()
    return [a for a in APPS if all(w in (a[1] + " " + a[3] + " " + a[4]).lower() for w in words)]


def installed_flatpaks():
    try:
        out = subprocess.run(["flatpak", "list", "--app", "--columns=application"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(out.split())


def in_ram():
    """Wahr, wenn das Live-System ohne persistente Partition laeuft."""
    try:
        with open("/proc/cmdline") as f:
            words = f.read().split()
    except OSError:
        return False
    return "boot=live" in words and "persistence" not in words


def package_installed(package):
    try:
        out = subprocess.run(["dpkg-query", "-W", "-f=" + chr(36) + "{Status}", package],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return out.endswith(" installed")


def installed_apps():
    found = installed_flatpaks()
    for key, (package, _) in SPECIAL.items():
        if package_installed(package):
            found.add(key)
    return found


def package_desktop(package):
    try:
        out = subprocess.run(["dpkg", "-L", package], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.split(chr(10)):
        if line.startswith("/usr/share/applications/") and line.endswith(".desktop"):
            return line
    return ""


def as_root(arguments):
    """Im Live-System geht sudo ohne Passwort, nach der Installation fragt pkexec."""
    try:
        free = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        free = False
    return ("sudo", ["-n"] + arguments) if free else ("pkexec", arguments)


def progress_line(line):
    """Liest "SYZ <Teil> <Teile> <Prozent>" aus der Ausgabe der Installationshelfer."""
    words = line.split()
    if len(words) != 4 or words[0] != "SYZ" or not all(w.isdigit() for w in words[1:]):
        return None
    part, parts, percent = (int(w) for w in words[1:])
    return part, parts, min(100, percent)


def catalog_file():
    given = os.environ.get("SYZ_CATALOG")
    if given:
        return given
    for name in ("appstream.xml.gz", "appstream.xml"):
        path = os.path.join(CATALOG, name)
        if os.path.exists(path):
            return path
    return ""


def german(node, tag):
    """Deutscher Text, falls vorhanden, sonst der allgemeine."""
    fallback = ""
    for child in node.findall(tag):
        lang = child.get("{http://www.w3.org/XML/1998/namespace}lang")
        if lang == "de":
            return (child.text or "").strip()
        if lang is None:
            fallback = (child.text or "").strip()
    return fallback


def load_catalog(path):
    """Nur richtige Programme aus dem Flathub-Katalog, keine Designs oder Zusätze."""
    apps, icons = {}, {}
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as f:
        for _, node in ET.iterparse(f):
            if node.tag != "component":
                continue
            if node.get("type") in ("desktop", "desktop-application"):
                ref = ""
                for bundle in node.findall("bundle"):
                    if bundle.get("type") == "flatpak":
                        ref = bundle.text or ""
                parts = ref.split("/")
                name = german(node, "name")
                if len(parts) > 1 and name:
                    key = parts[1]
                    words = " ".join((k.text or "") for k in node.iter("keyword"))
                    apps[key] = (key, name, EVERY, german(node, "summary"), words.lower(), "")
                    for icon in node.findall("icon"):
                        if icon.get("type") == "cached" and icon.get("width") in ("64", "128"):
                            size = icon.get("width")
                            file = os.path.join(os.path.dirname(path), "icons", size + "x" + size, icon.text or "")
                            if size == "128" or key not in icons:
                                if os.path.exists(file):
                                    icons[key] = file
            node.clear()
    return sorted(apps.values(), key=lambda a: a[1].lower()), icons


def search_catalog(catalog, query):
    """Namenstreffer zuerst, danach Treffer in Beschreibung und Suchworten."""
    q = query.strip().lower()
    curated = {a[0]: a for a in APPS}
    if not q:
        return [curated.get(a[0], a) for a in catalog]
    names = [a for a in catalog if q in a[1].lower()]
    names.sort(key=lambda a: (a[1].lower() != q, not a[1].lower().startswith(q)))
    other = [a for a in catalog if q not in a[1].lower()
             and any(w.startswith(q) for w in (a[3].lower() + " " + a[4]).split())]
    own = [a for a in APPS if q in a[1].lower()]
    keys = {a[0] for a in own}
    return own + [curated.get(a[0], a) for a in names + other if a[0] not in keys]


def desktop_dir():
    return os.path.expanduser("~/Desktop")


class Card(QFrame):
    def __init__(self, store, app, index):
        super().__init__()
        self.store, self.app = store, app
        self.setObjectName("card")
        self.setFixedHeight(190)
        # Alle Karten gleich breit, lange Namen schieben nichts aus dem Fenster
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 10)
        top = QHBoxLayout()
        icon = QLabel()
        icon.setFixedSize(56, 56)
        pix = QPixmap(os.path.join(ICONS, app[0] + ".png"))
        if pix.isNull() and app[0] in store.icons:
            pix = QPixmap(store.icons[app[0]])
        if pix.isNull() and app[5]:
            pix = QIcon.fromTheme(app[5]).pixmap(56, 56)
        if pix.isNull():
            icon.setText(app[1][0])
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon.setStyleSheet("background: %s; border-radius: 14px; font-size: 26px; font-weight: 700;" % COLORS[index % len(COLORS)])
        else:
            icon.setPixmap(pix.scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        top.addWidget(icon)
        text = QVBoxLayout()
        name = QLabel(app[1])
        name.setWordWrap(True)
        name.setMinimumWidth(1)
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setStyleSheet("font-size: 17px; font-weight: 700;")
        desc = QLabel(app[3])
        desc.setWordWrap(True)
        desc.setMinimumWidth(1)
        desc.setTextFormat(Qt.TextFormat.PlainText)
        desc.setStyleSheet("color: #aab3c8;")
        text.addWidget(name)
        text.addWidget(desc)
        top.addLayout(text, 1)
        box.addLayout(top)
        box.addStretch(1)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #8c96ad; font-size: 12px;")
        box.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        box.addWidget(self.bar)
        row = QHBoxLayout()
        self.remove = QPushButton("Entfernen")
        self.remove.setObjectName("link")
        self.remove.clicked.connect(lambda: store.uninstall(app))
        row.addWidget(self.remove)
        self.cancel = QPushButton("Abbrechen")
        self.cancel.setObjectName("link")
        self.cancel.clicked.connect(lambda: store.cancel(app))
        row.addWidget(self.cancel)
        row.addStretch(1)
        self.button = QPushButton()
        self.button.setMinimumWidth(130)
        self.button.clicked.connect(self.press)
        row.addWidget(self.button)
        box.addLayout(row)
        self.refresh()

    def refresh(self):
        key = self.app[0]
        busy = key == self.store.current
        opening = key == self.store.opening
        waiting = key in self.store.queue
        web = key in WEB
        ready = (bool(self.app[5]) or key in self.store.installed) and not web
        installing = busy and self.store.action == "install"
        self.bar.setVisible(installing)
        self.bar.setValue(self.store.percent)
        self.status.setText(self.store.message if busy else "")
        self.remove.setVisible(ready and not self.app[5] and not busy and not waiting)
        self.cancel.setVisible(waiting or (installing and self.store.cancelable and not self.store.cancelling))
        self.button.setEnabled(not busy and not waiting and not opening)
        self.button.setText("Wird geöffnet…" if opening else "Läuft…" if busy else "Wartet…" if waiting
                            else "Zur Download-Seite" if web else "Öffnen" if ready else "Installieren")
        self.button.setObjectName("" if busy or waiting or ready else "primary")
        self.button.setMinimumWidth(170 if web else 130)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)

    def press(self):
        if self.app[0] in WEB:
            self.store.open_web(WEB[self.app[0]])
        elif self.app[5] or self.app[0] in self.store.installed:
            self.store.open_app(self.app)
        else:
            self.store.install(self.app)


class Store(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SyZ Store")
        self.resize(1080, 720)
        self.installed = installed_apps()
        self.queue, self.current, self.action, self.process = [], None, "", None
        self.percent, self.message, self.log, self.rest = 0, "", "", ""
        self.cancelable, self.cancelling = False, False
        self.category, self.cards, self.columns = "Empfohlen", [], 3
        self.opening, self.shown = "", PAGE
        self.catalog, self.icons, self.loading, self.catalog_error = [], {}, False, ""
        self.known = {a[0]: a for a in APPS}
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 16)
        box.setSpacing(14)
        title = QLabel("SyZ Store")
        title.setStyleSheet("font-size: 26px; font-weight: 800;")
        box.addWidget(title)
        self.field = QLineEdit()
        self.field.setPlaceholderText("Wonach suchst du? Zum Beispiel Steam, Cloud oder FPS anzeigen")
        self.field.textChanged.connect(self.typed)
        box.addWidget(self.field)
        chips = QHBoxLayout()
        self.chips = []
        for cat in CATEGORIES:
            b = QPushButton(cat)
            b.setCheckable(True)
            b.setChecked(cat == "Empfohlen")
            b.clicked.connect(lambda _, c=cat: self.pick(c))
            chips.addWidget(b)
            self.chips.append((cat, b))
        mine = QPushButton(MINE)
        mine.setCheckable(True)
        mine.clicked.connect(lambda: self.pick(MINE))
        chips.addWidget(mine)
        self.chips.append((MINE, mine))
        chips.addStretch(1)
        every = QPushButton(EVERY)
        every.setCheckable(True)
        every.setStyleSheet("border: 2px solid #2dd4bf;")
        every.clicked.connect(lambda: self.pick(EVERY, True))
        chips.addWidget(every)
        self.chips.append((EVERY, every))
        box.addLayout(chips)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.scroll, 1)
        self.show_apps()

    def pick(self, category, keep=False):
        self.category, self.shown = category, PAGE
        for name, b in self.chips:
            b.setChecked(name == category)
        if not keep:
            self.field.blockSignals(True)
            self.field.clear()
            self.field.blockSignals(False)
        if category == EVERY and not self.catalog:
            self.fetch_catalog()
        self.show_apps()

    def typed(self):
        self.shown = PAGE
        self.show_apps()

    def fetch_catalog(self):
        if self.loading:
            return
        self.loading, self.catalog_error = True, ""
        if catalog_file():
            QTimer.singleShot(100, self.read_catalog)
            return
        self.updater = QProcess(self)
        self.updater.finished.connect(lambda *_: self.read_catalog())
        self.updater.errorOccurred.connect(
            lambda e: self.read_catalog() if e == QProcess.ProcessError.FailedToStart else None)
        self.updater.start("flatpak", ["update", "--appstream", "--system"])

    def read_catalog(self):
        try:
            self.catalog, self.icons = load_catalog(catalog_file())
        except (OSError, EOFError, ET.ParseError) as error:
            print(error, file=sys.stderr)
        self.loading = False
        if self.catalog:
            self.known.update({a[0]: a for a in self.catalog if a[0] not in self.known})
        else:
            self.catalog_error = ("Die Programmliste konnte nicht geladen werden. Prüfe das Internet "
                                  "und klicke noch einmal auf „Alle Programme“.")
        self.show_apps()

    def more(self):
        self.shown += PAGE
        position = self.scroll.verticalScrollBar().value()
        self.show_apps()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(position))

    def show_apps(self):
        query = self.field.text()
        every = self.category == EVERY
        mine = self.category == MINE
        if mine:
            found = [a for a in self.known.values() if a[0] in self.installed and a[0] not in WEB
                     and (not query.strip() or query.strip().lower() in a[1].lower())]
        else:
            found = search_catalog(self.catalog, query) if every else search(query, self.category)
        total = len(found)
        found = found[:self.shown] if every else found
        note = ""
        if every and self.loading:
            found, note = [], "Die Programmliste wird geladen. Das dauert einen Moment…"
        elif every and self.catalog_error:
            found, note = [], self.catalog_error
        elif every and not found:
            note = ("Nichts gefunden. Manche Programme gibt es nur für Windows: Lade dann die .exe-Datei "
                    "beim Hersteller herunter und öffne sie mit Doppelklick. Ob sie läuft, ist nicht sicher.")
        elif mine and not found:
            note = "Hier steht, was du über den Store installiert hast. Bisher ist das nichts."
        elif not found:
            note = "In der Auswahl ist das nicht dabei."
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setSpacing(12)
        self.cards = []
        for i, app in enumerate(found):
            card = Card(self, app, i)
            self.cards.append(card)
            grid.addWidget(card, i // self.columns, i % self.columns)
        for c in range(self.columns):
            grid.setColumnStretch(c, 1)
        row = (len(found) + self.columns - 1) // self.columns
        if note:
            label = QLabel(note)
            label.setWordWrap(True)
            grid.addWidget(label, row, 0, 1, self.columns)
            row += 1
        if query.strip() and not self.loading:
            web = QPushButton("Nicht dabei? Im Internet nach „%s“ suchen" % query.strip())
            web.setObjectName("link")
            web.clicked.connect(lambda: self.web_search(query.strip()))
            grid.addWidget(web, row, 0, 1, self.columns, Qt.AlignmentFlag.AlignLeft)
            row += 1
        button = None
        if not every and not found and not mine:
            button = QPushButton("In allen Programmen suchen")
            button.clicked.connect(lambda: self.pick(EVERY, True))
        elif every and found and total > len(found):
            button = QPushButton("Mehr anzeigen (%d weitere)" % (total - len(found)))
            button.clicked.connect(self.more)
        if button:
            button.setObjectName("primary")
            grid.addWidget(button, row, 0, Qt.AlignmentFlag.AlignLeft)
            row += 1
        grid.setRowStretch(row, 1)
        self.scroll.setWidget(page)

    def open_web(self, url):
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(self, "Hat nicht geklappt", "Die Seite konnte nicht geöffnet werden: " + url)

    def web_search(self, text):
        self.open_web("https://www.google.com/search?q=" + urllib.parse.quote(text + " herunterladen Linux"))

    def open_app(self, app):
        key = app[0]
        if key in SPECIAL:
            file = package_desktop(SPECIAL[key][0])
        else:
            file = LAUNCH.get(key) or os.path.join(EXPORTS, key + ".desktop")
        if file and os.path.exists(file):
            ok = QProcess.startDetached("kioclient", ["exec", file])[0]
        elif app[5]:
            ok = QProcess.startDetached(app[5], [])[0]
        else:
            ok = QProcess.startDetached("flatpak", ["run", key])[0]
        if not ok:
            QMessageBox.warning(self, "Hat nicht geklappt", app[1] + " konnte nicht geöffnet werden.")
            return
        self.opening = key
        self.refresh()
        # Der Store macht Platz, damit das neue Fenster vorne ist
        QTimer.singleShot(2500, self.showMinimized)
        QTimer.singleShot(8000, self.opened)

    def opened(self):
        self.opening = ""
        self.refresh()

    def resizeEvent(self, event):
        columns = max(1, min(4, self.width() // 330))
        if columns != self.columns:
            self.columns = columns
            self.show_apps()
        super().resizeEvent(event)

    def refresh(self):
        for card in self.cards:
            card.refresh()

    def install(self, app):
        free = shutil.disk_usage("/").free / 1e9
        need = 5 if app[2] == "Spiele" else 2
        if free < need:
            hint = ""
            if in_ram():
                hint = ("\n\nNeue Programme liegen gerade nur im Arbeitsspeicher. Ist er voll, "
                        "bleibt der PC hängen. Beschreibe den Stick in Rufus mit persistenter "
                        "Partition oder installiere SyZ OS fest.")
            QMessageBox.warning(
                self, "Zu wenig Speicherplatz",
                "%s braucht etwa %d GB, frei sind nur %.1f GB.%s" % (app[1], need, free, hint))
            return
        self.queue.append(app[0])
        self.next_job()
        self.refresh()

    def uninstall(self, app):
        if self.current:
            QMessageBox.information(self, "Bitte warten", "Es läuft gerade eine Installation.")
            return
        if QMessageBox.question(self, "Entfernen", app[1] + " wirklich entfernen?") != QMessageBox.StandardButton.Yes:
            return
        self.start(app[0], "remove")

    def cancel(self, app):
        key = app[0]
        if key in self.queue:
            self.queue.remove(key)
        elif key == self.current and self.action == "install" and self.cancelable and not self.cancelling:
            self.cancelling = True
            self.message = "Wird abgebrochen…"
            process = self.process
            process.write(b"cancel\n")
            if key not in SPECIAL:
                QTimer.singleShot(15000, lambda: self.force_stop(process))
        self.refresh()

    def force_stop(self, process):
        if self.current and self.cancelling and self.process is process:
            process.kill()

    def next_job(self):
        if not self.current and self.queue:
            self.start(self.queue.pop(0), "install")

    def start(self, key, action):
        self.current, self.action, self.percent, self.log, self.rest = key, action, 0, "", ""
        self.cancelable, self.cancelling = action == "install", False
        self.message = "Wird vorbereitet…" if action == "install" else "Wird entfernt…"
        if key in SPECIAL:
            program, args = as_root([SPECIAL[key][1], action])
        elif action == "install":
            program, args = FLATPAK_HELPER, [key]
        else:
            program, args = "flatpak", ["uninstall", "-y", "--system", key]
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed_to_start)
        self.process.start(program, args)
        self.refresh()

    def read(self):
        chunk = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        self.log = (self.log + chunk)[-3000:]
        lines = (self.rest + chunk).split("\n")
        self.rest = lines.pop()
        for line in lines:
            self.output(line)
        self.refresh()

    def output(self, line):
        if line.strip() == "SYZ-NOCANCEL":
            self.cancelable = False
            return
        found = progress_line(line)
        if not found or self.action != "install":
            return
        part, parts, percent = found
        # Der Balken laeuft nur vorwaerts, genau einmal von 0 bis 100
        self.percent = max(self.percent, percent)
        if not self.cancelling:
            self.message = "Wird installiert… Teil %d von %d · %d %%" % (part, parts, self.percent)

    def failed_to_start(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log = "Das Installationsprogramm wurde nicht gefunden."
            self.finished(1)

    def finished(self, code, *_):
        key, action = self.current, self.action
        name = self.known[key][1]
        cancelled, self.cancelling = self.cancelling, False
        self.current = None
        self.installed = installed_apps()
        # 3: abgebrochen, 126: Rueckfrage nach Administratorrechten abgelehnt
        if code != 0 and (cancelled or code in (3, 126)):
            pass
        elif code != 0:
            box = QMessageBox(QMessageBox.Icon.Warning, "Hat nicht geklappt",
                              name + ": Der Vorgang ist fehlgeschlagen. Prüfe Internet und freien Speicher.", parent=self)
            box.setDetailedText(self.log)
            box.open()
        else:
            self.shortcut(key, action == "install")
        self.next_job()
        self.refresh()

    def fix_icon(self, path, key):
        """Das Symbol der Desktop-Verknuepfung als feste Datei eintragen (der Desktop findet Flatpak-Symbole sonst nicht immer)."""
        icon = os.path.join(ICONS, key + ".png")
        if not os.path.exists(icon):
            return
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().split("\n")
        done, out = False, []
        for line in lines:
            if line.startswith("Icon=") and not done:
                line, done = "Icon=" + icon, True
            out.append(line)
        if done:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(out))

    def shortcut(self, key, add):
        target = os.path.join(desktop_dir(), key + ".desktop")
        menu = os.path.join(MENU_DIR, key + ".desktop")
        source = package_desktop(SPECIAL[key][0]) if key in SPECIAL and add else os.path.join(EXPORTS, key + ".desktop")
        try:
            if add and os.path.exists(source):
                os.makedirs(desktop_dir(), exist_ok=True)
                shutil.copyfile(source, target)
                self.fix_icon(target, key)
                add_remove_action(target, key, self.known[key][1])
                os.chmod(target, 0o755)
                os.makedirs(MENU_DIR, exist_ok=True)
                shutil.copyfile(target, menu)
            elif not add:
                for path in (target, menu):
                    if os.path.exists(path):
                        os.remove(path)
        except OSError as error:
            print(error, file=sys.stderr)
        if shutil.which("syz-deinstall"):
            QProcess.startDetached("syz-deinstall", ["--scan"])
        elif shutil.which("kbuildsycoca6"):
            QProcess.startDetached("kbuildsycoca6", [])

    def closeEvent(self, event):
        if self.current:
            QMessageBox.information(
                self, "Bitte warten", "Es läuft noch etwas. Du kannst das Fenster minimieren "
                "oder die Installation zuerst mit „Abbrechen“ beenden.")
            event.ignore()


MENU_DIR = os.path.expanduser("~/.local/share/applications")


def add_remove_action(path, key, name):
    """Rechtsklick-Eintrag „Deinstallieren“ in eine Desktop-Datei schreiben."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().rstrip("\n").split("\n")
    out, done = [], False
    for line in lines:
        if line.startswith("Actions=") and not done and not out[-1:] == [""] and "[Desktop Action" not in "".join(out):
            line = line.rstrip(";") + ";Remove;"
            done = True
        out.append(line)
    if not done:
        for i, line in enumerate(out):
            if line.startswith("[Desktop Entry]"):
                out.insert(i + 1, "Actions=Remove;")
                break
    out += ["", "[Desktop Action Remove]", "Name=Deinstallieren", "Icon=edit-delete",
            "Exec=syz-store --remove %s" % key]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def remove_app(key):
    """Rechtsklick > Deinstallieren: Rueckfrage mit Name und Symbol, dann entfernen."""
    app = QApplication(sys.argv)
    german_buttons(app)
    known = {a[0]: a for a in APPS}
    name = known[key][1] if key in known else key
    for folder in (MENU_DIR, EXPORTS):
        path = os.path.join(folder, key + ".desktop")
        if key not in known and os.path.exists(path):
            for line in open(path, encoding="utf-8", errors="replace"):
                if line.startswith("Name="):
                    name = line[5:].strip()
                    break
    box = QMessageBox()
    box.setWindowTitle("Deinstallieren")
    box.setText(name + " wirklich deinstallieren?")
    icon = os.path.join(ICONS, key + ".png")
    if os.path.exists(icon):
        box.setIconPixmap(QPixmap(icon).scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
    yes = box.addButton("Deinstallieren", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not yes:
        return 0
    if key in SPECIAL:
        program, args = as_root([SPECIAL[key][1], "remove"])
    else:
        program, args = "flatpak", ["uninstall", "-y", "--system", key]
    code = subprocess.run([program] + args, capture_output=True).returncode
    if code == 0:
        for path in (os.path.join(desktop_dir(), key + ".desktop"), os.path.join(MENU_DIR, key + ".desktop")):
            if os.path.exists(path):
                os.remove(path)
        if shutil.which("kbuildsycoca6"):
            subprocess.run(["kbuildsycoca6"], capture_output=True)
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "SyZ OS", name + " wurde deinstalliert."])
    else:
        QMessageBox.warning(None, "Hat nicht geklappt", name + " konnte nicht entfernt werden.")
    return 0


def selftest(folder):
    """Wird beim Bau ausgeführt: Suche prüfen und Bildschirmfotos erzeugen."""
    assert [a[1] for a in search("steam")] == ["Steam"]
    assert [a[1] for a in search("Chrome")] == ["Google Chrome"]
    assert [a[1] for a in search("epic")] == ["Epic Games Launcher"]
    assert len(search("browser")) == 4
    assert search("gibtsnicht") == []
    assert [a[1] for a in search("mega")] == ["Mega"]
    assert "GOverlay (FPS-Anzeige)" in [a[1] for a in search("fps")]
    assert "GOverlay (FPS-Anzeige)" in [a[1] for a in search("fps anzeigen")]
    assert {"Mega", "Dropbox"} <= {a[1] for a in search("cloud")}
    assert "PDF-Viewer" in [a[1] for a in search("pdf")]
    for weg in ("Edge", "Heroic", "Lutris", "Signal", "Visual Studio", "RustDesk"):
        assert not [a for a in APPS if weg in a[1]], weg
    catalog, _ = load_catalog(catalog_file())
    print("Programme im Katalog:", len(catalog))
    assert len(catalog) > 1000
    assert search_catalog(catalog, "gimp")[0][0] == "org.gimp.GIMP"
    assert search_catalog(catalog, "chrome")[0][5] == "syz-chrome-open"
    print("Treffer fuer ubisoft:", [a[1] for a in search_catalog(catalog, "ubisoft")])
    app = QApplication(sys.argv)
    assert german_buttons(app), "deutsche Knopftexte fehlen"
    assert QProcess.startDetached("true", [])[0]
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    store = Store()
    store.show()

    def shot(name):
        app.processEvents()
        assert store.grab().save(os.path.join(folder, name))

    shot("store-vorschau.png")
    store.field.setText("steam")
    shot("store-suche.png")
    store.field.setText("gibtsnicht")
    app.processEvents()
    store.pick(EVERY, True)
    store.read_catalog()
    shot("store-nichts.png")
    store.field.setText("editor")
    shot("store-alle.png")
    store.more()
    app.processEvents()
    store.pick(MINE)
    shot("store-installiert.png")
    store.pick("Empfohlen")
    store.field.setText("fps")
    app.processEvents()
    assert any(c.app[0] == "io.github.benjamimgois.goverlay" for c in store.cards)
    store.field.setText("mega")
    app.processEvents()
    assert [c.button.text() for c in store.cards] == ["Zur Download-Seite"]
    shot("store-mega.png")
    store.field.clear()
    store.pick("Spiele")
    store.queue.append("com.valvesoftware.Steam")
    store.refresh()
    store.queue.clear()
    assert [a[3] for a in APPS if a[0] == "epic"] == ["Der offizielle Launcher von Epic"]
    assert not QPixmap(os.path.join(ICONS, "epic.png")).isNull(), "Epic-Logo fehlt"
    store.installed.discard("epic")
    store.installed.discard("com.valvesoftware.Steam")
    store.current, store.action, store.cancelable = "epic", "install", True
    store.queue.append("com.valvesoftware.Steam")
    store.output("SYZ 2 4 37")
    store.output("SYZ 3 4 20")
    assert store.percent == 37 and "Teil 3 von 4" in store.message, (store.percent, store.message)
    store.refresh()
    cards = {c.app[0]: c for c in store.cards}
    assert not cards["epic"].cancel.isHidden() and not cards["com.valvesoftware.Steam"].cancel.isHidden()
    assert all(c.cancel.isHidden() for k, c in cards.items() if k not in ("epic", "com.valvesoftware.Steam"))
    shot("store-laeuft.png")
    cards["com.valvesoftware.Steam"].cancel.click()
    assert store.queue == []
    store.output("SYZ-NOCANCEL")
    store.refresh()
    assert cards["epic"].cancel.isHidden()
    # Abbrechen eines laufenden Vorgangs
    store.current, store.action, store.cancelable = "com.valvesoftware.Steam", "install", True
    store.process = QProcess(store)
    store.process.finished.connect(store.finished)
    store.process.start("sh", ["-c", "read line; test \"$line\" = cancel && exit 3; exit 1"])
    assert store.process.waitForStarted(5000)
    store.cancel(next(a for a in APPS if a[0] == "com.valvesoftware.Steam"))
    assert store.process.waitForFinished(5000) and store.process.exitCode() == 3
    app.processEvents()
    assert store.current is None
    assert not [w for w in app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    store.shortcut("com.valvesoftware.Steam", False)
    print("Selbsttest bestanden")


def german_buttons(app):
    translator = QTranslator(app)
    if not translator.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        return False
    return app.installTranslator(translator)


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        return 0
    if len(sys.argv) > 2 and sys.argv[1] == "--remove":
        return remove_app(sys.argv[2])
    app = QApplication(sys.argv)
    app.setApplicationName("syz-store")
    app.setDesktopFileName("syz-store")
    german_buttons(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    store = Store()
    if len(sys.argv) > 2 and sys.argv[1] == "--kategorie" and sys.argv[2] in CATEGORIES:
        store.pick(sys.argv[2])
    store.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
