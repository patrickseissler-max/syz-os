#!/usr/bin/env python3
"""SyZOS-entfernen: loescht SyZ OS unter Windows von der Platte und gibt den Platz an C: zurueck.

Laeuft unter Windows (als .exe vom Stick, mit Admin-Rechten). Windows ist dabei entsperrt, BitLocker stoert nicht.
Angefasst werden nur Partitionen mit Linux-Typ auf festen Platten (nie USB-Sticks) und die Starteintraege von SyZ OS/Debian.
"""
import ctypes
import json
import os
import re
import subprocess
import sys

# GPT-Typen von Linux: Dateisystem, Swap, Home, Root x86-64
LINUX_TYPEN = {"0FC63DAF-8483-4772-8E79-3D69D8477DE4", "0657FD6D-A4AB-43C4-84E5-0933C84B4F4F",
               "933AC7E1-2EB4-4F13-B844-0E14E2AEF915", "4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709"}


def human(n):
    for unit in ("Byte", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if unit == "Byte" else "%.1f %s") % (n, unit)
        n /= 1024.0


# MBR-Typen von Linux: 0x83 Dateisystem, 0x82 Swap, 0x8E LVM
MBR_LINUX = {0x83, 0x82, 0x8E}


def linux_partitionen(partitionen, platten):
    """Nur Linux-Partitionen auf festen Platten (keine USB-Sticks), auf GPT- und MBR-Platten. Eingabe: Listen aus PowerShell (JSON)."""
    usb = {d["Number"] for d in platten if str(d.get("BusType", "")).lower() == "usb"}
    ergebnis = []
    for p in partitionen:
        if p["DiskNumber"] in usb:
            continue
        gpt = str(p.get("GptType") or "").strip("{}").upper()
        mbr = p.get("MbrType")
        if gpt in LINUX_TYPEN or (not gpt and isinstance(mbr, int) and mbr in MBR_LINUX):
            ergebnis.append(p)
    return ergebnis


def ist_mbr(platten, nummer):
    return any(d["Number"] == nummer and str(d.get("PartitionStyle", "")).upper() == "MBR" for d in platten)


def boot_partition(partitionen, platte):
    """Partition mit dem Windows-Startmanager (Systempartition), sonst die Windows-Partition selbst."""
    eigene = [p for p in partitionen if p["DiskNumber"] == platte]
    for p in eigene:
        if p.get("IsSystem"):
            return p
    for p in eigene:
        if p.get("IsBoot"):
            return p
    return None


def eigene_starteintraege(bcd_text):
    """Kennungen der Firmware-Eintraege von SyZ OS/Debian aus 'bcdedit /enum firmware'."""
    ergebnis = []
    for block in re.split(r"\r?\n\r?\n", bcd_text):
        m = re.search(r"^identifier\s+(\{[0-9a-fA-F-]+\})", block, re.M)
        d = re.search(r"^description\s+(.*)$", block, re.M)
        if m and d and re.match(r"(debian|syz|ubuntu)", d.group(1).strip().lower()):
            ergebnis.append(m.group(1))
    return ergebnis


def platz_dahinter(windows, nachbarn_weg):
    """Wie viel Platz liegt direkt hinter der Windows-Partition (nach dem Loeschen)? Teil der Pruefung."""
    ende = windows["Offset"] + windows["Size"]
    return any(abs(p["Offset"] - ende) < 16 * 1024 * 1024 for p in nachbarn_weg)


def vorgaenger(parts, weg):
    """Partitionen (nicht geloescht), die direkt vor einer geloeschten Linux-Partition liegen, auf derselben Platte.
    Sie bekommen den frei gewordenen Platz zurueck (bei einer Ein-Platten-Installation ist das C:)."""
    ergebnis = []
    for p in weg:
        for q in parts:
            if q["DiskNumber"] != p["DiskNumber"] or q["PartitionNumber"] == p["PartitionNumber"]:
                continue
            if any(q["DiskNumber"] == w["DiskNumber"] and q["PartitionNumber"] == w["PartitionNumber"] for w in weg):
                continue
            if abs((q["Offset"] + q["Size"]) - p["Offset"]) < 16 * 1024 * 1024 and q not in ergebnis:
                ergebnis.append(q)
    return ergebnis


def windows_platte(parts, weg):
    """Platte mit dem Windows-Start (bei zwei Platten nicht die, auf der Linux liegt)."""
    for p in parts or []:
        if p.get("IsSystem") or p.get("IsBoot"):
            return p["DiskNumber"]
    return weg[0]["DiskNumber"]


def ps(befehl):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", befehl], capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def ps_json(befehl):
    code, out = ps(befehl + " | ConvertTo-Json -Compress")
    out = out.strip()
    if not out:
        return []
    data = json.loads(out)
    return data if isinstance(data, list) else [data]


# Minimaler MBR-Startcode (440 Byte), startet die aktive Partition; Quelltext: mbr/aktiv.asm
MBR_CODE_HEX = "fa31c08ed0bc007c8ec08ed8fbbe007cbf0006b90001fcf3a5ea1e06000088167106bebe07b90400803c80740a83c610e2f6be8206eb29668b440866a37a068a167106be7206b442cd137211813efe7d55aa75098a167106ea007c0000be9906ac84c07409b40ebb0700cd10ebf2f4ebfd0010000100007c000000000000000000004b65696e6520616b7469766520506172746974696f6e0053746172746665686c6572000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"

SCHREIBEN_PS = r"""
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using Microsoft.Win32.SafeHandles;
public static class Roh {
  [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] static extern SafeFileHandle CreateFile(string n, uint a, uint s, IntPtr sa, uint c, uint f, IntPtr t);
  [DllImport("kernel32.dll", SetLastError=true)] static extern bool ReadFile(SafeFileHandle h, byte[] b, uint n, out uint r, IntPtr o);
  [DllImport("kernel32.dll", SetLastError=true)] static extern bool WriteFile(SafeFileHandle h, byte[] b, uint n, out uint w, IntPtr o);
  [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetFilePointerEx(SafeFileHandle h, long d, IntPtr np, uint m);
  public static string Mbr(int platte, byte[] code, int sektor) {
    var h = CreateFile("\\\\.\\PhysicalDrive" + platte, 0xC0000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
    if (h.IsInvalid) return "OEFFNEN-FEHLER " + Marshal.GetLastWin32Error();
    var b = new byte[sektor]; uint r;
    if (!ReadFile(h, b, (uint)sektor, out r, IntPtr.Zero) || r != sektor) return "LESEN-FEHLER";
    if (b[510] != 0x55 || b[511] != 0xAA) return "KEINE-MBR-PLATTE";
    Array.Copy(code, 0, b, 0, code.Length);
    SetFilePointerEx(h, 0, IntPtr.Zero, 0);
    uint w;
    if (!WriteFile(h, b, (uint)sektor, out w, IntPtr.Zero) || w != sektor) return "SCHREIBEN-FEHLER " + Marshal.GetLastWin32Error();
    h.Close(); return "OK";
  }
}
'@
"""


def mbr_schreiben(platte, sektorgroesse=512):
    """Windows-gerechten Startcode in den Startbereich der Platte schreiben (Partitionstabelle bleibt unveraendert)."""
    code = ",".join(str(int(MBR_CODE_HEX[i:i + 2], 16)) for i in range(0, len(MBR_CODE_HEX), 2))
    c, out = ps(SCHREIBEN_PS + "\n[Roh]::Mbr(%d, [byte[]](%s), %d)" % (platte, code, sektorgroesse))
    return out.strip().splitlines()[-1] if out.strip() else "KEINE-ANTWORT"


def lesen():
    platten = ps_json("Get-Disk | Select-Object Number,BusType,Size,PartitionStyle,LogicalSectorSize")
    parts = ps_json("Get-Partition | Select-Object DiskNumber,PartitionNumber,Size,Offset,DriveLetter,GptType,MbrType,IsActive,IsSystem,IsBoot")
    return platten, parts


def entfernen(weg, log, parts=None, platten=None, laufwerk="C", nur_platte=None):
    """Stellt den Start auf Windows, loescht die Partitionen und vergroessert das Laufwerk. Gibt eine Meldung zurueck.
    Reihenfolge mit Absicht: erst Windows-Start sicherstellen, dann loeschen (so bleibt der PC auch bei einem Abbruch startbar)."""
    plat = nur_platte if nur_platte is not None else windows_platte(parts, weg)
    mbr = ist_mbr(platten or [], plat)
    if mbr:
        bp = boot_partition(parts or [], plat)
        if not bp and nur_platte is not None:
            bp = next((p for p in (parts or []) if p["DiskNumber"] == plat and str(p.get("DriveLetter") or "") == laufwerk), None)
        if not bp:
            return "Die Windows-Startpartition wurde nicht gefunden. Es wurde nichts verändert."
        code, out = ps("Set-Partition -DiskNumber %d -PartitionNumber %d -IsActive $true" % (plat, bp["PartitionNumber"]))
        if code != 0:
            return "Die Windows-Partition ließ sich nicht als Startpartition markieren. Es wurde nichts verändert. " + out.strip()[:200]
        sek = next((d.get("LogicalSectorSize") or 512 for d in platten if d["Number"] == plat), 512)
        erg = mbr_schreiben(plat, int(sek))
        if erg != "OK":
            return "Der Windows-Startcode konnte nicht geschrieben werden (%s). Es wurde nichts verändert." % erg
        log("Windows-Start wiederhergestellt")
    elif nur_platte is None:
        code, bcd = ps("bcdedit /enum firmware")
        for kennung in eigene_starteintraege(bcd):
            ps("bcdedit /delete %s" % kennung)
            log("Starteintrag entfernt: " + kennung)
        ps('bcdedit /set "{fwbootmgr}" displayorder "{bootmgr}" /addfirst')
        ps("$l=(68..90|%{[char]$_}|?{-not (Test-Path ($_+':\\'))})[0]; mountvol ($l+':') /S; "
           "Remove-Item -Recurse -Force ($l+':\\EFI\\debian'),($l+':\\EFI\\syz') -ErrorAction SilentlyContinue; mountvol ($l+':') /D")
    for p in weg:
        code, out = ps("Remove-Partition -DiskNumber %d -PartitionNumber %d -Confirm:$false" % (p["DiskNumber"], p["PartitionNumber"]))
        if code != 0:
            return "Eine Partition liess sich nicht löschen: " + out.strip()[:300]
        log("Partition gelöscht: %d.%d (%s)" % (p["DiskNumber"], p["PartitionNumber"], human(p["Size"])))
    try:
        _, neue = lesen()
    except Exception:
        neue = []
    erweitert, nicht = [], []
    for q in vorgaenger(parts or [], weg):
        if not any(n["DiskNumber"] == q["DiskNumber"] and n["PartitionNumber"] == q["PartitionNumber"] for n in neue):
            continue
        d, n = q["DiskNumber"], q["PartitionNumber"]
        name = ("%s:" % q["DriveLetter"]) if q.get("DriveLetter") else "Partition %d auf Platte %d" % (n, d)
        code, out = ps("$m=Get-PartitionSupportedSize -DiskNumber %d -PartitionNumber %d; $c=(Get-Partition -DiskNumber %d -PartitionNumber %d).Size; "
                       "if ($m.SizeMax -gt $c + 64MB) { Resize-Partition -DiskNumber %d -PartitionNumber %d -Size $m.SizeMax; 'VERGROESSERT' } else { 'KEIN-PLATZ' }" % (d, n, d, n, d, n))
        (erweitert if "VERGROESSERT" in out else nicht).append(name)
        log("Platz zurückgegeben an %s" % name if "VERGROESSERT" in out else "Nicht vergrößert: %s" % name)
    if erweitert:
        return "SyZ OS ist entfernt und der Platz ging zurück an %s. Der PC startet ab jetzt nur noch Windows." % ", ".join(erweitert)
    return ("SyZ OS ist entfernt und der PC startet nur noch Windows. Der frei gewordene Platz liegt aber nicht direkt hinter einer Windows-Partition "
            "(z. B. wegen einer Wiederherstellungspartition oder weil die ganze Platte gelöscht wurde) und wurde deshalb nicht automatisch zugeordnet.")


def ist_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def gui():
    import tkinter as tk
    from tkinter import messagebox
    if os.name == "nt" and not ist_admin():
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join('"%s"' % a for a in sys.argv), None, 1)
        return
    root = tk.Tk()
    root.title("SyZ OS entfernen")
    root.geometry("560x420")
    platten, parts = lesen()
    weg = linux_partitionen(parts, platten)
    text = tk.Label(root, justify="left", wraplength=520, font=("Segoe UI", 11), anchor="w")
    text.pack(padx=20, pady=16, fill="x")
    box = tk.Text(root, height=9, font=("Consolas", 10))
    box.pack(padx=20, fill="both", expand=True)
    if not weg:
        text.config(text="Auf diesem PC wurde kein SyZ OS gefunden. Es wird nichts verändert.")
        tk.Button(root, text="Schließen", command=root.destroy).pack(pady=12)
        root.mainloop()
        return
    text.config(text="SyZ OS wird komplett von diesem PC entfernt. Alle Dateien in SyZ OS gehen dabei verloren. Windows und seine Dateien bleiben erhalten, und der frei werdende Platz wird C: zugeschlagen.\n\nDiese Partitionen werden gelöscht:")
    for p in weg:
        box.insert("end", "Platte %d, Partition %d  -  %s\n" % (p["DiskNumber"], p["PartitionNumber"], human(p["Size"])))
    box.config(state="disabled")

    def los():
        if not messagebox.askyesno("Sicher?", "Haben Sie alles aus SyZ OS gesichert, was Sie behalten wollen? Das Entfernen kann nicht rückgängig gemacht werden."):
            return
        knopf.config(state="disabled")
        box.config(state="normal")
        box.delete("1.0", "end")
        meldung = entfernen(weg, lambda t: (box.insert("end", t + "\n"), root.update()), parts, platten)
        box.insert("end", "\n" + meldung)
        box.config(state="disabled")
    knopf = tk.Button(root, text="SyZ OS jetzt entfernen", command=los, font=("Segoe UI", 11, "bold"))
    knopf.pack(pady=12)
    root.mainloop()


def selftest():
    platten = [{"Number": 0, "BusType": "NVMe"}, {"Number": 1, "BusType": "USB"}]
    parts = [{"DiskNumber": 0, "PartitionNumber": 3, "Size": 100 * 2**30, "Offset": 200 * 2**30, "GptType": "{0FC63DAF-8483-4772-8E79-3D69D8477DE4}"},
             {"DiskNumber": 0, "PartitionNumber": 2, "Size": 200 * 2**30, "Offset": 0, "GptType": "{EBD0A0A2-B9E5-4433-87C0-68B6B72699C7}"},
             {"DiskNumber": 1, "PartitionNumber": 1, "Size": 2**30, "Offset": 0, "GptType": "{0FC63DAF-8483-4772-8E79-3D69D8477DE4}"}]
    weg = linux_partitionen(parts, platten)
    assert [(p["DiskNumber"], p["PartitionNumber"]) for p in weg] == [(0, 3)], weg
    assert platz_dahinter(parts[1], weg)
    bcd = ("Firmware-Startmanager\n---\nidentifier {fwbootmgr}\n\nFirmwareanwendung (101fffff)\n---\nidentifier {aaaa-1111}\n"
           "description debian\n\nFirmwareanwendung (101fffff)\n---\nidentifier {bbbb-2222}\ndescription Windows Boot Manager\n")
    assert eigene_starteintraege(bcd) == ["{aaaa-1111}"], eigene_starteintraege(bcd)
    assert human(1536) == "1.5 KB"
    # Zwei Platten: Windows auf Platte 0, Spiele auf Platte 2, Linux hinter den Spielen
    zwei = [{"DiskNumber": 0, "PartitionNumber": 1, "Size": 100 * 2**20, "Offset": 2**20, "IsSystem": True, "GptType": "{C12A7328-F81F-11D2-BA4B-00A0C93EC93B}"},
            {"DiskNumber": 0, "PartitionNumber": 2, "Size": 200 * 2**30, "Offset": 101 * 2**20, "IsBoot": True, "DriveLetter": "C", "GptType": "{EBD0A0A2-B9E5-4433-87C0-68B6B72699C7}"},
            {"DiskNumber": 2, "PartitionNumber": 1, "Size": 300 * 2**30, "Offset": 2**20, "DriveLetter": "D", "GptType": "{EBD0A0A2-B9E5-4433-87C0-68B6B72699C7}"},
            {"DiskNumber": 2, "PartitionNumber": 2, "Size": 100 * 2**30, "Offset": 300 * 2**30 + 2**20, "GptType": "{0FC63DAF-8483-4772-8E79-3D69D8477DE4}"},
            {"DiskNumber": 2, "PartitionNumber": 3, "Size": 8 * 2**30, "Offset": 400 * 2**30 + 2**20, "GptType": "{0657FD6D-A4AB-43C4-84E5-0933C84B4F4F}"}]
    zplatten = [{"Number": 0, "BusType": "NVMe"}, {"Number": 2, "BusType": "SATA"}]
    zweg = linux_partitionen(zwei, zplatten)
    assert [(p["DiskNumber"], p["PartitionNumber"]) for p in zweg] == [(2, 2), (2, 3)], zweg
    assert [(q["DiskNumber"], q["PartitionNumber"]) for q in vorgaenger(zwei, zweg)] == [(2, 1)]
    assert windows_platte(zwei, zweg) == 0
    ein = vorgaenger(parts, weg)
    assert [(q["DiskNumber"], q["PartitionNumber"]) for q in ein] == [(0, 2)], ein
    print("ENTFERNEN-OK")
    return 0


def testlauf(platte, laufwerk):
    """Nur fuer den Windows-Test im CI: arbeitet ausschliesslich an der angegebenen (virtuellen) Platte."""
    platten, parts = lesen()
    weg = [p for p in linux_partitionen(parts, platten) if p["DiskNumber"] == platte]
    print("ZU LOESCHEN:", [(p["PartitionNumber"], p["Size"]) for p in weg])
    print("ERGEBNIS:", entfernen(weg, print, parts, platten, laufwerk, platte))
    return 0


if __name__ == "__main__":
    if "--test-platte" in sys.argv:
        i = sys.argv.index("--test-platte")
        sys.exit(testlauf(int(sys.argv[i + 1]), sys.argv[i + 3]))
    sys.exit(selftest() if "--selftest" in sys.argv else (gui() or 0))
