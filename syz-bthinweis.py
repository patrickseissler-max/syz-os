#!/usr/bin/env python3
"""Zeigt einmal einen Tipp, wenn nach dem Start ein Bluetooth-USB-Stick eingesteckt wird."""
import os
import subprocess
import sys
import time

TEXT = ("Bluetooth-Stick erkannt.\n\nFalls Ihr Gerät nicht gefunden wird, stecken Sie den Bluetooth-Stick in einen anderen "
        "Anschluss, am besten USB 2, oder entfernen Sie ihn mit einem Verlängerungskabel weiter weg vom Gerät, "
        "damit das Signal nicht gestört wird.")


def usb_adapter(basis="/sys/class/bluetooth"):
    try:
        namen = [n for n in os.listdir(basis) if n.startswith("hci") and ":" not in n]
    except OSError:
        return set()
    return {n for n in namen if "/usb" in os.path.realpath(os.path.join(basis, n))}


def gekoppelt():
    """MAC-Adressen aller gekoppelten Geraete (bluetoothctl)."""
    try:
        out = subprocess.run(["bluetoothctl", "devices", "Paired"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return {z.split()[1] for z in out.splitlines() if z.startswith("Device ") and len(z.split()) > 1}


def verbunden():
    """Adresse -> Name aller gerade verbundenen Geraete."""
    try:
        out = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    erg = {}
    for z in out.splitlines():
        teile = z.split(" ", 2)
        if len(teile) >= 2 and teile[0] == "Device":
            erg[teile[1]] = teile[2].strip() if len(teile) > 2 else teile[1]
    return erg


def kann_empfangen_aus(info):
    """True, wenn das Geraet Dateien annehmen kann (Handy, Computer, Tablet): Dateiuebertragung (OBEX) in den Diensten."""
    uuids = [z for z in info.splitlines() if z.strip().startswith("UUID:")]
    if any("00001105-" in z or "00001106-" in z for z in uuids):
        return True
    icon = ""
    for z in info.splitlines():
        if z.strip().startswith("Icon:"):
            icon = z.split(":", 1)[1].strip()
    return icon in ("phone", "computer", "tablet", "multimedia-player") and not uuids


def kann_empfangen(adr):
    """Fragt bis zu 10 Sekunden, bis die Dienste des Geraets bekannt sind, und entscheidet dann."""
    info = ""
    for _ in range(10):
        try:
            info = subprocess.run(["bluetoothctl", "info", adr], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        if "ServicesResolved: yes" in info:
            break
        time.sleep(1)
    return kann_empfangen_aus(info)


def neue(bekannt, jetzt):
    return sorted(jetzt - bekannt)


def selftest():
    assert neue({"hci0"}, {"hci0", "hci1"}) == ["hci1"]
    assert neue({"hci0"}, {"hci0"}) == []
    assert neue({"A"}, {"A", "B"}) == ["B"]
    assert neue(set(), {"X"}) == ["X"]
    handy = "Device AA\n\tIcon: phone\n\tUUID: Audio Source (0000110a-0000-1000-8000-00805f9b34fb)\n\tUUID: OBEX Object Push (00001105-0000-1000-8000-00805f9b34fb)\n"
    controller = "Device BB\n\tIcon: input-gaming\n\tUUID: Human Interface Device (00001124-0000-1000-8000-00805f9b34fb)\n"
    kopfhoerer = "Device CC\n\tIcon: audio-headset\n\tUUID: Audio Sink (0000110b-0000-1000-8000-00805f9b34fb)\n"
    assert kann_empfangen_aus(handy) and not kann_empfangen_aus(controller) and not kann_empfangen_aus(kopfhoerer)
    assert not kann_empfangen_aus("")
    assert "USB 2" in TEXT and "Verlängerungskabel" in TEXT
    print("BTHINWEIS-OK")


def main():
    bekannt = usb_adapter()
    gek = gekoppelt()
    verb = verbunden()
    while True:
        time.sleep(3)
        jetzt = usb_adapter()
        if neue(bekannt, jetzt):
            time.sleep(2)
            subprocess.run(["kdialog", "--title", "Bluetooth", "--msgbox", TEXT])
        bekannt = jetzt
        neu = gekoppelt()
        if neu is not None and gek is not None:
            for adr in neue(gek, neu):
                # nur bei Geraeten, die Dateien annehmen koennen (Handy, Tablet, Computer); nicht bei Controllern, Tastaturen, Kopfhoerern
                if kann_empfangen(adr):
                    subprocess.Popen(["dolphin", "--new-window", "bluetooth:/"])
                    break
        if neu is not None:
            gek = neu
        v = verbunden()
        if v is not None and verb is not None:
            for adr in neue(set(verb), set(v)):
                subprocess.Popen(["kdialog", "--title", "Bluetooth", "--passivepopup", "Verbunden: %s" % v[adr], "6"])
        if v is not None:
            verb = v


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
