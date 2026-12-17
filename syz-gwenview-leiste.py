#!/usr/bin/env python3
"""Setzt die Werkzeugleiste der Bilderanzeige (Gwenview).

Die Oberflaechenbeschreibung (gwenviewui.rc) steckt als Ressource im Programm. Dieses Skript liest sie dort aus,
ersetzt die Werkzeugleiste und legt die geaenderte Datei als vollstaendige Kopie mit gleicher Versionsnummer ab, damit
KDE sie anstelle der eingebauten verwendet."""
import glob
import os
import re
import subprocess
import sys
import zlib

LEISTE = """<ToolBar name="mainToolBar" noMerge="1" iconText="icononly">
    <Action name="go_previous" />
    <Action name="go_next" />
    <Separator />
    <Action name="rotate_left" />
    <Action name="rotate_right" />
    <Action name="mirror" />
    <Action name="flip" />
    <Action name="crop" />
    <Separator />
    <Action name="share" />
    <Action name="fullscreen" />
    <Action name="hamburger_menu" />
  </ToolBar>"""

ZIELE = ["/etc/skel/.local/share/kxmlgui6/gwenview", "/etc/skel/.local/share/kxmlgui5/gwenview"]


def ausschnitt(d):
    """Schneidet aus entpackten Daten die Beschreibung (<gui ...> ... </gui> oder <kpartgui ...>) heraus."""
    m = re.search(rb'<(gui|kpartgui)\s+name="gwenview"', d)
    if not m:
        return None
    ende = d.find(b"</" + m.group(1) + b">", m.start())
    if ende == -1:
        return None
    start = d.rfind(b"<?xml", 0, m.start())
    start = start if start != -1 and m.start() - start < 400 else m.start()
    return d[start:ende + len(m.group(1)) + 3].decode("utf-8", "replace")


def rc_finden(daten):
    """Sucht die Datei gwenviewui.rc in den Rohdaten (unkomprimiert, zlib- oder zstd-komprimiert)."""
    r = ausschnitt(daten)
    if r:
        return r
    for m in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", daten):
        try:
            d = zlib.decompressobj().decompress(daten[m.start():m.start() + 300000], 300000)
        except zlib.error:
            continue
        r = ausschnitt(d)
        if r:
            return r
    for m in re.finditer(rb"\x28\xb5\x2f\xfd", daten):
        try:
            p = subprocess.run(["zstd", "-dc"], input=daten[m.start():m.start() + 300000], capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        r = ausschnitt(p.stdout)
        if r:
            return r
    return None


def leiste_ersetzen(rc):
    neu, n = re.subn(r'<ToolBar name="mainToolBar".*?</ToolBar>', LEISTE, rc, count=1, flags=re.S)
    return neu if n else None


def main():
    kandidaten = ["/usr/bin/gwenview"] + sorted(glob.glob("/usr/lib/*/libgwenview*") + glob.glob("/usr/lib/*/gwenview/*") + glob.glob("/usr/lib/*/qt6/plugins/kf6/*/*gwenview*") + glob.glob("/usr/lib/*/qt6/plugins/kf6/*/*wenview*"))
    for pfad in kandidaten:
        if not os.path.isfile(pfad):
            continue
        rc = rc_finden(open(pfad, "rb").read())
        if rc:
            neu = leiste_ersetzen(rc)
            version = re.search(r'version="(\d+)"', rc)
            print("GWENVIEW-RC GEFUNDEN in", pfad, "Version", version.group(1) if version else "?", "Leiste:", bool(neu))
            if not neu:
                print("GWENVIEW-LEISTE: Werkzeugleiste im Text nicht gefunden")
                return 1
            neu = re.sub(r'(version=")(\d+)(")', lambda m: m.group(1) + str(int(m.group(2)) + 1000) + m.group(3), neu, count=1)
            for ziel in ZIELE:
                os.makedirs(ziel, exist_ok=True)
                open(os.path.join(ziel, "gwenviewui.rc"), "w", encoding="utf-8").write(neu)
                print("GWENVIEW-LEISTE GESCHRIEBEN:", ziel)
            return 0
    print("GWENVIEW-RC NICHT GEFUNDEN in:", kandidaten)
    return 1


def selftest():
    gui = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE gui SYSTEM "kpartgui.dtd">\n<gui name="gwenview" version="71">\n'
           '<ToolBar name="mainToolBar" noMerge="1"><Action name="browse"/></ToolBar>\n</gui>\n')
    g = rc_finden(os.urandom(50) + gui.encode() + os.urandom(50))
    assert g and g.startswith("<?xml") and g.endswith("</gui>") and "browse" in g
    n = leiste_ersetzen(g)
    assert n and "rotate_left" in n and 'version="71"' in n and "browse" not in n
    g2 = rc_finden(os.urandom(100) + len(gui).to_bytes(4, "big") + zlib.compress(gui.encode()) + os.urandom(50))
    assert g2 and "</gui>" in g2
    rc = ('<?xml version="1.0"?>\n<!DOCTYPE kpartgui SYSTEM "kpartgui.dtd">\n<kpartgui name="gwenview" version="71">\n'
          '<MenuBar><Menu name="file"><Action name="x"/></Menu></MenuBar>\n'
          '<ToolBar name="mainToolBar" noMerge="1">\n<Action name="go_start_page"/>\n<Action name="browse"/>\n</ToolBar>\n</kpartgui>\n')
    # unkomprimiert eingebettet
    assert rc_finden(b"\x00" * 50 + rc.encode() + b"\x01" * 50) == rc.strip() or "gwenview" in rc_finden(b"\x00" * 50 + rc.encode())
    # zlib-komprimiert eingebettet, mit Laengenvorsatz wie bei Qt-Ressourcen
    blob = os.urandom(200) + len(rc).to_bytes(4, "big") + zlib.compress(rc.encode()) + os.urandom(300)
    gefunden = rc_finden(blob)
    assert gefunden and 'version="71"' in gefunden and "browse" in gefunden
    neu = leiste_ersetzen(gefunden)
    assert neu and "rotate_left" in neu and "go_start_page" not in neu and "<Menu name=\"file\">" in neu and 'version="71"' in neu
    if subprocess.run(["which", "zstd"], capture_output=True).returncode == 0:
        z = subprocess.run(["zstd", "-c"], input=rc.encode(), capture_output=True).stdout
        g = rc_finden(os.urandom(100) + len(rc).to_bytes(4, "big") + z + os.urandom(100))
        assert g and 'version="71"' in g
    assert rc_finden(b"nichts hier") is None
    print("GWENVIEW-LEISTE-OK")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else sys.exit(main())
