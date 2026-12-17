#!/usr/bin/env python3
"""Haelt in der Seitenleiste des Dateimanagers das Hauptlaufwerk als "C:" benannt.

Der Dateimanager legt seine Orte in ~/.local/share/user-places.xbel an. Der Eintrag fuer file:/// heisst dort "Root".
Dieses Programm benennt ihn um, sobald die Datei da ist und wenn sie sich aendert."""
import os
import re
import sys
import tempfile
import time

NAME = "C:"
MUSTER = re.compile(r'(<bookmark href="file:///">\s*<title>)([^<]*)(</title>)')


def umbenennen(text):
    """Gibt den neuen Text zurueck, oder None wenn nichts zu aendern ist."""
    m = MUSTER.search(text)
    if not m or m.group(2) == NAME:
        return None
    return text[:m.start(2)] + NAME + text[m.end(2):]


def pruefen(pfad):
    try:
        text = open(pfad, encoding="utf-8").read()
    except OSError:
        return False
    neu = umbenennen(text)
    if neu is None:
        return False
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(pfad))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(neu)
    os.replace(tmp, pfad)
    return True


def selftest():
    a = '<xbel>\n <bookmark href="file:///home/x">\n  <title>Home</title>\n </bookmark>\n <bookmark href="file:///">\n  <title>Root</title>\n </bookmark>\n</xbel>\n'
    n = umbenennen(a)
    assert n and "<title>C:</title>" in n and "<title>Home</title>" in n
    assert umbenennen(n) is None
    assert umbenennen("<xbel></xbel>") is None
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "u.xbel")
        open(p, "w", encoding="utf-8").write(a)
        assert pruefen(p) and "<title>C:</title>" in open(p, encoding="utf-8").read() and not pruefen(p)
    print("ORTE-OK")


def main():
    pfad = os.path.expanduser("~/.local/share/user-places.xbel")
    while True:
        pruefen(pfad)
        time.sleep(4)


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
