#!/usr/bin/env python3
"""Windows-SyZOS-Transfer: holt Ordner und die Programmliste von Windows auf den SyZ-OS-Stick.

Laeuft unter Windows (als .exe vom Stick). Schreibt nach <Ziel>\\SyZ-Transfer\\ :
  manifest.json   Liste der Ordner und Programme
  Dateien\\<Name> die kopierten Ordner
SyZ OS liest das beim ersten Start ein.
"""
import ctypes
import json
import os
import shutil
import sys
import threading
import time
import uuid

TRANSFER = "SyZ-Transfer"
# Name -> (Windows-Kennung des bekannten Ordners, Ordnername als Ersatz)
FOLDERS = [
    ("Bilder", "33E28130-4E1E-4676-835A-98395C3BC3BB", "Pictures"),
    ("Videos", "18989B1D-99B5-455B-841C-AB7C74E4DDFC", "Videos"),
    ("Dokumente", "FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents"),
    ("Downloads", "374DE290-123F-4565-9164-39C4925E467B", "Downloads"),
    ("Musik", "4BD8D571-6D19-48D3-BE97-422220080E43", "Music"),
    ("Desktop", "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Desktop"),
]


def known_folder(guid, fallback):
    """Pfad eines Windows-Ordners (auch wenn er in OneDrive liegt), sonst ~/<fallback>."""
    if os.name == "nt":
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
            u = uuid.UUID(guid)
            g = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ptr)) == 0:
                path = ptr.value
                ctypes.windll.ole32.CoTaskMemFree(ptr)
                if path and os.path.isdir(path):
                    return path
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), fallback)


def folder_size(path, cancelled=lambda: False):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            if cancelled():
                return total
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def list_programs():
    """Namen der installierten Programme aus der Windows-Registrierung."""
    names = set()
    if os.name != "nt":
        return []
    import winreg
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0)]
    for hive, path, flag in keys:
        try:
            root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | flag)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                sub = winreg.OpenKey(root, winreg.EnumKey(root, i))
                name = winreg.QueryValueEx(sub, "DisplayName")[0]
                try:
                    if winreg.QueryValueEx(sub, "SystemComponent")[0] == 1:
                        continue
                except OSError:
                    pass
                if isinstance(name, str) and name.strip():
                    names.add(name.strip())
            except OSError:
                continue
    return sorted(names, key=str.lower)


def usage_percent(used, total, add):
    return 100.0 * (used + add) / total if total else 100.0


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit)).replace(".", ",")
        n /= 1024.0


def copy_folder(src, dst, progress, cancelled=lambda: False):
    errors = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for name in files:
            if cancelled():
                return errors
            s, d = os.path.join(root, name), os.path.join(target, name)
            try:
                size = os.path.getsize(s)
                if not (os.path.exists(d) and os.path.getsize(d) == size):
                    shutil.copyfile(s, d)
                progress(size)
            except OSError:
                errors += 1
    return errors


def write_manifest(target, items, programs):
    base = os.path.join(target, TRANSFER)
    os.makedirs(base, exist_ok=True)
    data = {"version": 1,
            "ordner": [{"name": n, "pfad": os.path.join("Dateien", n), "groesse": s} for n, s in items],
            "programme": [{"name": p} for p in programs]}
    with open(os.path.join(base, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def default_target():
    """Der Stick, von dem das Programm gestartet wurde (Hauptordner des Laufwerks)."""
    exe = os.path.abspath(sys.argv[0])
    drive, _ = os.path.splitdrive(exe)
    return (drive + os.sep) if drive else os.path.dirname(exe)


def gui():
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Windows-SyZOS-Transfer")
    root.geometry("680x780")
    root.minsize(640, 700)
    state = {"target": default_target(), "cancel": False, "running": False}
    sizes, vars_ = {}, {}
    programs = []

    bottom = tk.Frame(root)
    bottom.pack(side="bottom", fill="x", pady=(0, 12))
    tk.Label(root, text="Windows-SyZOS-Transfer", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=16, pady=(14, 0))
    tk.Label(root, text="Wählen Sie, was Sie in SyZ OS mitnehmen möchten. Ihre Dateien bleiben unter Windows unverändert.",
             wraplength=600, justify="left", font=("Segoe UI", 10)).pack(anchor="w", padx=16, pady=(0, 10))
    box = tk.Frame(root)
    box.pack(fill="x", padx=16)
    labels = {}
    for name, guid, fallback in FOLDERS:
        path = known_folder(guid, fallback)
        v = tk.BooleanVar(value=name != "Desktop" or True)
        vars_[name] = (v, path)
        row = tk.Frame(box)
        row.pack(fill="x", pady=2)
        tk.Checkbutton(row, text=name, variable=v, font=("Segoe UI", 11), command=lambda: update()).pack(side="left")
        labels[name] = tk.Label(row, text="wird berechnet …", font=("Segoe UI", 10), fg="gray")
        labels[name].pack(side="right")
    prog = tk.Label(root, text="", font=("Segoe UI", 10), justify="left", wraplength=600)
    prog.pack(anchor="w", padx=16, pady=(8, 0))
    tk.Label(root, text="Programmliste: Die Namen Ihrer installierten Programme werden mitgenommen, damit SyZ OS "
                        "passende Programme vorschlagen kann.", wraplength=600, justify="left",
             font=("Segoe UI", 10)).pack(anchor="w", padx=16, pady=(10, 0))
    inc_prog = tk.BooleanVar(value=True)
    tk.Checkbutton(root, text="Programmliste mitnehmen", variable=inc_prog, font=("Segoe UI", 11)).pack(anchor="w", padx=16)

    tk.Label(root, text="Gespeichert wird auf diesem Stick (%s)." % state["target"], font=("Segoe UI", 10)).pack(
        anchor="w", padx=16, pady=(10, 0))
    gauge = ttk.Progressbar(root, length=600, maximum=100)
    gauge.pack(padx=16, pady=(6, 0))
    gauge_lbl = tk.Label(root, text="", font=("Segoe UI", 10))
    gauge_lbl.pack(anchor="w", padx=16)

    def selected():
        return [(n, p) for n, (v, p) in vars_.items() if v.get() and n in sizes]

    def update():
        add = sum(sizes[n] for n, _ in selected())
        try:
            du = shutil.disk_usage(state["target"])
        except OSError:
            gauge_lbl.config(text="Der Stick ist nicht lesbar", fg="red")
            return
        pct = usage_percent(du.used, du.total, add)
        gauge["value"] = min(pct, 100)
        if add > du.free:
            gauge_lbl.config(text="Zu wenig Platz auf dem Stick: es fehlen %s. Wählen Sie weniger aus." %
                             human(add - du.free), fg="red")
        else:
            gauge_lbl.config(text="Der Stick ist danach zu %d %% voll (%s von %s frei)." % (
                round(pct), human(du.free - add), human(du.total)), fg="black")

    wait = ttk.Progressbar(root, length=600, mode="indeterminate")
    wait.pack(padx=16, pady=(8, 0))
    wait_lbl = tk.Label(root, text="Ordner werden gezählt … einen Moment bitte.", font=("Segoe UI", 10))
    wait_lbl.pack(anchor="w", padx=16)
    wait.start(12)

    def measure_done():
        wait.stop()
        wait.pack_forget()
        wait_lbl.pack_forget()
        start.config(state="normal")

    def measure():
        for name, (v, path) in vars_.items():
            sizes[name] = folder_size(path)
            root.after(0, lambda n=name: labels[n].config(text=human(sizes[n]), fg="black"))
        root.after(0, update)
        if os.name == "nt":
            root.after(0, lambda: wait_lbl.config(text="Programmliste wird gelesen …"))
            programs.extend(list_programs())
        root.after(0, measure_done)

    bar = ttk.Progressbar(root, length=600, maximum=100)
    bar.pack(padx=16, pady=(14, 0))
    result = tk.Label(root, text="", font=("Segoe UI", 10), wraplength=600, justify="left")
    result.pack(anchor="w", padx=16)

    def run():
        chosen = selected()
        if not chosen:
            messagebox.showinfo("Nichts gewählt", "Bitte wählen Sie mindestens einen Ordner.")
            return
        add = sum(sizes[n] for n, _ in chosen)
        try:
            if add > shutil.disk_usage(state["target"]).free:
                messagebox.showwarning("Zu wenig Platz", "Der Stick ist zu klein für diese Auswahl.")
                return
        except OSError:
            messagebox.showwarning("Stick", "Der Stick ist nicht lesbar.")
            return
        state["running"], state["cancel"] = True, False
        start.config(state="disabled")
        cancel_btn.pack(side="left", padx=8)
        result.config(text="Wird kopiert … das kann bei großen Mengen dauern.")

        def work():
            done, errors = [0], 0
            total = add or 1
            t0 = time.time()
            items = []
            for name, path in chosen:
                dst = os.path.join(state["target"], TRANSFER, "Dateien", name)

                def prog_cb(n):
                    done[0] += n
                    el = max(time.time() - t0, 1.0)
                    rest = (total - done[0]) / (done[0] / el) if done[0] else 0
                    txt = "%s von %s kopiert" % (human(done[0]), human(total))
                    if done[0] and el > 10:
                        txt += ", noch etwa %d Min." % max(1, round(rest / 60))
                    root.after(0, lambda: (bar.config(value=100.0 * done[0] / total), result.config(text=txt)))
                errors += copy_folder(path, dst, prog_cb, lambda: state["cancel"])
                items.append((name, sizes[name]))
                if state["cancel"]:
                    break
            if not state["cancel"]:
                write_manifest(state["target"], items, programs if inc_prog.get() else [])
            state["running"] = False
            msg = ("Fertig. Ziehen Sie den Stick ab, starten Sie von ihm SyZ OS und installieren Sie es. "
                   "Ihre Dateien werden dort übernommen." if not state["cancel"] else "Abgebrochen.")
            if errors:
                msg += " (%d Dateien ließen sich nicht kopieren.)" % errors
            root.after(0, lambda: (result.config(text=msg), start.config(state="normal"), cancel_btn.pack_forget()))
        threading.Thread(target=work, daemon=True).start()

    btns = tk.Frame(bottom)
    btns.pack()
    start = tk.Button(btns, text="Auf den Stick kopieren", font=("Segoe UI", 12, "bold"), command=run, state="disabled")
    start.pack(side="left")
    cancel_btn = tk.Button(btns, text="Abbrechen", font=("Segoe UI", 12), command=lambda: state.update(cancel=True))
    threading.Thread(target=measure, daemon=True).start()
    root.protocol("WM_DELETE_WINDOW", lambda: (state.update(cancel=True), root.destroy()))
    root.mainloop()


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "Bilder")
        os.makedirs(os.path.join(src, "u"))
        open(os.path.join(src, "u", "a.jpg"), "wb").write(b"1" * 2048)
        open(os.path.join(src, "b.jpg"), "wb").write(b"2" * 1024)
        assert folder_size(src) == 3072
        got = []
        err = copy_folder(src, os.path.join(d, "stick", TRANSFER, "Dateien", "Bilder"), got.append)
        assert err == 0 and sum(got) == 3072
        write_manifest(os.path.join(d, "stick"), [("Bilder", 3072)], ["Discord"])
        m = json.load(open(os.path.join(d, "stick", TRANSFER, "manifest.json"), encoding="utf-8"))
        assert m["ordner"][0]["pfad"] == os.path.join("Dateien", "Bilder") and m["programme"][0]["name"] == "Discord"
    assert round(usage_percent(50, 100, 25)) == 75
    assert human(1536) == "1,5 KB"
    print("TRANSFER-OK")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        selftest()
    else:
        gui()
