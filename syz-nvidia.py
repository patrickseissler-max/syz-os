#!/usr/bin/python3
"""SyZ Nvidia: erkennt eine Nvidia-Grafikkarte und installiert den passenden Treiber.

Aufrufe:
  syz-nvidia --auto        (als Administrator) installiert den Treiber, wenn eine Nvidia-Karte da ist und er fehlt;
                           schreibt das Ergebnis nach /var/lib/syz/nvidia-meldung.txt
  syz-nvidia --login       beim Anmelden: fragt einmal, ob der Treiber installiert werden soll
  syz-nvidia --zurueck     (als Administrator) entfernt den Treiber von Nvidia, richtet den von Debian ein
  syz-nvidia --neu         (als Administrator) macht --zurueck rueckgaengig
  syz-nvidia --stand       zeigt, welcher Wechsel moeglich ist (fuer SyZ Update)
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
# Beim Wechsel auf den Treiber von Nvidia gehen dessen eigene Einstellungen verloren, darum hier vollstaendig
MODESET_TEXT_NEU = MODESET_TEXT + """blacklist nouveau
options nvidia NVreg_TemporaryFilePath=/var/tmp
options nvidia NVreg_EnableS0ixPowerManagement=1
options nvidia NVreg_PreserveVideoMemoryAllocations=1
"""
X11_CONF = "/etc/sddm.conf.d/zzz-syz-nvidia-x11.conf"
SPERRE = "/var/lib/syz/nvidia-debian-treiber"
# Paketquelle von Nvidia: nur fuer Karten ab GTX 16/RTX 20, fester Zweig
NV_ZWEIG = "595"
NV_URL = "https://developer.download.nvidia.com/compute/cuda/repos/debian13/x86_64"
NV_KEYDEB = "cuda-keyring_1.1-1_all.deb"
NV_KEYDEB_SHA256 = "d0d4ef986a44400f9db33c600ef33a985175e7cc63d805a10e1839c7a1e78f5f"
NV_KEY = "/usr/share/keyrings/syz-nvidia.gpg"
NV_QUELLE = "/etc/apt/sources.list.d/syz-nvidia.sources"
NV_QUELLE_TEXT = """Types: deb
URIs: %s/
Suites: /
Signed-By: %s
""" % (NV_URL, NV_KEY)
NV_PIN = "/etc/apt/preferences.d/syz-nvidia"
NV_PIN_TEXT = """Package: src:nvidia-graphics-drivers:any src:nvidia-kmod-open:any src:nvidia-modprobe src:nvidia-persistenced src:nvidia-settings src:nvidia-xconfig
Pin: version %s.*
Pin-Priority: 1000
""" % NV_ZWEIG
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


def wayland_einschalten(pfad=MODESET, initramfs=True, text=MODESET_TEXT):
    """Ohne modeset=1 startet der Schreibtisch (Wayland) mit dem Nvidia-Treiber nicht, man landet
    immer wieder im Anmeldefenster. True, wenn etwas geaendert wurde."""
    try:
        if open(pfad).read() == text:
            return False
    except OSError:
        pass
    with open(pfad, "w") as f:
        f.write(text)
    if initramfs:
        lauf(["update-initramfs", "-u", "-k", "all"])
    return True


def karten_ids(lspci_text):
    """Geraetenummern aller Nvidia-Bildschirmkarten, z. B. [0x2803]."""
    ids = []
    for zeile in lspci_text.splitlines():
        if hat_nvidia(zeile):
            ids += [int(x, 16) for x in re.findall(r"\[10de:([0-9a-f]{4})\]", zeile.lower())]
    return ids


def klasse(ids):
    """neu = GTX 16/RTX 20 und neuer, mittel = GTX 750 bis GTX 10/Titan V, alt = davor.
    Bei mehreren Karten zaehlt die aelteste, die noch einen Nvidia-Treiber hat."""
    brauchbar = [i for i in ids if i >= 0x1340]
    if not brauchbar:
        return "alt"
    return "mittel" if min(brauchbar) < 0x1E00 else "neu"


def version(paket):
    r = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}|${Version}", paket], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    status, _, v = r.stdout.partition("|")
    return v if r.returncode == 0 and status.startswith("ii") else ""


def apt(*args):
    return lauf(["apt-get", "-y", "-o", "DPkg::Lock::Timeout=300", "-o", "Dpkg::Options::=--force-confdef",
                 "-o", "Dpkg::Options::=--force-confold"] + list(args), stdin=subprocess.DEVNULL).returncode == 0


def neuester_kernel():
    """Der Kernel, der beim naechsten Start geladen wird."""
    ks = [n[len("vmlinuz-"):] for n in os.listdir("/boot") if n.startswith("vmlinuz-")]
    return max(ks, key=lambda k: [int(x) for x in re.findall(r"\d+", k)]) if ks else os.uname().release


def modul_version():
    """Version des Nvidia-Moduls fuer den naechsten Start, leer wenn es nicht gebaut wurde."""
    for name in ("nvidia", "nvidia-current"):
        r = subprocess.run(["modinfo", "-k", neuester_kernel(), "-F", "version", name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.split()[0]
    return ""


def grundpakete():
    pakete = ["dkms", "linux-image-amd64", "linux-headers-amd64", "firmware-misc-nonfree", "mokutil"]
    kopf = "linux-headers-" + os.uname().release
    if subprocess.run(["apt-cache", "show", kopf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        pakete.append(kopf)
    return pakete


def treiberpakete():
    fremd = subprocess.run(["dpkg", "--print-foreign-architectures"], stdout=subprocess.PIPE, text=True).stdout.split()
    return ["nvidia-driver"] + (["nvidia-driver-libs:i386"] if "i386" in fremd else [])


def nvidia_quelle_an():
    """Nvidias eigene Paketquelle eintragen, nur fuer den Treiber und nur fuer einen festen Zweig."""
    import hashlib
    import tempfile
    import urllib.request
    try:
        daten = urllib.request.urlopen(NV_URL + "/" + NV_KEYDEB, timeout=60).read()
        if hashlib.sha256(daten).hexdigest() != NV_KEYDEB_SHA256:
            log("Schluesselpaket von Nvidia hat eine andere Pruefsumme")
            return False
        with tempfile.TemporaryDirectory() as d:
            with open(d + "/k.deb", "wb") as f:
                f.write(daten)
            if lauf(["dpkg-deb", "-x", d + "/k.deb", d + "/k"]).returncode != 0:
                return False
            with open(d + "/k/usr/share/keyrings/cuda-archive-keyring.gpg", "rb") as f:
                schluessel = f.read()
        for pfad, inhalt in ((NV_KEY, schluessel), (NV_PIN, NV_PIN_TEXT.encode()), (NV_QUELLE, NV_QUELLE_TEXT.encode())):
            with open(pfad, "wb") as f:
                f.write(inhalt)
            os.chmod(pfad, 0o644)
    except OSError as e:
        log("Nvidia-Paketquelle: %s" % e)
        return False
    return True


def nvidia_quelle_aus():
    for pfad in (NV_QUELLE, NV_PIN):
        if os.path.exists(pfad):
            os.remove(pfad)


def x11_als_standard(an):
    """Treiber 550 flackert unter Wayland (Steam). Mit ihm wird automatisch die X11-Sitzung gestartet."""
    if an and os.path.exists("/usr/share/xsessions/plasmax11.desktop"):
        os.makedirs(os.path.dirname(X11_CONF), exist_ok=True)
        with open(X11_CONF, "w") as f:
            f.write("[Autologin]\nSession=plasmax11\n")
    elif os.path.exists(X11_CONF):
        os.remove(X11_CONF)


def debian_treiber():
    """Treiber 550 von Debian einrichten. Gibt den Fehlertext zurueck, leer wenn alles geklappt hat."""
    if not sources_haben_nonfree(quellen_texte()):
        with open("/etc/apt/sources.list.d/syz-nonfree.sources", "w") as f:
            f.write(NONFREE)
    if not apt("update"):
        return "Die Paketlisten konnten nicht geladen werden. Bitte die Internetverbindung prüfen und das Update noch einmal starten."
    if not apt("install", "nvidia-detect"):
        return "Das Erkennungsprogramm ließ sich nicht installieren."
    if empfohlenes_paket(lauf(["nvidia-detect"]).stdout) != "nvidia-driver":
        return "Für diese Karte gibt es keinen passenden Nvidia-Treiber. Sie läuft weiter mit dem freien Treiber."
    if not apt("install", *(grundpakete() + treiberpakete())) or not modul_version():
        return "Der Treiber ließ sich nicht einrichten."
    x11_als_standard(True)
    return ""


def neuer_treiber():
    """Treiber direkt von Nvidia einrichten. True, wenn er fuer den naechsten Start bereit ist."""
    if not sources_haben_nonfree(quellen_texte()):
        with open("/etc/apt/sources.list.d/syz-nonfree.sources", "w") as f:
            f.write(NONFREE)
    # Erst alles herunterladen: bricht das Internet ab, bleibt der Computer unveraendert
    alle = None
    if nvidia_quelle_an() and apt("update"):
        alle = grundpakete() + treiberpakete() + ["nvidia-kernel-open-dkms"]
        if not apt("install", "--download-only", *alle):
            alle = None
    if alle is None:
        nvidia_quelle_aus()
        apt("update")
        return False
    if apt("install", *alle) and version("nvidia-driver").startswith(NV_ZWEIG + ".") and modul_version().startswith(NV_ZWEIG + "."):
        # Reste vom alten Treiber (nur Einstellungen) koennten das Laden stoeren
        r = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}|${binary:Package}\n"], stdout=subprocess.PIPE, text=True)
        reste = [z.split("|")[1] for z in r.stdout.splitlines() if z.startswith("rc") and "nvidia" in z]
        if reste:
            lauf(["dpkg", "--purge"] + reste)
        x11_als_standard(False)
        return True
    return False


def zweig_pakete():
    """Alle Pakete, die aus dem Treiberzweig von Nvidia stammen."""
    r = subprocess.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}|${binary:Package}|${Version}\n"], stdout=subprocess.PIPE, text=True)
    return [z.split("|")[1] for z in r.stdout.splitlines() if re.match(r"^i.*\|%s\.[^|]*$" % NV_ZWEIG, z)]


def flatpak_teile(treiber):
    """Programme aus dem Store (Steam) brauchen den Treiber noch einmal in genau derselben Version."""
    name = re.sub(r"[-+~].*", "", treiber.split(":")[-1]).replace(".", "-")
    return ["org.freedesktop.Platform.%s.nvidia-%s" % (g, name) for g in ("GL", "GL32")] if name else []


def flatpak_abgleichen():
    """Den Treiberteil fuer Store-Programme holen. Gibt eine Meldung zurueck, leer wenn nichts zu tun war."""
    def da(art):
        try:
            return subprocess.run(["flatpak", "list", "--system", art, "--columns=application"], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True).stdout.split()
        except OSError:
            return []
    if not da("--app"):
        return ""
    vorhanden = da("--runtime")
    fehlt = [t for t in flatpak_teile(version("nvidia-driver")) if t not in vorhanden]
    if not fehlt:
        return ""
    ok = [lauf(["flatpak", "install", "-y", "--noninteractive", "--system", "flathub", t + "//1.4"],
               stdin=subprocess.DEVNULL).returncode == 0 for t in fehlt]
    if all(ok):
        return "Der passende Treiber-Teil für Steam und Spiele wurde geladen."
    return "Der Treiber-Teil für Steam konnte nicht geladen werden. Bitte SyZ Update später noch einmal starten."


def modul_einstellungen():
    return MODESET_TEXT_NEU if version("nvidia-driver").startswith(NV_ZWEIG + ".") else MODESET_TEXT


def zurueck():
    """Den Treiber von Nvidia entfernen und den bewaehrten von Debian einrichten."""
    if os.geteuid() != 0:
        print("Bitte so aufrufen: sudo syz-nvidia --zurueck")
        return 2
    log("=== Zurueck zum Debian-Treiber ===")
    lauf(["dpkg", "--configure", "-a"], stdin=subprocess.DEVNULL)
    nvidia_quelle_aus()
    weg = zweig_pakete()
    if weg:
        apt("purge", *weg)
    # Merken, damit das naechste Update den neuen Treiber nicht wieder einspielt
    os.makedirs(os.path.dirname(SPERRE), exist_ok=True)
    open(SPERRE, "w").close()
    fehler = debian_treiber()
    wayland_einschalten()
    lauf(["update-initramfs", "-u", "-k", "all"])
    text = fehler
    if not fehler:
        steam = flatpak_abgleichen()
        text = "Der vorherige Nvidia-Treiber ist wieder eingerichtet. Bitte den Computer jetzt neu starten." + ("\n" + steam if steam else "") + secure_boot_text()
    melden(text)
    print(text)
    return 1 if fehler else 0


def secure_boot_text():
    if not secure_boot_an():
        return ""
    schluessel = "/var/lib/dkms/mok.pub"
    if os.path.exists(schluessel):
        t = subprocess.run(["mokutil", "--test-key", schluessel], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if "already enrolled" in t.stdout:
            return ""
        pw = "".join(secrets.choice("23456789") for _ in range(8))
        if subprocess.run(["mokutil", "--import", schluessel], input="%s\n%s\n" % (pw, pw), text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT).returncode == 0:
            return ("\n\nSecure Boot ist an. Beim Neustart erscheint ein blauer Bildschirm (MOK-Verwaltung):\n"
                    "1. Taste drücken, dann „Enroll MOK“ wählen\n2. „Continue“ und „Yes“\n3. Passwort eingeben: %s\n4. „Reboot“\n"
                    "Ohne diesen Schritt lädt der Treiber nicht." % pw)
    return "\n\nSecure Boot ist an, der Schlüssel konnte nicht vorbereitet werden. Am einfachsten Secure Boot im BIOS ausschalten, dann lädt der Treiber."


def neu():
    """Nach --zurueck doch wieder den neuen Treiber einrichten."""
    if os.geteuid() == 0 and os.path.exists(SPERRE):
        os.remove(SPERRE)
    return auto()


def stand():
    """Fuer SyZ Update: welcher Wechsel moeglich ist (zurueck, neu oder nichts)."""
    if klasse(karten_ids(aktuelle_lspci())) == "neu" and not im_live_system():
        if os.path.exists(SPERRE):
            print("neu")
        elif version("nvidia-driver").startswith(NV_ZWEIG + "."):
            print("zurueck")
    return 0


def auto():
    if os.geteuid() != 0:
        return 2
    ids = karten_ids(aktuelle_lspci())
    if not ids:
        return 0  # keine Nvidia-Karte: nichts zu tun, keine Meldung
    if im_live_system():
        melden("Nvidia-Karte erkannt. Im Live-System vom Stick wird kein Treiber installiert (das geht erst nach der Installation).")
        return 0
    art = klasse(ids)
    if art == "alt":
        return 0  # dafuer gibt es keinen Nvidia-Treiber mehr, der freie Treiber laeuft schon
    if art == "neu" and os.path.exists(SPERRE):
        art = "mittel"
    da = version("nvidia-driver")
    if da and (art == "mittel" or da.startswith(NV_ZWEIG + ".")) and modul_version():
        if art == "mittel":
            x11_als_standard(True)
        texte = []
        if wayland_einschalten(text=modul_einstellungen()):  # Treiber ist schon da, nur die Einstellung fehlte
            texte.append("Die Einstellung für den Nvidia-Treiber wurde ergänzt.")
        steam = flatpak_abgleichen()
        if steam:
            texte.append(steam)
        if texte:
            melden("\n".join(texte) + "\nBitte den Computer neu starten.")
        return 0
    log("=== SyZ Nvidia: %s, Klasse %s ===" % (", ".join("%04x" % i for i in ids), art))
    lauf(["dpkg", "--configure", "-a"], stdin=subprocess.DEVNULL)
    if art == "neu" and neuer_treiber():
        fertig = "Der neue Nvidia-Treiber (%s) ist eingerichtet. Bitte den Computer jetzt neu starten." % version("nvidia-driver")
    elif art == "neu" and da and version("nvidia-driver") == da and not zweig_pakete():
        melden("Der neue Nvidia-Treiber konnte nicht geladen werden. Es wurde nichts verändert, der bisherige Treiber läuft weiter. Protokoll: %s" % LOG)
        return 1
    else:
        if zweig_pakete():
            return zurueck()
        nvidia_quelle_aus()
        fehler = debian_treiber()
        if fehler:
            melden("Nvidia-Karte erkannt. %s Protokoll: %s" % (fehler, LOG))
            return 1
        fertig = "Der Nvidia-Treiber (%s) ist eingerichtet. Bitte den Computer jetzt neu starten." % version("nvidia-driver")
    if not wayland_einschalten(text=modul_einstellungen()):
        lauf(["update-initramfs", "-u", "-k", "all"])
    steam = flatpak_abgleichen()
    melden(fertig + ("\n" + steam if steam else "") + secure_boot_text())
    return 0


def login():
    """Beim Anmelden einmal fragen (nur Installation, nur Nvidia, nur wenn der Treiber fehlt)."""
    ids = karten_ids(aktuelle_lspci())
    if im_live_system() or not ids or klasse(ids) == "alt":
        return 0
    if os.path.exists("/proc/driver/nvidia/version") or os.path.exists(GEFRAGT):
        return 0
    if installiert("nvidia-driver"):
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
    assert karten_ids(lspci_nv) == [0x2803] and karten_ids(lspci_amd) == []
    for nummer, art in ((0x2803, "neu"), (0x1E04, "neu"), (0x2182, "neu"), (0x1F82, "neu"), (0x2C02, "neu"),
                        (0x1B80, "mittel"), (0x1C03, "mittel"), (0x13C2, "mittel"), (0x1380, "mittel"), (0x1D81, "mittel"),
                        (0x1180, "alt"), (0x1287, "alt"), (0x0DC4, "alt")):
        assert klasse([nummer]) == art, hex(nummer)
    assert klasse([0x2803, 0x1B80]) == "mittel" and klasse([0x2803, 0x1180]) == "neu"
    assert flatpak_teile("595.112.13-1") == ["org.freedesktop.Platform.GL.nvidia-595-112-13", "org.freedesktop.Platform.GL32.nvidia-595-112-13"]
    assert flatpak_teile("550.163.01-2")[0].endswith("nvidia-550-163-01") and flatpak_teile("") == []
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        ziel = os.path.join(d, "x.conf")
        assert wayland_einschalten(ziel, False) and not wayland_einschalten(ziel, False)
        assert open(ziel).read() == MODESET_TEXT
    print("NVIDIA-OK")
    return 0


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit({"--auto": auto, "--login": login, "--zurueck": zurueck, "--neu": neu, "--stand": stand, "--selftest": selftest}.get(a, lambda: 2)())
