#!/usr/bin/env python3
"""SyZ Startauswahl: ist Windows auf dem PC, zeigt SyZ OS beim Einschalten 10 Sekunden eine Auswahl und startet danach das zuletzt benutzte System.
Ist nur SyZ OS da, startet es ohne Auswahl. Laeuft nach jedem Start im Hintergrund (stellt auch die Reihenfolge nach einem Windows-Update wieder her)."""
import os
import re
import subprocess
import sys

CFG = "/etc/default/grub.d/91-syz-dual.cfg"
GEWUENSCHT = ("GRUB_TIMEOUT_STYLE=menu\nGRUB_TIMEOUT=10\nGRUB_DEFAULT=saved\nGRUB_SAVEDEFAULT=true\n"
              "GRUB_DISABLE_OS_PROBER=false\nGRUB_DISABLE_RECOVERY=true\n")


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def windows_in(osprober_text):
    return any(re.search(r":Windows", z) or "Windows Boot Manager" in z for z in osprober_text.splitlines())


def boot_reihenfolge(efi_text):
    m = re.search(r"^BootOrder:\s*(\S+)", efi_text, re.M)
    return m.group(1).split(",") if m else []


def eintraege(efi_text):
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^Boot([0-9A-Fa-f]{4})\*?\s+(.*)$", efi_text, re.M)}


def neue_reihenfolge(efi_text):
    """Windows steht vorn, SyZ/Debian nicht: SyZ nach vorn (dann kommt die Auswahl). Sonst None."""
    reihe, namen = boot_reihenfolge(efi_text), eintraege(efi_text)
    eigene = [n for n in reihe if re.match(r"(debian|syz)", namen.get(n, "").lower())]
    if not reihe or not eigene:
        return None
    if "windows" in namen.get(reihe[0], "").lower():
        return [eigene[0]] + [n for n in reihe if n != eigene[0]]
    return None


def anwenden():
    win = windows_in(run("os-prober"))
    aktuell = open(CFG).read() if os.path.exists(CFG) else None
    if win and aktuell != GEWUENSCHT:
        os.makedirs(os.path.dirname(CFG), exist_ok=True)
        open(CFG, "w").write(GEWUENSCHT)
        run("update-grub")
        print("Startauswahl eingeschaltet")
    elif not win and aktuell is not None:
        os.remove(CFG)
        run("update-grub")
        print("Startauswahl ausgeschaltet")
    if win and os.path.exists("/sys/firmware/efi"):
        neu = neue_reihenfolge(run("efibootmgr"))
        if neu:
            run("efibootmgr", "-o", ",".join(neu))
            print("Startreihenfolge repariert")
    return 0


def selftest():
    assert windows_in("/dev/sda1:Windows 8:Windows:chain\n")
    assert windows_in("/dev/nvme0n1p1@/efi/Microsoft/Boot/bootmgfw.efi:Windows Boot Manager:Windows:efi\n")
    assert not windows_in("")
    efi = "BootCurrent: 0001\nBootOrder: 0000,0001\nBoot0000* Windows Boot Manager\tHD(1)\nBoot0001* debian\tHD(1)\n"
    assert neue_reihenfolge(efi) == ["0001", "0000"], neue_reihenfolge(efi)
    assert neue_reihenfolge(efi.replace("0000,0001", "0001,0000")) is None
    assert neue_reihenfolge("BootOrder: 0000\nBoot0000* Windows Boot Manager\n") is None
    print("STARTAUSWAHL-OK")
    return 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else anwenden())
