#!/usr/bin/env python3
"""SyZ Geraete: meldet neue USB- und Bluetooth-Geraete rechts unten und sagt, ob sie laufen."""
import os
import subprocess
import sys
import threading
import time

SKIP_CLASSES = {9}               # USB-Hubs melden wir nicht
START_PAUSE = 25                 # Geraete, die schon beim Anmelden da sind, bleiben still


def parse_events(lines):
    """Zerlegt die Ausgabe von 'udevadm monitor --property' in einzelne Ereignisse (Woerterbuecher)."""
    ev = {}
    for raw in lines:
        line = raw.rstrip("\n")
        if not line.strip():
            if ev.get("ACTION"):
                yield ev
            ev = {}
            continue
        if "=" in line and not line.startswith("UDEV") and not line.startswith("KERNEL"):
            key, _, val = line.partition("=")
            ev[key.strip()] = val.strip()
    if ev.get("ACTION"):
        yield ev


def device_name(ev):
    vendor = (ev.get("ID_VENDOR_FROM_DATABASE") or ev.get("ID_VENDOR") or "").replace("_", " ").strip()
    model = (ev.get("ID_MODEL_FROM_DATABASE") or ev.get("ID_MODEL") or ev.get("NAME", "").strip('"')).replace("_", " ").strip()
    if vendor and model and not model.lower().startswith(vendor.lower()):
        return vendor + " " + model
    return model or vendor or "Neues Gerät"


def worth_reporting(ev):
    if ev.get("ACTION") != "add":
        return False
    sub = ev.get("SUBSYSTEM", "")
    if sub == "usb" and ev.get("DEVTYPE") == "usb_device":
        try:
            klasse = int(ev.get("TYPE", "0/0/0").split("/")[0])
        except ValueError:
            klasse = 0
        return klasse not in SKIP_CLASSES
    if sub == "bluetooth" and ev.get("DEVTYPE") == "link":
        return True
    return False


def has_driver(devpath):
    """Wahr, wenn mindestens eine Schnittstelle des Geraets einen Treiber hat."""
    base = "/sys" + devpath
    try:
        for name in os.listdir(base):
            drv = os.path.join(base, name, "driver")
            if ":" in name and os.path.islink(drv):
                return True
        return os.path.islink(os.path.join(base, "driver"))
    except OSError:
        return False


def popup(text, secs=6):
    subprocess.run(["kdialog", "--title", "SyZ OS", "--passivepopup", text, str(secs)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def handle(ev):
    name = device_name(ev)
    popup("%s erkannt und wird eingerichtet" % name, 4)
    subprocess.run(["udevadm", "settle", "--timeout=10"], check=False)
    time.sleep(2)
    if ev.get("SUBSYSTEM") == "bluetooth" or has_driver(ev.get("DEVPATH", "")):
        popup("%s ist einsatzbereit" % name, 5)
    else:
        popup("%s wird von SyZ OS leider nicht unterstützt" % name, 8)


def main():
    start = time.time()
    proc = subprocess.Popen(["udevadm", "monitor", "--udev", "--property", "-s", "usb", "-s", "bluetooth"],
                            stdout=subprocess.PIPE, text=True, bufsize=1)
    for ev in parse_events(proc.stdout):
        if time.time() - start < START_PAUSE or not worth_reporting(ev):
            continue
        threading.Thread(target=handle, args=(ev,), daemon=True).start()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sample = ["KERNEL[1.2] add      /devices/pci0000:00/usb1/1-2 (usb)", "ACTION=add", "DEVPATH=/devices/pci0000:00/usb1/1-2",
                  "SUBSYSTEM=usb", "DEVTYPE=usb_device", "ID_VENDOR_FROM_DATABASE=Logitech, Inc.", "ID_MODEL_FROM_DATABASE=G502 Mouse",
                  "TYPE=0/0/0", "", "ACTION=add", "SUBSYSTEM=usb", "DEVTYPE=usb_device", "TYPE=9/0/1", "ID_MODEL=Hub", ""]
        evs = list(parse_events(sample))
        assert len(evs) == 2 and device_name(evs[0]) == "Logitech, Inc. G502 Mouse", (evs, device_name(evs[0]))
        assert worth_reporting(evs[0]) and not worth_reporting(evs[1])
        print("GERAETE-TEST-OK")
        sys.exit(0)
    main()
