#!/usr/bin/env python3
"""SyZ Arbeitsplatz: zeigt alle Laufwerke wie in Windows (mit Groesse und Belegung).
Doppelklick oeffnet das Laufwerk. Mit --wache: oeffnet neu eingesteckte USB-Sticks von selbst."""
import json, re
import os
import shutil
import subprocess
import sys
import time

EFI_UND_CO = {"c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "e3c9e316-0b5c-4db8-817d-f92df00215ae",
              "de94bba4-06d1-4d40-a16a-bfd50179d6ac", "21686148-6449-6e6f-744e-656564454649"}


def groesse(b):
    for einheit, f in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if b >= f:
            return ("%.1f %s" % (b / f, einheit)).replace(".", ",")
    return "%d KB" % (b // 1000)


def lsblk():
    try:
        out = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT,RM,HOTPLUG,TRAN,PARTTYPE,MODEL,PKNAME"],
                             capture_output=True, text=True, timeout=10).stdout
        return json.loads(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"blockdevices": []}


def systemreserviert(dev):
    """Kleine Hilfspartitionen von Windows (System-reserviert, Wiederherstellung, EFI) sollen nicht erscheinen."""
    name = (dev.get("label") or "").lower()
    klein = int(dev.get("size") or 0) < 1_500_000_000
    stichworte = ("system reserved", "system-reserviert", "systemreserviert", "reserved", "recovery", "wiederherstellung", "winre", "efi", "esp")
    return klein and dev.get("mountpoint") != "/" and any(w in name for w in stichworte)


def laufwerke(daten=None):
    """Liste von Laufwerken: dict(pfad, name, groesse, mount, extern, fs)."""
    daten = daten if daten is not None else lsblk()
    ergebnis = []

    def durch(dev, eltern=None):
        typ = dev.get("type")
        fs = dev.get("fstype")
        if typ in ("part", "disk") and fs and fs not in ("swap", "LVM2_member", "crypto_LUKS", "linux_raid_member", "squashfs") \
                and (dev.get("parttype") or "").lower() not in EFI_UND_CO and not str(dev.get("name", "")).startswith(("loop", "zram", "ram")) \
                and not systemreserviert(dev):
            wurzel = eltern or dev
            # nur echte USB-/Wechsellaufwerke; "hotplug" melden auch fest eingebaute SATA-Platten
            extern = bool(int(wurzel.get("rm") or 0)) or wurzel.get("tran") == "usb"
            mount = dev.get("mountpoint")
            if mount in ("[SWAP]",):
                return
            name = dev.get("label") or ""
            if mount == "/":
                name = "C:"
            elif (mount or "").startswith("/run/live"):
                name = "SyZ OS Stick"
            elif extern:
                name = "USB-Stick: " + name if name else "USB-Stick"
            elif not name:
                name = "Festplatte"
            ergebnis.append({"platte": wurzel["path"], "pfad": dev["path"], "name": name, "groesse": int(dev.get("size") or 0), "mount": mount,
                             "extern": extern, "fs": fs})
        for kind in dev.get("children") or []:
            durch(kind, dev if typ == "disk" else eltern)

    for d in daten.get("blockdevices", []):
        durch(d)
    return ergebnis


def netzwerk_rechner():
    """Andere SyZ-OS-Rechner im Netzwerk (vom Austauschdienst gefunden)."""
    try:
        liste = json.load(open("/tmp/syz-austausch-%d-rechner.json" % os.getuid()))
    except (OSError, ValueError):
        return []
    return [r for r in liste if time.time() - r.get("zeit", 0) < 15 and r.get("ip")]


def belegung(mount):
    if not mount:
        return None
    try:
        u = shutil.disk_usage(mount)
        return u.total, u.used
    except OSError:
        return None


def einhaengen(pfad, mount=None, still=False):
    """Gibt den Einhaengeort zurueck (haengt das Laufwerk bei Bedarf ein), sonst None."""
    if mount:
        return mount
    r = subprocess.run(["udisksctl", "mount", "-b", pfad], capture_output=True, text=True, timeout=30)
    text = r.stdout + r.stderr
    treffer = re.match(r"\s*Mounted\s+\S+\s+at\s+(.+?)\.?\s*$", r.stdout)
    if r.returncode == 0 and treffer and os.path.isdir(treffer.group(1).strip("`'")):
        return treffer.group(1).strip("`'")
    if "AlreadyMounted" in text:
        for d in laufwerke():
            if d["pfad"] == pfad and d["mount"]:
                return d["mount"]
    if not still:
        subprocess.run(["kdialog", "--error", "Das Laufwerk konnte nicht geöffnet werden.\n\n" + text.strip()])
    return None


def oeffnen(pfad, mount=None):
    ort = einhaengen(pfad, mount)
    if ort:
        subprocess.Popen(["dolphin", "--new-window", ort])


def entfernen(l):
    """Sicher entfernen: erst aushaengen, dann den Stick abschalten."""
    if l["mount"]:
        r = subprocess.run(["udisksctl", "unmount", "-b", l["pfad"]], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            subprocess.run(["kdialog", "--error", "Der Stick wird noch benutzt. Schließen Sie bitte zuerst alle Fenster und Programme, die darauf zugreifen.\n\n" + r.stderr.strip()])
            return
    subprocess.run(["udisksctl", "power-off", "-b", l["platte"]], capture_output=True, text=True, timeout=30)
    subprocess.run(["kdialog", "--passivepopup", "Sie können den Stick jetzt abziehen.", "5"])


def formatieren(l):
    if subprocess.run(["kdialog", "--warningyesno", "Beim Formatieren von \"%s\" gehen ALLE Daten darauf verloren.\n\nDas Formatierungsprogramm jetzt öffnen?" % l["name"]]).returncode == 0:
        if l["mount"]:
            subprocess.run(["udisksctl", "unmount", "-b", l["pfad"]], capture_output=True, text=True, timeout=60)
        subprocess.Popen(["partitionmanager"])


def eigenschaften(l):
    b = belegung(l["mount"])
    text = "Name: %s\nGröße: %s\nDateisystem: %s" % (l["name"], groesse(l["groesse"]), l["fs"])
    if b:
        text += "\nBelegt: %s\nFrei: %s" % (groesse(b[1]), groesse(b[0] - b[1]))
    subprocess.run(["kdialog", "--title", "Eigenschaften", "--msgbox", text])


def datei_art(pfad):
    """Was passiert bei Doppelklick? windows (.exe/.msi), appimage, deb oder None (dann oeffnet KDE die Datei normal)."""
    n = os.path.basename(pfad).lower()
    if n.endswith((".exe", ".msi")):
        return "windows"
    if n.endswith(".appimage"):
        return "appimage"
    if n.endswith(".deb"):
        return "deb"
    return None


APPIMAGE_SH = ('d="$HOME/.local/share/syz-appimages"; mkdir -p "$d" && cp -f "$1" "$d/" && chmod +x "$d/$(basename "$1")" '
               '&& APPIMAGE_EXTRACT_AND_RUN=1 ELECTRON_DISABLE_SANDBOX=1 exec "$d/$(basename "$1")"')
DEB_SH = 'sudo apt install -y "$1"; echo; read -r -p "Fertig. Zum Schliessen die Eingabetaste druecken."'


def datei_starten(pfad):
    """Programme von einem Stick starten oder installieren. True, wenn behandelt (sonst soll KDE die Datei oeffnen)."""
    art = datei_art(pfad)
    if art == "windows":
        subprocess.Popen(["/usr/local/bin/syz-windows", pfad])
    elif art == "appimage":
        subprocess.Popen(["sh", "-c", APPIMAGE_SH, "sh", pfad])
    elif art == "deb":
        subprocess.Popen(["konsole", "-e", "sh", "-c", DEB_SH, "sh", pfad])
    else:
        return False
    return True


def kopier_quellen(quellen, ziel):
    """Welche der hineingezogenen Dateien wirklich kopiert werden: nicht, was schon im Zielordner liegt, und keinen Ordner in sich selbst."""
    ziel = os.path.realpath(ziel)
    ergebnis = []
    for q in quellen:
        r = os.path.realpath(q)
        if not os.path.exists(r) or os.path.dirname(r) == ziel or ziel == r or ziel.startswith(r.rstrip("/") + "/"):
            continue
        ergebnis.append(q)
    return ergebnis


KOPIER_SH = ('ziel="$1"; shift; if cp -r --backup=numbered -- "$@" "$ziel/"; then kdialog --passivepopup "Kopieren abgeschlossen." 4; '
             'else kdialog --error "Das Kopieren hat nicht geklappt.\n\nPrüfen Sie, ob auf dem Laufwerk Platz ist und es nicht schreibgeschützt ist."; fi')


def hinein_kopieren(quellen, ziel):
    """Dateien im Hintergrund in den Zielordner kopieren (vorhandene Dateien werden nie ueberschrieben, sondern nummeriert gesichert)."""
    quellen = kopier_quellen(quellen, ziel)
    if not quellen or not os.path.isdir(ziel):
        return 0
    subprocess.Popen(["sh", "-c", KOPIER_SH, "sh", ziel] + list(quellen))
    subprocess.Popen(["kdialog", "--passivepopup", "Kopieren läuft …", "3"])
    return len(quellen)


def installer_laeuft():
    """Laeuft gerade die Installation (Calamares)? Dann richtet sie Platten ein, und die Wache darf nichts oeffnen."""
    try:
        return subprocess.run(["pgrep", "-f", "calamares"], capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


def ignoriert(mount):
    """Einhaengeorte, die nie geoeffnet werden: das Live-System und das Ziel der Installation."""
    m = mount or ""
    return m.startswith("/run/live") or m.startswith("/tmp/calamares") or m.startswith("/target") or m == "/"


def wache():
    """Merkt sich die beim Start vorhandenen Laufwerke und oeffnet jedes neue externe Laufwerk."""
    time.sleep(10)  # nach dem Start erst alles erkennen lassen, damit nichts Vorhandenes als "neu" gilt
    bekannt = {l["pfad"] for l in laufwerke()}
    while True:
        time.sleep(2)
        jetzt = {l["pfad"]: l for l in laufwerke()}
        if installer_laeuft():
            bekannt |= set(jetzt)  # waehrend der Installation entstehende Platten gelten nicht als "neu"
            continue
        for pfad, l in jetzt.items():
            if pfad not in bekannt:
                bekannt.add(pfad)
                if l["extern"] and not ignoriert(l["mount"]):
                    time.sleep(1)
                    ort = einhaengen(pfad, l["mount"], still=True)
                    if ort:
                        subprocess.Popen(["/usr/local/bin/syz-arbeitsplatz", "--pfad", ort])
        bekannt &= set(jetzt)  # entfernte Laufwerke vergessen, damit ein erneutes Einstecken wieder öffnet


def versteckte_namen(ordner):
    """Namen aus der Datei .hidden in diesem Ordner (so wie der Dateimanager sie ausblendet)."""
    try:
        return {z.strip() for z in open(os.path.join(ordner, ".hidden"), encoding="utf-8", errors="replace") if z.strip()}
    except OSError:
        return set()


def ordnername(pfad):
    """Anzeigename aus der Datei .directory des Ordners (zum Beispiel Benutzer statt home)."""
    try:
        for z in open(os.path.join(pfad, ".directory"), encoding="utf-8", errors="replace"):
            if z.startswith("Name[de]=") or z.startswith("Name="):
                return z.split("=", 1)[1].strip() or None
    except OSError:
        pass
    return None


def selftest():
    beispiel = {"blockdevices": [
        {"name": "sda", "path": "/dev/sda", "type": "disk", "size": 500107862016, "hotplug": False, "rm": False, "tran": "sata", "children": [
            {"name": "sda1", "path": "/dev/sda1", "type": "part", "size": 104857600, "fstype": "vfat", "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"},
            {"name": "sda2", "path": "/dev/sda2", "type": "part", "size": 400000000000, "fstype": "ntfs", "label": "Windows", "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"},
            {"name": "sda3", "path": "/dev/sda3", "type": "part", "size": 90000000000, "fstype": "ext4", "mountpoint": "/", "parttype": "0fc63daf"},
            {"name": "sda4", "path": "/dev/sda4", "type": "part", "size": 575700000, "fstype": "ntfs", "label": "System-reserviert", "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"}]},
        {"name": "sdb", "path": "/dev/sdb", "type": "disk", "size": 16000000000, "hotplug": True, "rm": True, "tran": "usb", "children": [
            {"name": "sdb1", "path": "/dev/sdb1", "type": "part", "size": 16000000000, "fstype": "exfat", "label": "STICK"}]},
        {"name": "loop0", "path": "/dev/loop0", "type": "loop", "size": 1, "fstype": "squashfs"}]}
    l = laufwerke(beispiel)
    assert [x["name"] for x in l] == ["Windows", "C:", "USB-Stick: STICK"], l
    assert [x["extern"] for x in l] == [False, False, True]
    assert groesse(400000000000) == "400,0 GB" and groesse(16000000000) == "16,0 GB"
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, ".hidden"), "w").write("bin\netc\n")
        os.makedirs(os.path.join(d, "home"))
        open(os.path.join(d, "home", ".directory"), "w").write("[Desktop Entry]\nName=Benutzer\n")
        assert versteckte_namen(d) == {"bin", "etc"}
        assert ordnername(os.path.join(d, "home")) == "Benutzer" and ordnername(d) is None
    assert ignoriert("/run/live/medium") and ignoriert("/tmp/calamares-root-4y3bph6u") and ignoriert("/") and not ignoriert("/media/user/STICK") and not ignoriert(None)
    assert [datei_art(x) for x in ("/m/Setup.EXE", "/m/a.msi", "/m/SyzDraw-1.0-x86_64.AppImage", "/m/x.deb", "/m/foto.png")] == ["windows", "windows", "appimage", "deb", None]
    import tempfile as _t
    with _t.TemporaryDirectory() as z, _t.TemporaryDirectory() as q:
        open(os.path.join(q, "a.txt"), "w").write("x")
        os.makedirs(os.path.join(z, "sub"))
        assert kopier_quellen([os.path.join(q, "a.txt"), os.path.join(q, "gibtsnicht")], z) == [os.path.join(q, "a.txt")]
        assert kopier_quellen([os.path.join(z, "sub")], os.path.join(z, "sub")) == []
        assert kopier_quellen([z], os.path.join(z, "sub")) == []
        open(os.path.join(z, "b.txt"), "w").write("x")
        assert kopier_quellen([os.path.join(z, "b.txt")], z) == []
    print("ARBEITSPLATZ-OK")


def fenster(startpfad=None):
    from PyQt6.QtCore import QDir, QSortFilterProxyModel, Qt, QTimer, QUrl
    from PyQt6.QtGui import QDesktopServices, QFileSystemModel, QIcon
    from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QMenu, QPushButton, QStackedWidget, QTreeView, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QVBoxLayout, QWidget)

    app = QApplication(sys.argv)
    win = QWidget()
    win.setWindowTitle("Arbeitsplatz")
    win.setWindowIcon(QIcon.fromTheme("computer"))
    win.resize(760, 560)
    app.setStyleSheet("QLabel#titel{font-size:20pt;font-weight:bold} QLabel#gruppe{font-size:13pt;font-weight:bold;margin-top:12px}"
                      "QFrame#zeile{border:1px solid transparent;border-radius:6px} QFrame#zeile:hover{background:palette(midlight);border-color:palette(mid)}")
    aussen = QVBoxLayout(win)
    stapel = QStackedWidget()
    aussen.addWidget(stapel)
    seite0 = QWidget()
    v0 = QVBoxLayout(seite0)
    v0.setContentsMargins(0, 0, 0, 0)
    t = QLabel("Arbeitsplatz")
    t.setObjectName("titel")
    v0.addWidget(t)
    v0.addWidget(QLabel("Doppelklick auf ein Laufwerk, um hineinzuschauen."))
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    v0.addWidget(scroll)
    stapel.addWidget(seite0)

    # Ordneransicht (Seite 2): Zurueck fuehrt am Ende immer in den Arbeitsplatz
    seite1 = QWidget()
    v1 = QVBoxLayout(seite1)
    v1.setContentsMargins(0, 0, 0, 0)
    leiste = QHBoxLayout()
    zurueck = QPushButton("←  Zurück")
    hoch = QPushButton("↑  Nach oben")
    pfadtext = QLabel("")
    pfadtext.setStyleSheet("font-weight:bold")
    leiste.addWidget(zurueck)
    leiste.addWidget(hoch)
    leiste.addWidget(pfadtext, 1)
    v1.addLayout(leiste)
    modell = QFileSystemModel()
    modell.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot | QDir.Filter.AllDirs)

    class Ordnerfilter(QSortFilterProxyModel):
        """Blendet Eintraege aus, die in der Datei .hidden stehen, und zeigt die Namen aus .directory."""
        def __init__(self):
            super().__init__()
            self.cache = {}

        def versteckt(self, ordner):
            if ordner not in self.cache:
                self.cache[ordner] = versteckte_namen(ordner)
            return self.cache[ordner]

        def filterAcceptsRow(self, zeile, eltern):
            quelle = self.sourceModel()
            index = quelle.index(zeile, 0, eltern)
            pfad = quelle.filePath(index)
            return os.path.basename(pfad) not in self.versteckt(os.path.dirname(pfad))

        def supportedDragActions(self):
            return Qt.DropAction.CopyAction  # Herausziehen kopiert immer, nie verschieben (nichts geht vom Stick verloren)

        def supportedDropActions(self):
            return Qt.DropAction.CopyAction

        def data(self, index, rolle=Qt.ItemDataRole.DisplayRole):
            if rolle == Qt.ItemDataRole.DisplayRole and index.column() == 0:
                pfad = self.sourceModel().filePath(self.mapToSource(index))
                n = ordnername(pfad)
                if n:
                    return n
            return super().data(index, rolle)

    proxy = Ordnerfilter()
    proxy.setSourceModel(modell)
    class Baum(QTreeView):
        """Ordneransicht: Dateien lassen sich herausziehen (Kopie) und hineinziehen (auf einen Ordner oder in den freien Bereich)."""
        def dragEnterEvent(self, e):
            e.acceptProposedAction() if e.mimeData().hasUrls() else e.ignore()

        def dragMoveEvent(self, e):
            e.acceptProposedAction() if e.mimeData().hasUrls() else e.ignore()

        def dropEvent(self, e):
            if not e.mimeData().hasUrls():
                e.ignore()
                return
            quellen = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            index = self.indexAt(e.position().toPoint())
            ziel = nav["verlauf"][-1] if nav["verlauf"] else None
            if index.isValid():
                kandidat = modell.filePath(proxy.mapToSource(index))
                if os.path.isdir(kandidat):
                    ziel = kandidat
            if ziel and hinein_kopieren(quellen, ziel):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
            else:
                e.ignore()

    ansicht = Baum()
    ansicht.setModel(proxy)
    ansicht.setRootIsDecorated(False)
    ansicht.setSortingEnabled(True)
    ansicht.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    ansicht.setColumnWidth(0, 380)
    ansicht.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    ansicht.setDragEnabled(True)
    ansicht.setAcceptDrops(True)
    ansicht.setDropIndicatorShown(True)
    ansicht.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
    ansicht.setDefaultDropAction(Qt.DropAction.CopyAction)
    ansicht.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    v1.addWidget(ansicht)
    stapel.addWidget(seite1)
    nav = {"verlauf": [], "wurzel": None}

    def gehe(pfad, merken=True):
        if merken:
            nav["verlauf"].append(pfad)
        proxy.cache.clear()
        ansicht.setRootIndex(proxy.mapFromSource(modell.setRootPath(pfad)))
        pfadtext.setText(pfad)
        stapel.setCurrentIndex(1)

    def ordner_starten(pfad):
        nav["verlauf"] = []
        nav["wurzel"] = pfad
        gehe(pfad)

    def zurueck_klick():
        if len(nav["verlauf"]) > 1:
            nav["verlauf"].pop()
            gehe(nav["verlauf"][-1], merken=False)
        else:
            stand["schluessel"] = None
            neu_zeichnen()
            stapel.setCurrentIndex(0)

    def hoch_klick():
        akt = nav["verlauf"][-1] if nav["verlauf"] else None
        if not akt or os.path.normpath(akt) == os.path.normpath(nav["wurzel"] or "/"):
            zurueck_klick()
        else:
            gehe(os.path.dirname(os.path.normpath(akt)))

    def doppelklick(index):
        pfad = modell.filePath(proxy.mapToSource(index))
        if os.path.isdir(pfad):
            gehe(pfad)
        elif not datei_starten(pfad):
            QDesktopServices.openUrl(QUrl.fromLocalFile(pfad))

    def ordner_menue(punkt):
        index = ansicht.indexAt(punkt)
        akt = nav["verlauf"][-1] if nav["verlauf"] else None
        pfad = modell.filePath(proxy.mapToSource(index)) if index.isValid() else akt
        m = QMenu(win)
        art = datei_art(pfad) if index.isValid() else None
        a1 = m.addAction({"windows": "Installieren / starten", "appimage": "Starten", "deb": "Installieren"}.get(art, "Öffnen")) if index.isValid() else None
        a2 = m.addAction("Im Dateimanager öffnen (kopieren, löschen, umbenennen …)")
        wahl = m.exec(ansicht.viewport().mapToGlobal(punkt))
        if a1 is not None and wahl is a1:
            doppelklick(index)
        elif wahl is a2 and pfad:
            subprocess.Popen(["dolphin", "--new-window", pfad if os.path.isdir(pfad) else os.path.dirname(pfad)])

    zurueck.clicked.connect(zurueck_klick)
    hoch.clicked.connect(hoch_klick)
    ansicht.doubleClicked.connect(doppelklick)
    ansicht.customContextMenuRequested.connect(ordner_menue)
    stand = {"schluessel": None}

    class Zeile(QFrame):
        def __init__(self, l):
            super().__init__()
            self.l = l
            self.setObjectName("zeile")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            h = QHBoxLayout(self)
            sym = QLabel()
            sym.setPixmap(QIcon.fromTheme("drive-removable-media-usb" if l["extern"] else "drive-harddisk").pixmap(48, 48))
            h.addWidget(sym)
            v = QVBoxLayout()
            n = QLabel("%s" % l["name"])
            n.setStyleSheet("font-size:12pt;font-weight:bold")
            v.addWidget(n)
            b = belegung(l["mount"])
            if b:
                balken = QProgressBar()
                balken.setTextVisible(False)
                balken.setMaximum(1000)
                balken.setValue(int(1000 * b[1] / max(1, b[0])))
                v.addWidget(balken)
                v.addWidget(QLabel("%s frei von %s" % (groesse(b[0] - b[1]), groesse(b[0]))))
            else:
                v.addWidget(QLabel("%s (Doppelklick zum Öffnen)" % groesse(l["groesse"])))
            h.addLayout(v, 1)

        def mouseDoubleClickEvent(self, e):
            ort = einhaengen(self.l["pfad"], self.l["mount"])
            if ort:
                ordner_starten(ort)

        def contextMenuEvent(self, e):
            m = QMenu(self)
            a_oeffnen = m.addAction("Öffnen")
            a_weg = m.addAction("Sicher entfernen") if self.l["extern"] else None
            a_format = m.addAction("Formatieren …")
            a_eig = m.addAction("Eigenschaften")
            wahl = m.exec(e.globalPos())
            if wahl is a_oeffnen:
                self.mouseDoubleClickEvent(None)
            elif a_weg is not None and wahl is a_weg:
                entfernen(self.l)
            elif wahl is a_format:
                formatieren(self.l)
            elif wahl is a_eig:
                eigenschaften(self.l)

    class RechnerZeile(QFrame):
        def __init__(self, r):
            super().__init__()
            self.r = r
            self.setObjectName("zeile")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            h = QHBoxLayout(self)
            sym = QLabel()
            sym.setPixmap(QIcon.fromTheme("computer").pixmap(48, 48))
            h.addWidget(sym)
            v = QVBoxLayout()
            n = QLabel(r["name"])
            n.setStyleSheet("font-size:12pt;font-weight:bold")
            v.addWidget(n)
            v.addWidget(QLabel("%s – Doppelklick, um Dateien auszutauschen (der andere Computer muss es erlauben)" % r["ip"]))
            h.addLayout(v, 1)

        def mouseDoubleClickEvent(self, e):
            subprocess.Popen(["/usr/local/bin/syz-austausch", "--verbinden", self.r["ip"]])

    def neu_zeichnen():
        liste = laufwerke()
        rechner = netzwerk_rechner()
        schluessel = [(l["pfad"], l["mount"]) for l in liste] + [r["ip"] for r in rechner]
        if schluessel == stand["schluessel"]:
            return
        stand["schluessel"] = schluessel
        inhalt = QWidget()
        v = QVBoxLayout(inhalt)
        for titel, extern in (("Festplatten", False), ("USB-Sticks und andere Speichermedien", True)):
            gruppe = [l for l in liste if l["extern"] == extern]
            if not gruppe:
                continue
            g = QLabel(titel)
            g.setObjectName("gruppe")
            v.addWidget(g)
            for l in gruppe:
                v.addWidget(Zeile(l))
        if rechner:
            g = QLabel("Computer im Netzwerk")
            g.setObjectName("gruppe")
            v.addWidget(g)
            for r in rechner:
                v.addWidget(RechnerZeile(r))
        v.addStretch(1)
        scroll.setWidget(inhalt)

    neu_zeichnen()
    if startpfad:
        ordner_starten(startpfad)
    zeit = QTimer()
    zeit.timeout.connect(neu_zeichnen)
    zeit.start(3000)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--wache" in sys.argv:
        wache()
    elif "--pfad" in sys.argv:
        fenster(sys.argv[sys.argv.index("--pfad") + 1])
    else:
        fenster()
