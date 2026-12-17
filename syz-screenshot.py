#!/usr/bin/python3
"""Bildschirmfoto in SyZ OS: Auswahl (Bereich, Vollbild, aktives Fenster, Fenster waehlen), danach nur zwei Knoepfe:
Speichern unter / Kopieren. Aufgenommen wird mit Spectacle im Hintergrund."""
import datetime
import json
import os
import subprocess
import sys
import tempfile

MODI = [
    ("Rechteckiger Bereich", ["-r"]),
    ("Vollbild", ["-f"]),
    ("Aktives Fenster", ["-a"]),
    ("Fenster auswählen", None),   # Klick auf das gewuenschte Fenster, Esc bricht ab
]


def befehl(flags, datei):
    return ["spectacle", "-b", "-n"] + flags + ["-o", datei]


def _zahl(v):
    if isinstance(v, dict):
        v = v.get("data", v)
    return v if isinstance(v, (int, float)) else None


def fenster_rahmen(text):
    """Liest x, y, Breite, Hoehe aus der Antwort von KWin (busctl --json=short)."""
    def suche(o):
        if isinstance(o, dict):
            if all(k in o for k in ("x", "y", "width", "height")):
                werte = [_zahl(o[k]) for k in ("x", "y", "width", "height")]
                if None not in werte:
                    return werte
            for v in o.values():
                r = suche(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = suche(v)
                if r:
                    return r
        return None
    try:
        return suche(json.loads(text))
    except ValueError:
        return None


def fenster_waehlen():
    """Der Nutzer klickt ein Fenster an (Esc bricht ab). Ergebnis: (x, y, breite, hoehe) oder None."""
    try:
        out = subprocess.run(["busctl", "--user", "--json=short", "call", "org.kde.KWin", "/KWin", "org.kde.KWin",
                              "queryWindowInfo"], capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    return fenster_rahmen(out.stdout) if out.returncode == 0 else None


def rechteck(p1, p2):
    """Rechteck (x, y, breite, hoehe) aus zwei Eckpunkten, egal in welcher Richtung gezogen wurde."""
    x1, y1 = p1
    x2, y2 = p2
    return (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))


def vorschlag(ordner):
    name = "Bildschirmfoto_%s.png" % datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return os.path.join(ordner, name)


def gui():
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QGuiApplication, QImage
    from PyQt6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

    app = QApplication(sys.argv)
    app.setApplicationName("syz-screenshot")
    datei = os.path.join(tempfile.gettempdir(), "syz-bildschirmfoto-%d.png" % os.getpid())

    def mitte(w):
        geo = QGuiApplication.primaryScreen().availableGeometry()
        w.adjustSize()
        w.move(geo.center() - w.rect().center())

    class Wahl(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Bildschirmfoto")
            lay = QVBoxLayout(self)
            kopf = QLabel("Was soll aufgenommen werden?")
            kopf.setStyleSheet("font-size: 16px; font-weight: 600;")
            lay.addWidget(kopf)
            for text, flags in MODI:
                b = QPushButton(text)
                b.setStyleSheet("font-size: 15px; padding: 10px;")
                b.clicked.connect(lambda _=False, f=flags: self.start(f))
                lay.addWidget(b)

        def start(self, flags):
            self.hide()
            QTimer.singleShot(400, lambda: self.aufnehmen(flags))

        def aufnehmen(self, flags):
            rahmen = None
            if flags is None:
                rahmen = fenster_waehlen()
                if rahmen is None:
                    app.quit()
                    return
                flags = ["-f"]
            if flags == ["-r"]:
                # eigene Auswahl: erst den Bildschirm aufnehmen, dann das Rechteck selbst aufziehen lassen
                subprocess.run(befehl(["-m"], datei))
                if not os.path.exists(datei) or os.path.getsize(datei) == 0:
                    app.quit()
                    return
                self.bereich = Bereich(datei)
                return
            subprocess.run(befehl(flags, datei))
            if rahmen is not None and os.path.exists(datei):
                bild = QImage(datei)
                skala = bild.width() / max(1, QGuiApplication.primaryScreen().geometry().width())
                x0, y0 = QGuiApplication.primaryScreen().geometry().x(), QGuiApplication.primaryScreen().geometry().y()
                x, y, br, ho = rahmen
                bild.copy(int((x - x0) * skala), int((y - y0) * skala), int(br * skala), int(ho * skala)).save(datei)
            if not os.path.exists(datei) or os.path.getsize(datei) == 0:
                app.quit()
                return
            self.dialog = Ende()
            self.dialog.show()
            mitte(self.dialog)

        def keyPressEvent(self, e):
            if e.key() == Qt.Key.Key_Escape:
                app.quit()

    class Bereich(QWidget):
        """Eigene Auswahl: das Bildschirmfoto wird abgedunkelt gezeigt, man zieht ein Rechteck auf,
        danach erscheinen nur die Knoepfe Speichern unter und Kopieren."""

        def __init__(self, pfad):
            super().__init__()
            from PyQt6.QtGui import QCursor, QPixmap
            self.bild = QPixmap(pfad)
            self.start = None
            self.ende = None
            self.fertig = False
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            self.setCursor(Qt.CursorShape.CrossCursor)
            bildschirm = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            self.setGeometry(bildschirm.geometry())
            self.knoepfe = QWidget(self)
            lay = QHBoxLayout(self.knoepfe)
            lay.setContentsMargins(6, 6, 6, 6)
            for text, fn in (("Speichern unter", self.speichern), ("Kopieren", self.kopieren)):
                b = QPushButton(text)
                b.setStyleSheet("font-size: 15px; padding: 10px 18px;")
                b.clicked.connect(fn)
                lay.addWidget(b)
            self.knoepfe.hide()
            self.showFullScreen()

        def auswahl(self):
            if self.start is None or self.ende is None:
                return None
            from PyQt6.QtCore import QRect
            x, y, br, ho = rechteck((self.start.x(), self.start.y()), (self.ende.x(), self.ende.y()))
            return QRect(x, y, br, ho)

        def paintEvent(self, e):
            from PyQt6.QtGui import QColor, QPainter, QPen
            p = QPainter(self)
            p.drawPixmap(self.rect(), self.bild)
            dunkel = QColor(0, 0, 0, 120)
            r = self.auswahl()
            if r is None or r.width() < 2 or r.height() < 2:
                p.fillRect(self.rect(), dunkel)
                return
            p.fillRect(0, 0, self.width(), r.top(), dunkel)
            p.fillRect(0, r.bottom() + 1, self.width(), self.height() - r.bottom() - 1, dunkel)
            p.fillRect(0, r.top(), r.left(), r.height(), dunkel)
            p.fillRect(r.right() + 1, r.top(), self.width() - r.right() - 1, r.height(), dunkel)
            p.setPen(QPen(QColor(0, 160, 255), 2))
            p.drawRect(r)

        def mousePressEvent(self, e):
            if e.button() == Qt.MouseButton.RightButton:
                self.start = self.ende = None
                self.fertig = False
                self.knoepfe.hide()
                self.update()
                return
            self.start = e.position().toPoint()
            self.ende = self.start
            self.fertig = False
            self.knoepfe.hide()
            self.update()

        def mouseMoveEvent(self, e):
            if self.start is not None and not self.fertig:
                self.ende = e.position().toPoint()
                self.update()

        def mouseReleaseEvent(self, e):
            if self.start is None or e.button() != Qt.MouseButton.LeftButton:
                return
            self.ende = e.position().toPoint()
            r = self.auswahl()
            if r.width() < 6 or r.height() < 6:
                self.start = self.ende = None
                self.update()
                return
            self.fertig = True
            self.knoepfe.adjustSize()
            x = min(max(0, r.right() - self.knoepfe.width()), self.width() - self.knoepfe.width())
            y = r.bottom() + 8
            if y + self.knoepfe.height() > self.height():
                y = max(0, r.top() - self.knoepfe.height() - 8)
            self.knoepfe.move(x, y)
            self.knoepfe.show()
            self.update()

        def keyPressEvent(self, e):
            if e.key() == Qt.Key.Key_Escape:
                app.quit()

        def ausschnitt(self):
            r = self.auswahl()
            skala = self.bild.width() / max(1, self.width())
            return self.bild.copy(int(r.x() * skala), int(r.y() * skala), int(r.width() * skala), int(r.height() * skala)).toImage()

        def kopieren(self):
            QGuiApplication.clipboard().setImage(self.ausschnitt())
            self.hide()
            QTimer.singleShot(800, app.quit)

        def speichern(self):
            bild = self.ausschnitt()
            self.hide()
            ordner = os.path.join(os.path.expanduser("~"), "Bilder")
            if not os.path.isdir(ordner):
                ordner = os.path.expanduser("~")
            ziel, _ = QFileDialog.getSaveFileName(None, "Speichern unter", vorschlag(ordner), "Bild (*.png)")
            if ziel:
                if not ziel.lower().endswith(".png"):
                    ziel += ".png"
                bild.save(ziel)
            app.quit()

    class Ende(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Bildschirmfoto")
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            lay = QHBoxLayout(self)
            for text, fn in (("Speichern unter", self.speichern), ("Kopieren", self.kopieren)):
                b = QPushButton(text)
                b.setStyleSheet("font-size: 17px; padding: 14px 22px;")
                b.clicked.connect(fn)
                lay.addWidget(b)

        def kopieren(self):
            QGuiApplication.clipboard().setImage(QImage(datei))
            QTimer.singleShot(800, app.quit)

        def speichern(self):
            ordner = os.path.join(os.path.expanduser("~"), "Bilder")
            if not os.path.isdir(ordner):
                ordner = os.path.expanduser("~")
            ziel, _ = QFileDialog.getSaveFileName(self, "Speichern unter", vorschlag(ordner), "Bild (*.png)")
            if ziel:
                if not ziel.lower().endswith(".png"):
                    ziel += ".png"
                QImage(datei).save(ziel)
                app.quit()

        def keyPressEvent(self, e):
            if e.key() == Qt.Key.Key_Escape:
                app.quit()

    app.aboutToQuit.connect(lambda: os.path.exists(datei) and os.remove(datei))
    w = Wahl()
    if "--bereich" in sys.argv:
        QTimer.singleShot(0, lambda: w.start(["-r"]))
    else:
        w.show()
        mitte(w)
    return app.exec()


def selftest():
    assert befehl(["-r"], "/tmp/x.png")[:3] == ["spectacle", "-b", "-n"] and befehl(["-r"], "/tmp/x.png")[-2:] == ["-o", "/tmp/x.png"]
    assert len(MODI) == 4
    assert rechteck((10, 20), (110, 220)) == (10, 20, 100, 200) and rechteck((110, 220), (10, 20)) == (10, 20, 100, 200)
    beispiel = '{"type":"a{sv}","data":[{"x":{"type":"i","data":100},"y":{"type":"i","data":50},"width":{"type":"i","data":800},"height":{"type":"i","data":600},"caption":{"type":"s","data":"x"}}]}'
    assert fenster_rahmen(beispiel) == [100, 50, 800, 600], fenster_rahmen(beispiel)
    assert fenster_rahmen("kein json") is None
    assert vorschlag("/home/x/Bilder").startswith("/home/x/Bilder/Bildschirmfoto_") and vorschlag("/a").endswith(".png")
    try:
        import PyQt6  # noqa: F401
    except ImportError:
        print("SCREENSHOT-OK (ohne Oberflaeche)")
        return 0
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    print("SCREENSHOT-OK")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    sys.exit(gui())
