#!/usr/bin/python3
"""ZIP-Datei erstellen: Rechtsklick auf Dateien oder Ordner im Explorer, ein Klick, fertig."""
import os
import subprocess
import sys
import zipfile


def ziel_name(paths):
    first = os.path.abspath(paths[0])
    folder = os.path.dirname(first)
    if len(paths) == 1:
        base = os.path.basename(first.rstrip("/"))
        if os.path.isfile(first):
            base = os.path.splitext(base)[0] or base
    else:
        base = "Archiv"
    target = os.path.join(folder, base + ".zip")
    n = 2
    while os.path.exists(target):
        target = os.path.join(folder, "%s (%d).zip" % (base, n))
        n += 1
    return target


def packen(paths, target):
    count = 0
    skip = os.path.abspath(target)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            p = os.path.abspath(p.rstrip("/")) if p != "/" else p
            if os.path.isdir(p):
                parent = os.path.dirname(p)
                z.write(p, os.path.relpath(p, parent) + "/")
                for root, dirs, files in os.walk(p):
                    for d in dirs:
                        full = os.path.join(root, d)
                        z.write(full, os.path.relpath(full, parent) + "/")
                    for f in files:
                        full = os.path.join(root, f)
                        if os.path.abspath(full) == skip or os.path.islink(full):
                            continue
                        z.write(full, os.path.relpath(full, parent))
                        count += 1
            elif os.path.isfile(p):
                z.write(p, os.path.basename(p))
                count += 1
    return count


def melden(text):
    try:
        subprocess.run(["kdialog", "--title", "ZIP-Datei erstellen", "--passivepopup", text, "6"], timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def main():
    paths = [p for p in sys.argv[1:] if os.path.exists(p)]
    if not paths:
        return 1
    target = ziel_name(paths)
    try:
        packen(paths, target)
    except OSError as e:
        melden("Das hat leider nicht geklappt: %s" % e.strerror)
        try:
            os.remove(target)
        except OSError:
            pass
        return 1
    melden("Fertig: %s" % os.path.basename(target))
    return 0


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "Ordner", "unter"))
        open(os.path.join(d, "Ordner", "a.txt"), "w").write("a")
        open(os.path.join(d, "Ordner", "unter", "b.txt"), "w").write("b")
        open(os.path.join(d, "Brief.docx"), "w").write("x")
        t = ziel_name([os.path.join(d, "Ordner")])
        assert t.endswith("Ordner.zip")
        assert packen([os.path.join(d, "Ordner")], t) == 2
        names = zipfile.ZipFile(t).namelist()
        assert "Ordner/a.txt" in names and "Ordner/unter/b.txt" in names, names
        t2 = ziel_name([os.path.join(d, "Brief.docx")])
        assert t2.endswith("Brief.zip")
        t3 = ziel_name([os.path.join(d, "Ordner"), os.path.join(d, "Brief.docx")])
        assert t3.endswith("Archiv.zip")
        open(t, "a").close()
        assert ziel_name([os.path.join(d, "Ordner")]).endswith("Ordner (2).zip")
    print("ZIP-OK")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    sys.exit(main())
