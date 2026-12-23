#!/usr/bin/python3
"""SyZ Update: holt neue SyZ-Programme (Store, Windows-Assistent, Menue ...) und spielt sie ein, ohne Neuinstallation.

Aufrufe:
  syz-update              Fenster
  syz-update --check      im Hintergrund pruefen, nur bei Neuem das Fenster zeigen
  syz-update --install <ordner>   (als Administrator) Dateien aus dem Ordner einspielen
  syz-update --selftest   Pruefung ohne Fenster
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

REPO = "patrickseissler-max/syz-os"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
BUILD_FILE = "/etc/syz-build"
NVIDIA = "/usr/local/sbin/syz-nvidia"
NVIDIA_MELDUNG = "/var/lib/syz/nvidia-meldung.txt"
ALLOWED = ("/usr/local/bin/", "/usr/local/sbin/", "/usr/share/syz/")


def vlabel(n):
    """Versionen ab 1 Milliarde sind Zeitstempel: als Datum zeigen."""
    if n > 10**9:
        import time
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(n))
    return "Build %d" % n


def my_build():
    try:
        return int(open(BUILD_FILE).read().strip())
    except (OSError, ValueError):
        return 0


def latest():
    """(Build-Nummer, Download-Adresse Paket, Adresse Pruefsumme, Hinweise) oder None."""
    try:
        req = urllib.request.Request(API, headers={"User-Agent": "syz-update"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
        body = data.get("body") or ""
        number = None
        for line in body.splitlines():
            if line.startswith("Version:"):
                try:
                    number = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
        if number is None:
            number = int(str(data["tag_name"]).split("-")[-1])
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
        if "syz-update.tar.gz" not in assets or "syz-update.sha256" not in assets:
            return None
        return number, assets["syz-update.tar.gz"], assets["syz-update.sha256"], data.get("body") or ""
    except Exception:
        return None


def fetch(url, target):
    req = urllib.request.Request(url, headers={"User-Agent": "syz-update"})
    with urllib.request.urlopen(req, timeout=60) as r, open(target, "wb") as f:
        shutil.copyfileobj(r, f)


def safe_target(path):
    path = os.path.normpath(path)
    return path.startswith(ALLOWED) and ".." not in path.split(os.sep)


def install_from(folder):
    """Als Administrator: nur Ziele aus der erlaubten Liste, nur Dateien aus dem Paket."""
    with open(os.path.join(folder, "manifest.txt"), encoding="utf-8") as f:
        lines = [l.split() for l in f if l.strip() and not l.startswith("#")]
    done = 0
    for name, target in lines:
        src = os.path.join(folder, os.path.basename(name))
        if not os.path.isfile(src) or not safe_target(target):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(src, target + ".neu")
        os.chmod(target + ".neu", 0o755)
        os.replace(target + ".neu", target)
        done += 1
    try:
        with open(os.path.join(folder, "build.txt")) as f:
            number = int(f.read().strip())
        with open(BUILD_FILE, "w") as f:
            f.write("%d\n" % number)
    except (OSError, ValueError):
        pass
    # Nvidia-Karte da, Treiber fehlt: einrichten (macht nichts, wenn keine Nvidia-Karte da ist)
    if os.path.exists(NVIDIA):
        try:
            os.remove(NVIDIA_MELDUNG)
        except OSError:
            pass
        subprocess.run([NVIDIA, "--auto"])
    return done


def run_update(info, progress=lambda p, t: None):
    number, url, sum_url, _ = info
    work = tempfile.mkdtemp(prefix="syz-update-")
    try:
        progress(10, "Wird geladen ...")
        pkg, summ = os.path.join(work, "p.tar.gz"), os.path.join(work, "p.sha256")
        fetch(url, pkg)
        fetch(sum_url, summ)
        progress(50, "Wird geprüft ...")
        want = open(summ).read().split()[0].strip().lower()
        if hashlib.sha256(open(pkg, "rb").read()).hexdigest() != want:
            return False, "Die Datei ist beschädigt. Bitte später noch einmal versuchen."
        out = os.path.join(work, "x")
        os.makedirs(out)
        with tarfile.open(pkg) as t:
            for m in t.getmembers():
                if not m.isfile() or "/" in m.name or m.name.startswith("."):
                    continue
                t.extract(m, out, filter="data")
        progress(70, "Wird eingespielt ... (ein Nvidia-Treiber kann einige Minuten dauern)")
        cmd = ["pkexec", "/usr/local/bin/syz-update", "--install", out] if os.geteuid() else ["/usr/local/bin/syz-update", "--install", out]
        proc = subprocess.Popen(cmd)
        while proc.poll() is None:  # Fenster bedienbar halten, solange installiert wird
            progress(70, "Wird eingespielt ... (ein Nvidia-Treiber kann einige Minuten dauern)")
            time.sleep(0.3)
        if proc.returncode != 0:
            return False, "Das Einspielen hat nicht geklappt."
        progress(100, "Fertig")
        text = "Fertig. Die Änderungen gelten beim nächsten Öffnen der Programme."
        try:
            with open(NVIDIA_MELDUNG, encoding="utf-8") as f:
                text += "\n\n" + f.read().strip()
        except OSError:
            pass
        return True, text
    except Exception as error:
        return False, "Das hat nicht geklappt: %s" % error
    finally:
        shutil.rmtree(work, ignore_errors=True)


def nvidia_wechsel():
    """Welcher Treiberwechsel angeboten wird: "zurueck", "neu" oder nichts."""
    try:
        wahl = subprocess.run([NVIDIA, "--stand"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=20).stdout.strip()
    except Exception:
        return ""
    return wahl if wahl in ("zurueck", "neu") else ""


def nvidia_knopf(app, d, box, label, sperren):
    """Knopf zum Wechseln zwischen vorherigem und neuem Nvidia-Treiber, nur wenn es etwas zu wechseln gibt."""
    from PyQt6.QtWidgets import QMessageBox, QPushButton
    wahl = nvidia_wechsel()
    if not wahl:
        return
    name = "Vorheriger Nvidia-Treiber" if wahl == "zurueck" else "Neuer Nvidia-Treiber"
    frage = ("Laufen Spiele mit dem neuen Nvidia-Treiber schlechter?\n\nDann wird jetzt der vorherige Treiber eingerichtet."
             if wahl == "zurueck" else "Den neuen Nvidia-Treiber wieder einrichten?")
    knopf = QPushButton(name)
    knopf.setObjectName("spaeter")
    box.addWidget(knopf)
    sperren.append(knopf)

    def wechseln():
        m = QMessageBox(d)
        m.setWindowTitle("SyZ Update")
        m.setText(frage + "\nDas dauert einige Minuten und braucht Internet. Danach neu starten.")
        ja, nein = m.addButton("Ja, wechseln", QMessageBox.ButtonRole.AcceptRole), m.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        nein.setObjectName("spaeter")
        m.exec()
        if m.clickedButton() is not ja:
            return
        for k in sperren:
            k.setEnabled(False)
        label.setText("Der Treiber wird gewechselt. Das kann 10 Minuten dauern.\nBitte den Computer nicht ausschalten.")
        proc = subprocess.Popen(["pkexec", NVIDIA, "--" + wahl])
        while proc.poll() is None:
            app.processEvents()
            time.sleep(0.1)
        text = "Das hat nicht geklappt."
        if proc.returncode in (126, 127):
            text = "Es wurde nichts geändert."
        else:
            try:
                with open(NVIDIA_MELDUNG, encoding="utf-8") as f:
                    text = f.read().strip() or text
            except OSError:
                pass
        label.setText(text)
        for k in sperren:
            k.setEnabled(True)
        if proc.returncode not in (126, 127):
            knopf.hide()
    knopf.clicked.connect(wechseln)


def window(info, mine):
    from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout)
    from PyQt6.QtGui import QIcon

    app = QApplication.instance() or QApplication(sys.argv)
    d = QDialog()
    d.setWindowTitle("SyZ Update")
    d.setWindowIcon(QIcon.fromTheme("syz-start"))
    d.setMinimumWidth(460)
    d.setStyleSheet("QDialog{background:#0f1b2d;} QLabel{color:#fff;font-size:15px;} QPushButton{background:#17c3a2;color:#04222a;"
                    "border:0;border-radius:10px;padding:10px 20px;font-size:15px;} QPushButton#spaeter{background:#2a3a52;color:#fff;}")
    box = QVBoxLayout(d)
    title = QLabel("SyZ Update")
    title.setStyleSheet("font-size:20px;font-weight:bold;")
    box.addWidget(title)
    if info is None:
        label = QLabel("Deine Version: %s\nDu hast bereits alles Neue." % vlabel(mine) if mine else
                       "Gerade kann nicht nach Neuem gesucht werden.\nBitte die Internetverbindung prüfen.")
        label.setWordWrap(True)
        box.addWidget(label)
        ok = QPushButton("Schließen")
        ok.clicked.connect(d.accept)
        nvidia_knopf(app, d, box, label, [ok])
        box.addWidget(ok)
        d.exec()
        return
    number, _, _, notes = info
    text = "Deine Version: %s\nNeu verfügbar: %s" % (vlabel(mine), vlabel(number))
    notes = "\n".join(l for l in notes.splitlines() if l.strip().startswith(("•", "-", "*")))[:600]
    if notes:
        text += "\n\n" + notes
    label = QLabel(text)
    label.setWordWrap(True)
    box.addWidget(label)
    bar = QProgressBar()
    bar.hide()
    box.addWidget(bar)
    row = QHBoxLayout()
    go, later = QPushButton("Jetzt aktualisieren"), QPushButton("Später")
    later.setObjectName("spaeter")
    row.addWidget(go)
    row.addWidget(later)
    box.addLayout(row)
    later.clicked.connect(d.reject)
    sperren = [go, later]
    nvidia_knopf(app, d, box, label, sperren)

    def start():
        for k in sperren:
            k.setEnabled(False)
        bar.show()
        def progress(p, t):
            bar.setValue(p)
            label.setText(t)
            app.processEvents()
        ok, msg = run_update(info, progress)
        label.setText(msg)
        bar.hide()
        go.hide()
        later.setText("Schließen")
        later.setEnabled(True)
        for k in sperren[2:]:  # nach einem Update erst neu starten, dann wechseln
            k.hide()
    go.clicked.connect(start)
    d.exec()


def main(argv):
    if len(argv) > 2 and argv[1] == "--install":
        return 0 if install_from(argv[2]) else 1
    mine = my_build()
    if len(argv) > 1 and argv[1] == "--check" and os.path.exists(NVIDIA):
        try:  # fragt einmal, wenn eine Nvidia-Karte ohne Treiber da ist
            subprocess.run([NVIDIA, "--login"], timeout=3600)
        except Exception:
            pass
    info = latest()
    if len(argv) > 1 and argv[1] == "--check":
        if info is None or info[0] <= mine:
            return 0
    elif info is not None and info[0] <= mine:
        info = None
    window(info, mine)
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        # Paket mit Testdatei einspielen, aber nur in erlaubte Ziele
        assert safe_target("/usr/local/bin/x") and not safe_target("/etc/passwd") and not safe_target("/usr/local/bin/../../etc/x")
        sys.exit(0)
    sys.exit(main(sys.argv))
