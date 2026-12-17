#!/usr/bin/env python3
"""SyZ Austausch: Dateien zwischen zwei SyZ-OS-Rechnern im selben Netzwerk austauschen.

Ablauf: Rechner A waehlt Rechner B in der Liste. Auf B erscheint eine Anfrage. Nach "Ja" oeffnet sich auf beiden
Rechnern ein Fenster mit demselben Austauschordner. Schliesst einer das Fenster, ist alles beendet und der Ordner
wird geloescht. Nichts wird gemerkt, es gibt kein Koppeln.

Modi:
  --dienst            Hintergrunddienst (Entdeckung und Annahme von Anfragen), laeuft in der Sitzung
  --verbinden IP      Anfrage an einen Rechner senden und das Austauschfenster oeffnen
  --fenster-host ORDNER NAME   (intern) Fenster auf dem Rechner, der die Anfrage angenommen hat
  --selftest          Prueft Netzwerkteil ohne Oberflaeche
"""
import getpass
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UDP_PORT = 47474
TCP_PORT = 47475
KENNUNG = "syz-austausch-1"
EIGENE_ID = secrets.token_hex(6)
PEERS_DATEI = "/tmp/syz-austausch-%d-rechner.json" % os.getuid()


def eigener_name():
    return "%s (%s)" % (socket.gethostname().split(".")[0] or "Computer", getpass.getuser())


# ---------------------------------------------------------------- Hilfsfunktionen

def sicherer_pfad(basis, rel):
    """Gibt den absoluten Pfad innerhalb von basis zurueck oder None, wenn rel herausfuehren wuerde."""
    rel = urllib.parse.unquote(rel or "").replace("\\", "/").lstrip("/")
    if not rel:
        return None
    ziel = os.path.normpath(os.path.join(basis, rel))
    if ziel == basis or not ziel.startswith(basis + os.sep):
        return None
    return ziel


def dateiliste(basis):
    erg = []
    for wurzel, _ordner, dateien in os.walk(basis):
        for d in dateien:
            voll = os.path.join(wurzel, d)
            try:
                erg.append([os.path.relpath(voll, basis), os.path.getsize(voll)])
            except OSError:
                pass
    return sorted(erg)


def groesse(b):
    for einheit, f in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if b >= f:
            return ("%.1f %s" % (b / f, einheit)).replace(".", ",")
    return "%d Byte" % b


# ---------------------------------------------------------------- Sitzung auf dem annehmenden Rechner

SITZUNG = {"token": None, "ip": None, "ordner": None, "inhalt": None, "name": None, "proc": None}
SPERRE = threading.Lock()
ANFRAGE_SPERRE = threading.Lock()


def frage_nach(name):
    """Fragt den Nutzer, ob der Austausch zugelassen werden soll."""
    if os.environ.get("SYZ_AUSTAUSCH_AUTO") == "ja":
        return True
    if os.environ.get("SYZ_AUSTAUSCH_AUTO") == "nein":
        return False
    try:
        r = subprocess.run(["kdialog", "--title", "Dateien austauschen", "--yes-label", "Zulassen", "--no-label", "Ablehnen",
                            "--yesno", "%s möchte Dateien mit Ihnen austauschen.\n\nZulassen?" % name], timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sitzung_beenden():
    with SPERRE:
        ordner = SITZUNG["ordner"]
        proc = SITZUNG["proc"]
        SITZUNG.update({"token": None, "ip": None, "ordner": None, "inhalt": None, "name": None, "proc": None})
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
    if ordner:
        shutil.rmtree(ordner, ignore_errors=True)


def fenster_ueberwachen(proc):
    proc.wait()
    # Fenster geschlossen: Austausch beenden, sofern es noch dieselbe Sitzung ist
    with SPERRE:
        gleich = SITZUNG["proc"] is proc
    if gleich:
        sitzung_beenden()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def antwort(self, code, objekt=None):
        daten = json.dumps(objekt or {}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        self.wfile.write(daten)

    def erlaubt(self):
        with SPERRE:
            ok = SITZUNG["token"] and self.headers.get("X-Token") == SITZUNG["token"] and self.client_address[0] == SITZUNG["ip"]
        if not ok:
            self.antwort(403, {"fehler": "nicht erlaubt"})
        return bool(ok)

    def parameter(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, urllib.parse.parse_qs(u.query)

    def do_POST(self):
        pfad, _ = self.parameter()
        laenge = int(self.headers.get("Content-Length") or 0)
        koerper = self.rfile.read(laenge) if laenge else b""
        if pfad == "/anfrage":
            return self.anfrage(koerper)
        if pfad == "/ende":
            if self.erlaubt():
                self.antwort(200, {"ok": True})
                sitzung_beenden()
            return None
        return self.antwort(404)

    def anfrage(self, koerper):
        try:
            name = str(json.loads(koerper.decode("utf-8")).get("name") or "Ein Computer")[:80]
        except ValueError:
            return self.antwort(400)
        if not ANFRAGE_SPERRE.acquire(blocking=False):
            return self.antwort(409, {"ok": False, "grund": "beschaeftigt"})
        try:
            if SITZUNG["token"]:
                return self.antwort(409, {"ok": False, "grund": "beschaeftigt"})
            if not frage_nach(name):
                return self.antwort(200, {"ok": False, "grund": "abgelehnt"})
            ordner = tempfile.mkdtemp(prefix="syz-austausch-")
            inhalt = os.path.join(ordner, "Austausch")
            os.makedirs(inhalt)
            token = secrets.token_hex(16)
            with SPERRE:
                SITZUNG.update({"token": token, "ip": self.client_address[0], "ordner": ordner, "inhalt": inhalt, "name": name})
            if os.environ.get("SYZ_AUSTAUSCH_NOFENSTER") != "1":
                proc = subprocess.Popen([sys.executable, os.path.realpath(__file__), "--fenster-host", inhalt, name])
                with SPERRE:
                    SITZUNG["proc"] = proc
                threading.Thread(target=fenster_ueberwachen, args=(proc,), daemon=True).start()
            return self.antwort(200, {"ok": True, "token": token, "name": eigener_name()})
        finally:
            ANFRAGE_SPERRE.release()

    def do_GET(self):
        pfad, par = self.parameter()
        if not self.erlaubt():
            return None
        inhalt = SITZUNG["inhalt"]
        if not inhalt or not os.path.isdir(inhalt):
            return self.antwort(410, {"fehler": "beendet"})
        if pfad == "/liste":
            return self.antwort(200, {"dateien": dateiliste(inhalt)})
        if pfad == "/datei":
            ziel = sicherer_pfad(inhalt, (par.get("pfad") or [""])[0])
            if not ziel or not os.path.isfile(ziel):
                return self.antwort(404)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(os.path.getsize(ziel)))
            self.end_headers()
            with open(ziel, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 1024 * 256)
            return None
        return self.antwort(404)

    def do_PUT(self):
        pfad, par = self.parameter()
        if not self.erlaubt():
            return None
        inhalt = SITZUNG["inhalt"]
        ziel = sicherer_pfad(inhalt, (par.get("pfad") or [""])[0]) if inhalt else None
        if pfad != "/datei" or not ziel:
            return self.antwort(400, {"fehler": "ungueltiger Pfad"})
        laenge = int(self.headers.get("Content-Length") or 0)
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        tmp = ziel + ".teil"
        rest = laenge
        with open(tmp, "wb") as f:
            while rest > 0:
                block = self.rfile.read(min(rest, 1024 * 256))
                if not block:
                    break
                f.write(block)
                rest -= len(block)
        if rest != 0:
            os.remove(tmp)
            return self.antwort(400, {"fehler": "unvollstaendig"})
        os.replace(tmp, ziel)
        return self.antwort(200, {"ok": True})

    def do_DELETE(self):
        pfad, par = self.parameter()
        if not self.erlaubt():
            return None
        inhalt = SITZUNG["inhalt"]
        ziel = sicherer_pfad(inhalt, (par.get("pfad") or [""])[0]) if inhalt else None
        if pfad != "/datei" or not ziel:
            return self.antwort(400)
        if os.path.isfile(ziel):
            os.remove(ziel)
        return self.antwort(200, {"ok": True})


def server_starten(adresse="", port=TCP_PORT):
    server = ThreadingHTTPServer((adresse, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------------------------------------------------------- Entdeckung im Netzwerk

def rechner_senden():
    paket = json.dumps({"k": KENNUNG, "id": EIGENE_ID, "name": eigener_name(), "port": TCP_PORT}).encode("utf-8")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        try:
            s.sendto(paket, ("255.255.255.255", UDP_PORT))
        except OSError:
            pass
        time.sleep(4)


def rechner_empfangen(eigene_id_vorhanden=None):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("", UDP_PORT))
    s.settimeout(5)
    gesehen = {}
    while True:
        try:
            daten, adr = s.recvfrom(2048)
            p = json.loads(daten.decode("utf-8"))
            if p.get("k") != KENNUNG or p.get("id") == EIGENE_ID:
                continue
            gesehen[adr[0]] = {"name": str(p.get("name"))[:80], "ip": adr[0], "port": int(p.get("port") or TCP_PORT), "zeit": time.time()}
        except socket.timeout:
            pass
        except (OSError, ValueError):
            continue
        jetzt = time.time()
        gesehen = {k: v for k, v in gesehen.items() if jetzt - v["zeit"] < 15}
        try:
            tmp = PEERS_DATEI + ".neu"
            json.dump(list(gesehen.values()), open(tmp, "w"))
            os.replace(tmp, PEERS_DATEI)
        except OSError:
            pass
        try:
            netzwerk_eintraege(list(gesehen.values()))
        except OSError:
            pass


NETZWERK_VORSATZ = "syz-austausch-"


def netzwerk_eintraege(liste, verzeichnis=None):
    """Legt fuer jeden gefundenen Rechner einen Eintrag in "Netzwerk" (Dolphin, remote:/) an und entfernt alte.
    Doppelklick darauf startet 'syz-austausch --verbinden syz-austausch://IP:PORT/'."""
    verz = verzeichnis or os.path.expanduser("~/.local/share/remoteview")
    os.makedirs(verz, exist_ok=True)
    soll = {}
    for r in liste:
        ip = str(r["ip"])
        if not ip.replace(".", "").isdigit():
            continue
        name = "".join(c for c in str(r["name"]) if c.isprintable() and c not in "\r\n")[:80] or ip
        soll[NETZWERK_VORSATZ + ip.replace(".", "-") + ".desktop"] = (
            "[Desktop Entry]\nType=Link\nName=%s\nIcon=computer\nURL=syz-austausch://%s:%d/\n" % (name, ip, int(r["port"])))
    for datei in os.listdir(verz):
        if datei.startswith(NETZWERK_VORSATZ) and datei not in soll:
            os.remove(os.path.join(verz, datei))
    for datei, inhalt in soll.items():
        pfad = os.path.join(verz, datei)
        try:
            if open(pfad).read() == inhalt:
                continue
        except OSError:
            pass
        with open(pfad, "w") as f:
            f.write(inhalt)


def ziel_aus_adresse(text):
    """'syz-austausch://IP:PORT/' oder 'IP' -> (ip, port)"""
    t = text.strip()
    if t.startswith("syz-austausch:"):
        t = t.split(":", 1)[1].lstrip("/")
    t = t.split("/")[0]
    ip, _, port = t.partition(":")
    if not ip.replace(".", "").isdigit():
        raise ValueError("ungueltige Adresse")
    return ip, int(port) if port.isdigit() else TCP_PORT


def rechner_lesen(datei=None):
    """Liste der zuletzt gesehenen Rechner (fuer das Arbeitsplatz-Fenster)."""
    try:
        liste = json.load(open(datei or PEERS_DATEI))
    except (OSError, ValueError):
        return []
    return [r for r in liste if time.time() - r.get("zeit", 0) < 15]


def dienst():
    server_starten()
    threading.Thread(target=rechner_senden, daemon=True).start()
    rechner_empfangen()


# ---------------------------------------------------------------- Zugriff vom anfragenden Rechner

class Beendet(Exception):
    pass


class Fern:
    """Austauschordner auf dem anderen Rechner (ueber das Netzwerk)."""

    def __init__(self, ip, port, token):
        self.basis = "http://%s:%d" % (ip, port)
        self.token = token

    def _anfrage(self, methode, pfad, daten=None, laenge=None):
        req = urllib.request.Request(self.basis + pfad, data=daten, method=methode, headers={"X-Token": self.token})
        if laenge is not None:
            req.add_header("Content-Length", str(laenge))
        try:
            return urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code in (403, 410):
                raise Beendet()
            raise
        except (urllib.error.URLError, OSError):
            raise Beendet()

    def liste(self):
        with self._anfrage("GET", "/liste") as r:
            return json.loads(r.read().decode("utf-8"))["dateien"]

    def hochladen(self, quelle, rel):
        with open(quelle, "rb") as f:
            self._anfrage("PUT", "/datei?pfad=" + urllib.parse.quote(rel), daten=f, laenge=os.path.getsize(quelle)).close()

    def herunterladen(self, rel, ziel):
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        with self._anfrage("GET", "/datei?pfad=" + urllib.parse.quote(rel)) as r, open(ziel, "wb") as f:
            shutil.copyfileobj(r, f, 1024 * 256)

    def loeschen(self, rel):
        self._anfrage("DELETE", "/datei?pfad=" + urllib.parse.quote(rel)).close()

    def ende(self):
        try:
            self._anfrage("POST", "/ende", daten=b"{}", laenge=2).close()
        except Exception:
            pass


class Lokal:
    """Austauschordner auf diesem Rechner (der die Anfrage angenommen hat)."""

    def __init__(self, inhalt):
        self.inhalt = inhalt

    def liste(self):
        if not os.path.isdir(self.inhalt):
            raise Beendet()
        return dateiliste(self.inhalt)

    def hochladen(self, quelle, rel):
        ziel = sicherer_pfad(self.inhalt, rel)
        if not ziel:
            raise ValueError("ungueltiger Pfad")
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        shutil.copyfile(quelle, ziel)

    def herunterladen(self, rel, ziel):
        quelle = sicherer_pfad(self.inhalt, rel)
        if not quelle or not os.path.isfile(quelle):
            raise Beendet()
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        shutil.copyfile(quelle, ziel)

    def loeschen(self, rel):
        ziel = sicherer_pfad(self.inhalt, rel)
        if ziel and os.path.isfile(ziel):
            os.remove(ziel)

    def ende(self):
        pass


def pfade_sammeln(pfade):
    """Aus Dateien und Ordnern eine Liste (Quelle, relativer Name) machen."""
    erg = []
    for p in pfade:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            basis = os.path.dirname(p)
            for wurzel, _o, dateien in os.walk(p):
                for d in dateien:
                    voll = os.path.join(wurzel, d)
                    erg.append((voll, os.path.relpath(voll, basis)))
        elif os.path.isfile(p):
            erg.append((p, os.path.basename(p)))
    return erg


def anfragen(ip, port=TCP_PORT):
    """Anfrage senden. Ergebnis: ('ok', token, name) oder ('fehler', Text)."""
    daten = json.dumps({"name": eigener_name()}).encode("utf-8")
    req = urllib.request.Request("http://%s:%d/anfrage" % (ip, port), data=daten, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            antwort = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return ("fehler", "Der andere Computer tauscht gerade mit jemandem Dateien aus. Bitte später noch einmal versuchen.")
        return ("fehler", "Der andere Computer hat nicht geantwortet.")
    except (urllib.error.URLError, OSError, ValueError):
        return ("fehler", "Der andere Computer ist nicht erreichbar.")
    if antwort.get("ok"):
        return ("ok", antwort["token"], antwort.get("name") or ip)
    return ("fehler", "Der andere Computer hat den Austausch abgelehnt.")


# ---------------------------------------------------------------- Oberflaeche

def fenster(backend, anderer, lokal_ordner=None, fern=None):
    import atexit
    from PyQt6.QtCore import QMimeData, QTimer, Qt, QUrl
    from PyQt6.QtGui import QDrag, QIcon
    from PyQt6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout, QWidget)

    app = QApplication(sys.argv)
    stand = {"liste": None, "beendet": False, "text": "", "fertig": True}
    zwischen = tempfile.mkdtemp(prefix="syz-austausch-raus-")
    atexit.register(shutil.rmtree, zwischen, True)

    class Baum(QTreeWidget):
        """Liste der Dateien: Dateien von aussen hineinziehen und mit der Maus wieder herausziehen."""

        def __init__(self, fenster):
            super().__init__()
            self.fenster = fenster
            self.setAcceptDrops(True)
            self.viewport().setAcceptDrops(True)
            self.setDragEnabled(True)
            self.setDragDropMode(QTreeWidget.DragDropMode.DragDrop)

        def _fremd(self, e):
            return e.mimeData().hasUrls() and not any(
                u.isLocalFile() and u.toLocalFile().startswith(zwischen) for u in e.mimeData().urls())

        def dragEnterEvent(self, e):
            if self._fremd(e):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
            else:
                e.ignore()

        def dragMoveEvent(self, e):
            if self._fremd(e):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
            else:
                e.ignore()

        def dropEvent(self, e):
            if self._fremd(e):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
                self.fenster.hochladen([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            else:
                e.ignore()

        def startDrag(self, actions):
            wahl = self.fenster.ausgewaehlt()
            if not wahl:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                oben = []
                for rel in wahl:
                    backend.herunterladen(rel, os.path.join(zwischen, rel))
                    erste = rel.split("/")[0]
                    if erste not in oben:
                        oben.append(erste)
            except Exception as ex:
                stand["text"] = "Fehler beim Herausziehen: %s" % ex
                return
            finally:
                QApplication.restoreOverrideCursor()
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(os.path.join(zwischen, o)) for o in oben])
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)

    class Fenster(QWidget):
        def __init__(self):
            super().__init__()
            self.setAcceptDrops(True)
            self.setWindowTitle("Austausch mit %s" % anderer)
            self.setWindowIcon(QIcon.fromTheme("folder-remote"))
            self.resize(720, 560)
            v = QVBoxLayout(self)
            t = QLabel("Austausch mit %s" % anderer)
            t.setStyleSheet("font-size:18pt;font-weight:bold")
            v.addWidget(t)
            v.addWidget(QLabel("Ziehen Sie Dateien oder Ordner in dieses Fenster. Zum Herausnehmen ziehen Sie sie mit der Maus "
                               "aus der Liste auf den Desktop oder in einen Ordner. Beide Computer sehen dieselben Dateien. "
                               "Wenn einer das Fenster schließt, ist der Austausch beendet."))
            self.baum = Baum(self)
            self.baum.setHeaderLabels(["Name", "Größe"])
            self.baum.setColumnWidth(0, 440)
            self.baum.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
            self.baum.itemDoubleClicked.connect(lambda *_: self.herausnehmen())
            v.addWidget(self.baum)
            self.status = QLabel("")
            v.addWidget(self.status)
            h = QHBoxLayout()
            for text, funktion in (("Dateien hinzufügen …", self.hinzufuegen), ("Herausnehmen …", self.herausnehmen),
                                   ("Aus dem Austausch löschen", self.loeschen)):
                b = QPushButton(text)
                b.clicked.connect(funktion)
                h.addWidget(b)
            v.addLayout(h)
            self.zeit = QTimer()
            self.zeit.timeout.connect(self.aktualisieren)
            self.zeit.start(2000)
            self.aktualisieren()

        # -- Anzeige
        def aktualisieren(self):
            if stand["beendet"]:
                return
            self.status.setText(stand["text"])
            try:
                liste = backend.liste()
            except Beendet:
                stand["beendet"] = True
                QMessageBox.information(self, "Austausch beendet", "Der Austausch wurde beendet.")
                app.quit()
                return
            except Exception:
                return
            if liste != stand["liste"]:
                stand["liste"] = liste
                self.baum.clear()
                for rel, groe in liste:
                    QTreeWidgetItem(self.baum, [rel, groesse(groe)]).setData(0, Qt.ItemDataRole.UserRole, rel)

        # -- Hinein
        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()

        def dropEvent(self, e):
            self.hochladen([u.toLocalFile() for u in e.mimeData().urls()
                            if u.isLocalFile() and not u.toLocalFile().startswith(zwischen)])

        def hinzufuegen(self):
            dateien, _ = QFileDialog.getOpenFileNames(self, "Dateien hinzufügen")
            if dateien:
                self.hochladen(dateien)

        def hochladen(self, pfade):
            eintraege = pfade_sammeln(pfade)
            if not eintraege or not stand["fertig"]:
                return
            stand["fertig"] = False

            def arbeit():
                try:
                    for i, (quelle, rel) in enumerate(eintraege, 1):
                        stand["text"] = "Wird hinzugefügt (%d von %d): %s" % (i, len(eintraege), os.path.basename(quelle))
                        backend.hochladen(quelle, rel)
                    stand["text"] = "%d Datei(en) hinzugefügt." % len(eintraege)
                except Beendet:
                    stand["text"] = "Der Austausch wurde beendet."
                except Exception as ex:
                    stand["text"] = "Fehler: %s" % ex
                stand["fertig"] = True
            threading.Thread(target=arbeit, daemon=True).start()

        # -- Heraus
        def ausgewaehlt(self):
            return [i.data(0, Qt.ItemDataRole.UserRole) for i in self.baum.selectedItems()]

        def herausnehmen(self):
            wahl = self.ausgewaehlt() or [rel for rel, _ in (stand["liste"] or [])]
            if not wahl:
                return
            start = os.path.expanduser("~/Downloads")
            ziel = QFileDialog.getExistingDirectory(self, "Wohin sollen die Dateien kopiert werden?", start if os.path.isdir(start) else os.path.expanduser("~"))
            if not ziel or not stand["fertig"]:
                return
            stand["fertig"] = False

            def arbeit():
                try:
                    for i, rel in enumerate(wahl, 1):
                        stand["text"] = "Wird kopiert (%d von %d): %s" % (i, len(wahl), os.path.basename(rel))
                        backend.herunterladen(rel, os.path.join(ziel, rel))
                    stand["text"] = "%d Datei(en) kopiert nach %s" % (len(wahl), ziel)
                except Beendet:
                    stand["text"] = "Der Austausch wurde beendet."
                except Exception as ex:
                    stand["text"] = "Fehler: %s" % ex
                stand["fertig"] = True
            threading.Thread(target=arbeit, daemon=True).start()

        def loeschen(self):
            wahl = self.ausgewaehlt()
            if not wahl:
                return
            if QMessageBox.question(self, "Löschen", "Die ausgewählten Dateien aus dem Austausch löschen?\n(Ihre eigenen Originale bleiben erhalten.)") \
                    != QMessageBox.StandardButton.Yes:
                return
            try:
                for rel in wahl:
                    backend.loeschen(rel)
            except Beendet:
                pass
            self.aktualisieren()

        # -- Schliessen beendet den Austausch
        def closeEvent(self, e):
            if not stand["beendet"] and stand["liste"]:
                antwort = QMessageBox.question(self, "Austausch beenden",
                                               "Wenn Sie das Fenster schließen, ist der Austausch beendet und die Dateien hier verschwinden.\n\n"
                                               "Was Sie behalten möchten, nehmen Sie bitte vorher heraus.\n\nJetzt beenden?")
                if antwort != QMessageBox.StandardButton.Yes:
                    e.ignore()
                    return
            stand["beendet"] = True
            backend.ende()
            e.accept()

    w = Fenster()
    w.show()
    sys.exit(app.exec())


def verbinden(ip, port=TCP_PORT):
    if str(ip).startswith("syz-austausch:") or ":" in str(ip):
        try:
            ip, port = ziel_aus_adresse(str(ip))
        except ValueError:
            return 1
    subprocess.Popen(["kdialog", "--passivepopup", "Warte auf die Bestätigung des anderen Computers …", "8"])
    ergebnis = anfragen(ip, port)
    if ergebnis[0] != "ok":
        subprocess.run(["kdialog", "--title", "Austausch", "--sorry", ergebnis[1]])
        return 1
    _, token, name = ergebnis
    fenster(Fern(ip, port, token), name)
    return 0


# ---------------------------------------------------------------- Selbsttest

def selftest():
    os.environ["SYZ_AUSTAUSCH_AUTO"] = "ja"
    os.environ["SYZ_AUSTAUSCH_NOFENSTER"] = "1"
    server = server_starten("127.0.0.1", 0)
    port = server.server_address[1]
    assert sicherer_pfad("/tmp/x", "../a") is None and sicherer_pfad("/tmp/x", "/etc/passwd") == "/tmp/x/etc/passwd"
    assert sicherer_pfad("/tmp/x", "") is None
    # ohne Token nichts erlaubt
    try:
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/liste" % port), timeout=5)
        raise AssertionError("ohne Token erlaubt")
    except urllib.error.HTTPError as e:
        assert e.code == 403
    # abgelehnte Anfrage
    os.environ["SYZ_AUSTAUSCH_AUTO"] = "nein"
    assert anfragen("127.0.0.1", port)[0] == "fehler"
    os.environ["SYZ_AUSTAUSCH_AUTO"] = "ja"
    erg = anfragen("127.0.0.1", port)
    assert erg[0] == "ok", erg
    fern = Fern("127.0.0.1", port, erg[1])
    # zweite Anfrage waehrend laufender Sitzung: beschaeftigt
    assert anfragen("127.0.0.1", port)[0] == "fehler"
    assert fern.liste() == []
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "Ordner", "unter"))
        open(os.path.join(t, "Ordner", "a.txt"), "w").write("Hallo")
        open(os.path.join(t, "Ordner", "unter", "b.txt"), "w").write("Welt")
        for quelle, rel in pfade_sammeln([os.path.join(t, "Ordner")]):
            fern.hochladen(quelle, rel)
        namen = [r for r, _ in fern.liste()]
        assert namen == ["Ordner/a.txt", "Ordner/unter/b.txt"], namen
        fern.herunterladen("Ordner/unter/b.txt", os.path.join(t, "heraus", "b.txt"))
        assert open(os.path.join(t, "heraus", "b.txt")).read() == "Welt"
        # Ausbruch aus dem Ordner wird verweigert
        try:
            fern.hochladen(os.path.join(t, "Ordner", "a.txt"), "../../boese.txt")
            raise AssertionError("Ausbruch moeglich")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        # lokale Sicht (Rechner, der angenommen hat) sieht dasselbe
        lokal = Lokal(SITZUNG["inhalt"])
        assert [r for r, _ in lokal.liste()] == namen
        lokal.hochladen(os.path.join(t, "Ordner", "a.txt"), "von_dort.txt")
        assert "von_dort.txt" in [r for r, _ in fern.liste()]
        fern.loeschen("von_dort.txt")
        assert "von_dort.txt" not in [r for r, _ in lokal.liste()]
    ordner = SITZUNG["ordner"]
    fern.ende()
    time.sleep(0.3)
    assert not os.path.exists(ordner), "Ordner wurde nicht geloescht"
    try:
        fern.liste()
        raise AssertionError("nach Ende noch erlaubt")
    except Beendet:
        pass
    # Rechnerliste
    with tempfile.TemporaryDirectory() as t:
        d = os.path.join(t, "r.json")
        json.dump([{"name": "X", "ip": "1.2.3.4", "port": 1, "zeit": time.time()},
                   {"name": "alt", "ip": "1.2.3.5", "port": 1, "zeit": time.time() - 100}], open(d, "w"))
        assert [r["name"] for r in rechner_lesen(d)] == ["X"]
    # Eintraege in "Netzwerk"
    with tempfile.TemporaryDirectory() as t:
        netzwerk_eintraege([{"name": "PC-A (hans)", "ip": "192.168.1.5", "port": 47475},
                            {"name": "x\nURL=evil", "ip": "192.168.1.6", "port": 47475}], t)
        dat = sorted(os.listdir(t))
        assert dat == ["syz-austausch-192-168-1-5.desktop", "syz-austausch-192-168-1-6.desktop"], dat
        inhalt = open(os.path.join(t, dat[0])).read()
        assert "Name=PC-A (hans)" in inhalt and "URL=syz-austausch://192.168.1.5:47475/" in inhalt, inhalt
        assert [z for z in open(os.path.join(t, dat[1])).read().splitlines() if z.startswith("URL=")] == ["URL=syz-austausch://192.168.1.6:47475/"]
        open(os.path.join(t, "fremd.desktop"), "w").write("x")
        netzwerk_eintraege([{"name": "PC-A (hans)", "ip": "192.168.1.5", "port": 47475}], t)
        assert sorted(os.listdir(t)) == ["fremd.desktop", "syz-austausch-192-168-1-5.desktop"]
        netzwerk_eintraege([], t)
        assert os.listdir(t) == ["fremd.desktop"]
    assert ziel_aus_adresse("syz-austausch://192.168.1.5:47475/") == ("192.168.1.5", 47475)
    assert ziel_aus_adresse("syz-austausch://10.0.0.2/") == ("10.0.0.2", TCP_PORT)
    try:
        ziel_aus_adresse("syz-austausch://evil.example/")
        raise AssertionError("Name statt IP erlaubt")
    except ValueError:
        pass
    server.shutdown()
    print("AUSTAUSCH-OK")


if __name__ == "__main__":
    a = sys.argv
    if "--selftest" in a:
        selftest()
    elif "--dienst" in a:
        dienst()
    elif "--verbinden" in a:
        sys.exit(verbinden(a[a.index("--verbinden") + 1]))
    elif "--fenster-host" in a:
        i = a.index("--fenster-host")
        fenster(Lokal(a[i + 1]), a[i + 2])
    else:
        print(__doc__)
