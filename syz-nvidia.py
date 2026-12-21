#!/usr/bin/python3
"""SyZ Nvidia: erkennt eine Nvidia-Grafikkarte und installiert den passenden Treiber.

Aufrufe:
  syz-nvidia --auto        (als Administrator) installiert den Treiber, wenn eine Nvidia-Karte da ist und er fehlt;
                           schreibt das Ergebnis nach /var/lib/syz/nvidia-meldung.txt
  syz-nvidia --login       beim Anmelden: fragt einmal, ob der Treiber installiert werden soll
  syz-nvidia --selftest    Pruefung ohne Hardware
"""
import os
import re
import secrets
import subprocess
import sys

MELDUNG = "/var/lib/syz/nvidia-meldung.txt"
LOG = "/var/log/syz-nvidia.log"
GEFRAGT = os.path.expanduser("~/.local/share/syz/nvidia-gefragt")
NVIDIA_ID = "10de"
# Das Paket, das nvidia-detect empfiehlt, muss so aussehen (nichts anderes wird installiert)
PAKET_MUSTER = re.compile(r"^nvidia(-[a-z0-9]+)*-driver$")
MODESET = "/etc/modprobe.d/zz-syz-nvidia.conf"
MODESET_TEXT = "options nvidia-drm modeset=1\n"
NONFREE = """Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main contrib non-free non-free-firmware

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main contrib non-free non-free-firmware
"""


def log(text):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
    except OSError:
        pass


def lauf(cmd, **kw):
    kw.setdefault("env", dict(os.environ, DEBIAN_FRONTEND="noninteractive", LC_ALL="C"))
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    log("$ %s\n%s" % (" ".join(cmd), r.stdout[-4000:]))
    return r


def hat_nvidia(lspci_text):
    """True, wenn eine Bildschirmkarte von Nvidia in der lspci-Ausgabe (-nn) steht."""
    for zeile in lspci_text.splitlines():
        z = zeile.lower()
        if ("vga compatible" in z or "3d controller" in z or "display controller" in z) and "[%s:" % NVIDIA_ID in z:
            return True
    return False


def empfohlenes_paket(detect_text):
    """Aus der Ausgabe von nvidia-detect das empfohlene Treiberpaket lesen, sonst None."""
    kandidat = None
    for zeile in detect_text.splitlines():
        for wort in re.findall(r"[a-z0-9][a-z0-9-]+", zeile.lower()):
            if PAKET_MUSTER.match(wort):
                kandidat = wort
    return kandidat


def sources_haben_nonfree(texte):
    # "non-free" als eigenes Wort; "non-free-firmware" zaehlt NICHT
    for t in texte:
        for zeile in t.splitlines():
            if zeile.lstrip().startswith("#"):
                continue
            if re.search(r"(?<![\w-])non-free(?![\w-])", zeile):
                return True
    return False


def secure_boot_an():
    try:
        r = subprocess.run(["mokutil", "--sb-state"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except OSError:
        return os.path.isdir("/sys/firmware/efi") and _sb_aus_efivars()
    return "enabled" in r.stdout.lower()


def _sb_aus_efivars():
    """Ohne mokutil: Secure-Boot-Schalter direkt aus den EFI-Variablen lesen."""
    try:
        import glob
        for pfad in glob.glob("/sys/firmware/efi/efivars/SecureBoot-*"):
            return open(pfad, "rb").read()[-1:] == b"\x01"
    except OSError:
        pass
    return False


def installiert(paket):
    return subprocess.run(["dpkg", "-s", paket], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def aktuelle_lspci():
    try:
        return subprocess.run(["lspci", "-nn"], stdout=subprocess.PIPE, text=True).stdout
    except OSError:
        return ""


def im_live_system():
    try:
        return "boot=live" in open("/proc/cmdline").read()
    except OSError:
        return False


def melden(text):
    os.makedirs(os.path.dirname(MELDUNG), exist_ok=True)
    with open(MELDUNG, "w", encoding="utf-8") as f:
        f.write(text.strip() + "\n")
    os.chmod(MELDUNG, 0o644)


def quellen_texte():
    texte = []
    for pfad in ["/etc/apt/sources.list"] + ["/etc/apt/sources.list.d/" + n for n in os.listdir("/etc/apt/sources.list.d")]:
        try:
            texte.append(open(pfad, encoding="utf-8", errors="ignore").read())
        except OSError:
            pass
    return texte


def wayland_einschalten(pfad=MODESET, initramfs=True):
    """Ohne modeset=1 startet der Schreibtisch (Wayland) mit dem Nvidia-Treiber nicht, man landet
    immer wieder im Anmeldefenster. True, wenn etwas geaendert wurde."""
    try:
        if open(pfad).read() == MODESET_TEXT:
            return False
    except OSError:
        pass
    with open(pfad, "w") as f:
        f.write(MODESET_TEXT)
    if initramfs:
        lauf(["update-initramfs", "-u", "-k", "all"])
    return True


def auto():
    if os.geteuid() != 0:
        return 2
    if not hat_nvidia(aktuelle_lspci()):
        return 0  # keine Nvidia-Karte: nichts zu tun, keine Meldung
    if im_live_system():
        melden("Nvidia-Karte erkannt. Im Live-System vom Stick wird kein Treiber installiert (das geht erst nach der Installation).")
        return 0
    if os.path.exists("/proc/driver/nvidia/version") or any(installiert(p) for p in ("nvidia-driver", "nvidia-tesla-470-driver", "nvidia-legacy-390xx-driver")):
        if wayland_einschalten():  # Treiber ist schon da, nur die Einstellung fehlte
            melden("Die Einstellung für den Nvidia-Treiber wurde ergänzt. Bitte den Computer neu starten.")
        return 0
    log("=== SyZ Nvidia ===")
    if not sources_haben_nonfree(quellen_texte()):
        with open("/etc/apt/sources.list.d/syz-nonfree.sources", "w") as f:
            f.write(NONFREE)
    if lauf(["apt-get", "update"]).returncode != 0:
        melden("Nvidia-Karte erkannt, aber die Paketlisten konnten nicht geladen werden. Bitte die Internetverbindung prüfen und das Update noch einmal starten. (Protokoll: %s)" % LOG)
        return 1
    if lauf(["apt-get", "install", "-y", "nvidia-detect"]).returncode != 0:
        melden("Nvidia-Karte erkannt, aber das Erkennungsprogramm ließ sich nicht installieren. Protokoll: %s" % LOG)
        return 1
    paket = empfohlenes_paket(lauf(["nvidia-detect"]).stdout)
    if not paket:
        melden("Nvidia-Karte erkannt, aber es gibt dafür keinen passenden Treiber in SyZ OS. Die Karte läuft weiter mit dem freien Treiber (nouveau).")
        return 0
    liste = ["dkms", "linux-headers-amd64", paket, "firmware-misc-nonfree", "mokutil"]
    if subprocess.run(["dpkg", "--print-foreign-architectures"], stdout=subprocess.PIPE, text=True).stdout.split().count("i386"):
        liste.append("nvidia-driver-libs:i386" if paket == "nvidia-driver" else "")
    liste = [p for p in liste if p]
    if lauf(["apt-get", "install", "-y"] + liste).returncode != 0:
        melden("Der Nvidia-Treiber (%s) ließ sich nicht installieren. Der Computer läuft unverändert weiter. Protokoll: %s" % (paket, LOG))
        return 1
    wayland_einschalten()
    text = "Nvidia-Treiber (%s) installiert. Bitte den Computer neu starten." % paket
    if secure_boot_an():
        pw = "".join(secrets.choice("23456789") for _ in range(8))
        schluessel = "/var/lib/dkms/mok.pub"
        ok = os.path.exists(schluessel) and subprocess.run(
            ["mokutil", "--import", schluessel], input="%s\n%s\n" % (pw, pw), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode == 0
        if ok:
            text += ("\n\nSecure Boot ist an. Beim Neustart erscheint ein blauer Bildschirm (MOK-Verwaltung):\n"
                     "1. Taste drücken, dann „Enroll MOK“ wählen\n2. „Continue“ und „Yes“\n3. Passwort eingeben: %s\n4. „Reboot“\n"
                     "Ohne diesen Schritt lädt der Treiber nicht." % pw)
        else:
            text += "\n\nSecure Boot ist an, der Schlüssel konnte nicht vorbereitet werden. Am einfachsten Secure Boot im BIOS ausschalten, dann lädt der Treiber."
    melden(text)
    return 0


def login():
    """Beim Anmelden einmal fragen (nur Installation, nur Nvidia, nur wenn der Treiber fehlt)."""
    if im_live_system() or not hat_nvidia(aktuelle_lspci()):
        return 0
    if os.path.exists("/proc/driver/nvidia/version") or os.path.exists(GEFRAGT):
        return 0
    if any(installiert(p) for p in ("nvidia-driver", "nvidia-tesla-470-driver", "nvidia-legacy-390xx-driver")):
        return 0
    os.makedirs(os.path.dirname(GEFRAGT), exist_ok=True)
    open(GEFRAGT, "w").close()
    frage = ("Eine Nvidia-Grafikkarte wurde erkannt.\n\nDer passende Treiber ist noch nicht installiert, "
             "dadurch gehen viele Nvidia-Funktionen nicht.\n\nJetzt installieren? Dafür wird Internet gebraucht, es dauert einige Minuten.")
    if subprocess.run(["kdialog", "--title", "SyZ Nvidia", "--yesno", frage]).returncode != 0:
        return 0
    r = subprocess.run(["pkexec", "/usr/local/sbin/syz-nvidia", "--auto"])
    try:
        text = open(MELDUNG, encoding="utf-8").read()
    except OSError:
        text = "Das hat nicht geklappt." if r.returncode else "Fertig."
    subprocess.run(["kdialog", "--title", "SyZ Nvidia", "--msgbox", text])
    return 0


def selftest():
    lspci_nv = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation AD106 [GeForce RTX 4060 Ti] [10de:2803] (rev a1)"
    lspci_amd = "03:00.0 VGA compatible controller [0300]: Advanced Micro Devices, Inc. [AMD/ATI] Navi 32 [1002:747e]\n00:1f.3 Audio device [0403]: NVIDIA [10de:228b]"
    assert hat_nvidia(lspci_nv) and not hat_nvidia(lspci_amd) and not hat_nvidia("")
    assert empfohlenes_paket("Detected NVIDIA GPUs:\n01:00.0 ...\nChecking card:  NVIDIA AD106\nYour card is supported by the default drivers.\nIt is recommended to install the\n    nvidia-driver package.") == "nvidia-driver"
    assert empfohlenes_paket("Uh oh. Your card is only supported by the 390 legacy drivers series.\nIt is recommended to install the\n    nvidia-legacy-390xx-driver package.") == "nvidia-legacy-390xx-driver"
    assert empfohlenes_paket("Your card is not supported. Install rm-rf-driver;") is None
    assert empfohlenes_paket("") is None
    assert not sources_haben_nonfree(["Components: main"]) and not sources_haben_nonfree(["Components: main non-free-firmware"])
    assert sources_haben_nonfree(["Components: main contrib non-free non-free-firmware"]) and sources_haben_nonfree(["deb http://x trixie main non-free"])
    assert not sources_haben_nonfree(["# deb http://x trixie main non-free"])
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        ziel = os.path.join(d, "x.conf")
        assert wayland_einschalten(ziel, False) and not wayland_einschalten(ziel, False)
        assert open(ziel).read() == MODESET_TEXT
    print("NVIDIA-OK")
    return 0


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit({"--auto": auto, "--login": login, "--selftest": selftest}.get(a, lambda: 2)())
