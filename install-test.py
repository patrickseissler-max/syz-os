#!/usr/bin/env python3
"""Prueft das ISO in virtuellen PCs: Installation ohne Internet, Start von der Festplatte, Ton, Store.

Aufruf: install-test.py <iso> <ausgabeordner> <bios|uefi|live>
  bios  BIOS, Installation ohne Passwort, danach Start von Festplatte und langer Leerlauf
  uefi  UEFI, Installation mit Passwort, danach Start von Festplatte
  live  Stick-Betrieb mit Internet: Ton, Store, Epic
"""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

ISO, OUT, MODE = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3]
WORK = "/tmp/syz-test-" + MODE
os.makedirs(OUT, exist_ok=True)
os.makedirs(WORK, exist_ok=True)
CMDLINE = ("boot=live components quiet splash locales=de_DE.UTF-8 keyboard-layouts=de "
           "timezone=Europe/Berlin utc=no noeject noprompt loglevel=3 hostname=syz-os "
           "username=syz user-fullname=SyZ systemd.debug_shell=ttyS0")
PASSWORD = "geheim12"
results = []
BOOT_ISO = [ISO]


def log(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    log("PRUEFUNG", "OK    " if ok else "FEHLER", name, detail)
    return bool(ok)


def run(*command, **extra):
    return subprocess.run(command, check=True, **extra)


class Abort(Exception):
    pass


class VM:
    def __init__(self, name, disk=None, cdrom=False, kernel=False, network=False, uefi=False, extra=(), memory=6144):
        self.name, self.count, self.shots = name, 0, 0
        qmp, serial = "%s/%s.qmp" % (WORK, name), "%s/%s.serial" % (WORK, name)
        command = ["qemu-system-x86_64", "-accel", "kvm", "-accel", "tcg", "-cpu", "max", "-m", str(memory),
                   "-smp", "4", "-vga", "none", "-device", "virtio-vga", "-display", "none",
                   "-device", "qemu-xhci,id=usb", "-device", "usb-tablet",
                   "-qmp", "unix:%s,server,nowait" % qmp, "-serial", "unix:%s,server,nowait" % serial]
        command += ["-nic", "user,model=virtio-net-pci"] if network else ["-nic", "none"]
        if uefi:
            variables = WORK + "/uefi-vars.fd"
            if not os.path.exists(variables):
                run("cp", "/usr/share/OVMF/OVMF_VARS_4M.fd", variables)
            command += ["-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                        "-drive", "if=pflash,format=raw,file=" + variables]
        if disk:
            command += ["-drive", "if=none,id=hd,format=qcow2,file=" + disk,
                        "-device", "ide-hd,drive=hd,rotation_rate=7200,bootindex=%d" % (2 if cdrom else 1)]
        if cdrom and uefi:
            command += ["-drive", "if=none,id=cd,media=cdrom,readonly=on,format=raw,file=" + BOOT_ISO[0],
                        "-device", "ide-cd,drive=cd,bootindex=1"]
        elif cdrom:
            command += ["-cdrom", BOOT_ISO[0]]
        if kernel:
            command += ["-kernel", WORK + "/vmlinuz", "-initrd", WORK + "/initrd.img", "-append", CMDLINE]
        elif cdrom and not uefi:
            command += ["-boot", "d"]
        self.process = subprocess.Popen(command + list(extra))
        self.qmp = self.connect(qmp)
        self.qmp_file = self.qmp.makefile("r")
        self.qmp_file.readline()
        self.command("qmp_capabilities")
        self.buffer = ""
        self.serial = self.connect(serial)
        threading.Thread(target=self.drain, daemon=True).start()

    def connect(self, path):
        for _ in range(100):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(path)
                return s
            except OSError:
                if self.process.poll() is not None:
                    raise Abort("Der virtuelle PC ist nicht gestartet.")
                time.sleep(0.2)
        raise Abort("Keine Verbindung zum virtuellen PC.")

    def drain(self):
        while True:
            try:
                data = self.serial.recv(65536)
            except OSError:
                return
            if not data:
                return
            self.buffer = (self.buffer + data.decode("utf-8", "replace"))[-400000:]

    def command(self, name, **arguments):
        message = {"execute": name}
        if arguments:
            message["arguments"] = arguments
        self.qmp.sendall((json.dumps(message) + "\n").encode())
        while True:
            line = self.qmp_file.readline()
            if not line:
                raise Abort("Der virtuelle PC antwortet nicht mehr.")
            answer = json.loads(line)
            if "return" in answer or "error" in answer:
                return answer

    # ---------- Konsole (Root-Zugang nur im Testlauf) ----------
    def sh(self, command, timeout=120, show=True):
        self.count += 1
        n = self.count
        self.buffer = ""
        line = "echo __S\"\"%d; { %s\n} 2>&1; echo __E\"\"%d=$?\n" % (n, command, n)
        self.serial.sendall(line.encode())
        end = time.time() + timeout
        while time.time() < end:
            found = re.search(r"__S%d\r?\n(.*?)__E%d=(\d+)" % (n, n), self.buffer, re.S)
            if found:
                text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", found.group(1)).replace("\r", "")
                if show:
                    log("$", command[:300])
                    print(text[-6000:], "-> %s" % found.group(2), flush=True)
                return int(found.group(2)), text
            time.sleep(0.5)
        log("$", command[:300], "-> keine Antwort")
        return -1, self.buffer

    def wait_shell(self, timeout=420):
        end = time.time() + timeout
        while time.time() < end:
            self.serial.sendall(b"stty -echo; export PS1= PAGER=cat SYSTEMD_PAGER=\n")
            if self.sh("true", timeout=10, show=False)[0] == 0:
                return True
        log("Ausgabe der Konsole:", repr(self.buffer[-3000:]))
        self.photo("keine-konsole")
        return False

    def wait_for(self, command, timeout=300, pause=5):
        end = time.time() + timeout
        while time.time() < end:
            if self.sh(command, show=False, timeout=60)[0] == 0:
                return True
            time.sleep(pause)
        return False

    # ---------- Bildschirm, Maus, Tastatur ----------
    def photo(self, label):
        self.shots += 1
        path = "%s/%s-%02d-%s.png" % (OUT, self.name, self.shots, label)
        self.command("screendump", filename=path, format="png")
        log("Foto", os.path.basename(path))
        return path

    def words(self):
        picture = WORK + "/ocr.png"
        self.command("screendump", filename=picture, format="png")
        size = subprocess.run(["identify", "-format", "%w %h", picture], capture_output=True, text=True).stdout.split()
        width, height = int(size[0]), int(size[1])
        found = []
        for variant in ([], ["-negate"]):
            run("convert", picture, "-resize", "200%", "-colorspace", "Gray", *variant, WORK + "/ocr2.png")
            out = subprocess.run(["tesseract", WORK + "/ocr2.png", "-", "-l", "deu", "--psm", "11", "tsv"],
                                 capture_output=True, text=True).stdout
            for row in out.splitlines()[1:]:
                f = row.split("\t")
                if len(f) == 12 and f[11].strip():
                    x, y, w, h = (int(v) / 2 for v in f[6:10])
                    found.append((clean(f[11]), x + w / 2, y + h / 2, x, x + w))
        return found, width, height

    def find(self, phrase, minx=0):
        """Alle Fundstellen eines Textes als (x, y, breite, hoehe), oberste zuerst."""
        words, width, height = self.words()
        parts = [clean(p) for p in phrase.split()]
        # Sehr kurze Woerter wie "OK" muessen genau passen
        match = lambda part, text: part == text if len(part) < 4 else part in text
        hits = []
        for word in words:
            if not match(parts[0], word[0]) or word[1] < minx:
                continue
            last = word
            for part in parts[1:]:
                follow = [w for w in words if match(part, w[0]) and abs(w[2] - last[2]) < 12 and -5 < w[3] - last[4] < 40]
                if not follow:
                    last = None
                    break
                last = follow[0]
            if last:
                hit = ((word[3] + last[4]) / 2, word[2])
                if not any(abs(hit[0] - h[0]) < 8 and abs(hit[1] - h[1]) < 8 for h in hits):
                    hits.append(hit)
        return sorted(hits, key=lambda h: h[1]), width, height

    def see(self, *phrases, timeout=120, pause=5):
        """Wartet, bis einer der Texte zu sehen ist; gibt ihn zurueck."""
        end = time.time() + timeout
        while True:
            for phrase in phrases:
                if self.find(phrase)[0]:
                    return phrase
            if time.time() > end:
                return None
            time.sleep(pause)

    def move(self, x, y, width, height):
        self.command("input-send-event", events=[
            {"type": "abs", "data": {"axis": "x", "value": int(x * 32767 / width)}},
            {"type": "abs", "data": {"axis": "y", "value": int(y * 32767 / height)}}])
        time.sleep(0.2)

    def button(self, down):
        self.command("input-send-event", events=[{"type": "btn", "data": {"button": "left", "down": down}}])
        time.sleep(0.07)

    def click(self, phrase, which=-1, double=False, dy=0, timeout=90, minx=0):
        """Klickt auf einen Text. which: -1 die unterste Fundstelle, 0 die oberste."""
        end = time.time() + timeout
        while True:
            hits, width, height = self.find(phrase, minx)
            if hits:
                break
            if time.time() > end:
                self.photo("nicht-gefunden")
                raise Abort("Auf dem Bildschirm fehlt: " + phrase)
            time.sleep(4)
        x, y = hits[which]
        log("Klick auf", phrase, int(x), int(y + dy))
        self.move(x, y + dy, width, height)
        for _ in range(2 if double else 1):
            self.button(True)
            self.button(False)
        # Maus wegbewegen, damit sie nichts verdeckt
        time.sleep(0.5)
        self.move(width - 4, height / 2, width, height)
        time.sleep(1.5)

    def press_button(self, color, minx=0, timeout=60):
        """Klickt den obersten gefuellten Knopf in dieser Farbe (die Texterkennung liest darauf nichts)."""
        picture = WORK + "/knopf.png"
        end = time.time() + timeout
        while True:
            self.command("screendump", filename=picture, format="png")
            out = subprocess.run(["convert", picture, "-alpha", "off", "-fuzz", "8%", "-fill", "black", "+opaque", color,
                                  "-fill", "white", "+opaque", "black", "-define", "connected-components:verbose=true",
                                  "-connected-components", "8", "null:"], capture_output=True, text=True).stdout
            found = []
            for m in re.finditer(r"(\d+)x(\d+)\+(\d+)\+(\d+) \S+ (\d+) \S*255", out):
                w, h, x, y, area = (int(v) for v in m.groups())
                if 80 <= w <= 260 and 25 <= h <= 60 and area >= w * h / 2 and x >= minx:
                    found.append((y, x, x + w / 2, y + h / 2))
            if found:
                break
            if time.time() > end:
                self.photo("kein-knopf")
                raise Abort("Auf dem Bildschirm fehlt der Knopf in " + color)
            time.sleep(4)
        _, _, x, y = min(found)
        size = subprocess.run(["identify", "-format", "%w %h", picture], capture_output=True, text=True).stdout.split()
        width, height = int(size[0]), int(size[1])
        log("Knopf", int(x), int(y))
        self.move(x, y, width, height)
        self.button(True)
        self.button(False)
        time.sleep(0.5)
        self.move(width - 4, height / 2, width, height)
        time.sleep(1.5)

    def key(self, *keys):
        self.command("send-key", keys=[{"type": "qcode", "data": k} for k in keys])
        time.sleep(0.25)

    def type(self, text):
        names = {" ": "spc", "-": "slash"}
        for c in text:
            if c.isupper():
                self.key("shift", c.lower())
            else:
                self.key(names.get(c, c))

    def stop(self, clean_shutdown=False):
        if clean_shutdown:
            self.serial.sendall(b"systemctl poweroff\n")
            try:
                self.process.wait(120)
                return
            except subprocess.TimeoutExpired:
                log("Herunterfahren dauert zu lange")
        self.process.kill()
        self.process.wait()


def clean(word):
    return re.sub(r"[^a-z0-9äöüß]", "", word.lower())


def session(name):
    """Befehlsanfang, mit dem die Konsole etwas in der Sitzung eines Benutzers ausfuehrt."""
    return ("runuser -u %s -- env XDG_RUNTIME_DIR=/run/user/1000 "
            "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus " % name)


def extract_kernel():
    for source, target in (("/live/vmlinuz", "vmlinuz"), ("/live/initrd.img", "initrd.img")):
        run("xorriso", "-osirrox", "on", "-indev", ISO, "-extract", source, WORK + "/" + target)
        os.chmod(WORK + "/" + target, 0o644)


def uefi_iso():
    """Kopie des ISOs mit Testkonsole: UEFI startet dann ganz normal ueber das Startmenue des ISOs."""
    listing = subprocess.run(["xorriso", "-indev", ISO, "-find", "/boot/grub", "-name", "*.cfg"],
                             capture_output=True, text=True).stdout
    changes = []
    for number, name in enumerate(re.findall(r"^'(/boot/grub/[^']+)'", listing, re.M)):
        local = "%s/grub-%d.cfg" % (WORK, number)
        run("xorriso", "-osirrox", "on", "-indev", ISO, "-extract", name, local)
        os.chmod(local, 0o644)
        with open(local) as f:
            text = f.read()
        new = re.sub(r"(?m)^(\s*linux(?:efi)?\s+\S*vmlinuz\S*.*)$", r"\1 systemd.debug_shell=ttyS0", text)
        if new != text:
            log("Testkonsole eingetragen in", name)
            with open(local, "w") as f:
                f.write(new)
            changes += ["-map", local, name]
    if not changes:
        raise Abort("Kein Starteintrag im ISO gefunden: " + listing)
    target = WORK + "/test.iso"
    run("xorriso", "-indev", ISO, "-outdev", target, *changes, "-boot_image", "any", "replay")
    BOOT_ISO[0] = target


# ---------- Installation ----------
def install(uefi, password):
    disk = WORK + "/platte.qcow2"
    run("qemu-img", "create", "-q", "-f", "qcow2", disk, "30G")
    if uefi:
        uefi_iso()
    vm = VM(MODE + "-installation", disk=disk, cdrom=True, kernel=not uefi, network=False, uefi=uefi)
    try:
        if not vm.wait_shell():
            raise Abort("Das Live-System startet nicht.")
        if not vm.see("installieren", timeout=300):
            vm.photo("ohne-desktop")
            raise Abort("Kein Symbol zum Installieren auf dem Desktop.")
        time.sleep(25)
        vm.photo("stick-desktop")
        vm.click("installieren", which=0, double=True)
        # Ganz am Anfang kommt der Hinweis auf das Windows-Transfer-Programm
        hinweis = vm.see("Weiter zur Installation", timeout=90)
        check("Installer: erster Bildschirm weist auf Windows-SyZOS-Transfer hin", hinweis and vm.see("Transfer", timeout=5))
        if hinweis:
            vm.photo("installer-hinweis")
            vm.click("Weiter zur Installation", which=-1)
        if not vm.see("Willkommen", timeout=90):
            vm.photo("kein-installationsfenster")
            raise Abort("Das Installationsprogramm erscheint nicht.")
        vm.photo("willkommen")
        check("Installation: nirgends Debian auf der ersten Seite", not vm.find("Debian")[0])
        vm.click("Weiter")
        time.sleep(4)
        vm.photo("ort")
        vm.click("Weiter")
        time.sleep(4)
        vm.photo("tastatur")
        vm.click("Weiter")
        vm.see("löschen", timeout=90)
        vm.click("löschen", which=0)
        time.sleep(3)
        vm.photo("festplatte")
        vm.click("Weiter")
        time.sleep(4)
        vm.photo("benutzer-leer")
        vm.click("Name", which=0, dy=30)
        vm.type("Test")
        time.sleep(2)
        if password:
            for _ in range(3):
                vm.key("tab")
            vm.type(password)
            vm.key("tab")
            vm.type(password)
        time.sleep(3)
        vm.photo("benutzer")
        vm.click("Weiter")
        time.sleep(5)
        vm.photo("uebersicht")
        check("Installation: Zeitzone Berlin, deutsche Formate", vm.find("Berlin")[0] and not vm.find("American")[0])
        vm.click("Installieren")
        time.sleep(3)
        vm.photo("rueckfrage")
        if vm.find("Jetzt installieren")[0]:
            vm.click("Jetzt installieren")
        else:
            vm.click("Installieren")
        time.sleep(45)
        vm.photo("laeuft")
        end = time.time() + 2400
        state = None
        while time.time() < end:
            state = vm.see("fehlgeschlagen", "abgeschlossen", "Alles erledigt", "neu starten", "Fertig!", "Starten Sie jetzt neu", timeout=0)
            if state:
                break
            time.sleep(20)
        time.sleep(5)
        vm.photo("ende")
        if not check("Installation ohne Internet abgeschlossen (%s)" % MODE, state and state != "fehlgeschlagen", str(state)):
            vm.sh("tail -n 120 /root/.cache/calamares/session.log")
            raise Abort("Installation nicht abgeschlossen.")
        vm.sh("grep -nE 'ERROR|WARNING' /root/.cache/calamares/session.log | tail -n 30")
        vm.sh("lsblk -f")
    finally:
        vm.stop(clean_shutdown=True)
    return disk


def inspect_disk(disk, uefi):
    """Sieht die installierte Platte an und schaltet fuer den Test eine Konsole ein."""
    mount = WORK + "/mnt"
    os.makedirs(mount, exist_ok=True)
    run("modprobe", "nbd", "max_part=8")
    run("qemu-nbd", "-c", "/dev/nbd0", disk)
    try:
        time.sleep(3)
        listing = subprocess.run(["lsblk", "-rbno", "NAME,FSTYPE,SIZE", "/dev/nbd0"], capture_output=True, text=True).stdout
        log(listing)
        parts = [r.split() for r in listing.splitlines()]
        ext = sorted((r for r in parts if len(r) == 3 and r[1] == "ext4"), key=lambda r: int(r[2]))
        run("mount", "/dev/" + ext[-1][0], mount)
        try:
            with open(mount + "/boot/grub/grub.cfg") as f:
                titles = re.findall(r"^\s*(?:menuentry|submenu) '([^']*)'", f.read(), re.M)
            log("Startmenue:", titles)
            check("Startmenue der Platte nennt SyZ OS", titles and titles[0] == "SyZ OS"
                  and not any("Debian" in t or "Linux" in t for t in titles), str(titles))
            status = open(mount + "/var/lib/dpkg/status").read()
            wanted = "grub-efi-amd64" if uefi else "grub-pc"
            check("Startlader %s installiert" % wanted,
                  re.search(r"Package: %s\nStatus: install ok installed" % wanted, status))
            if uefi:
                log("GRUB-Pakete:", re.findall(r"^Package: ((?:grub|shim)[^\n]*)\nStatus: ([^\n]*)", status, re.M))
                check("Secure Boot: shim-signed installiert", re.search(r"Package: shim-signed\nStatus: install ok installed", status))
                signiert = os.path.exists(mount + "/usr/lib/grub/x86_64-efi-signed/grubx64.efi.signed")
                check("Secure Boot: signiertes GRUB installiert",
                      signiert or re.search(r"Package: grub-efi-amd64-signed\nStatus: install ok installed", status), "Datei da: %s" % signiert)
                esp = [r for r in parts if len(r) == 3 and r[1] == "vfat"]
                if esp:
                    run("mkdir", "-p", mount + "/boot/efi")
                    run("mount", "/dev/" + esp[0][0], mount + "/boot/efi")
                    try:
                        dateien = [f.lower() for d, _, fs in os.walk(mount + "/boot/efi/EFI") for f in fs]
                        log("EFI-Dateien:", dateien)
                        check("Secure Boot: shimx64.efi liegt auf der EFI-Partition", "shimx64.efi" in dateien, str(dateien))
                    finally:
                        run("umount", mount + "/boot/efi")
            with open(mount + "/etc/shadow") as f:
                log("Passwortfeld nach Installation:", [l.split(":")[1][:4] for l in f if l.startswith("test:")])
            drop = mount + "/etc/systemd/system/debug-shell.service.d"
            os.makedirs(drop, exist_ok=True)
            with open(drop + "/seriell.conf", "w") as f:
                f.write("[Service]\nTTYPath=/dev/ttyS0\n")
            run("systemctl", "--root=" + mount, "enable", "debug-shell.service")
        finally:
            run("umount", mount)
    finally:
        run("qemu-nbd", "-d", "/dev/nbd0")


def installed(disk, uefi, password):
    audio = ["-audiodev", "none,id=ton", "-device", "intel-hda", "-device", "hda-duplex,audiodev=ton"]
    vm = VM(MODE + "-festplatte", disk=disk, uefi=uefi, extra=audio)
    user = session("test")
    start = user + "systemd-run --user --quiet "
    try:
        for t in (6, 12):
            time.sleep(6)
            vm.photo("start-%02d" % t)
        if not check("Start von der Festplatte (%s)" % MODE, vm.wait_shell(300)):
            vm.photo("startet-nicht")
            raise Abort("Das installierte System startet nicht.")
        time.sleep(30)
        vm.photo("nach-start")
        desktop = "loginctl list-sessions --no-legend | grep -q ' test ' && pgrep -u test plasmashell > /dev/null"
        if password:
            check("Mit Passwort: kein automatisches Anmelden", vm.sh(desktop)[0] != 0)
            vm.type(password)
            vm.key("ret")
        ok = vm.wait_for(desktop, 180)
        check("Desktop erscheint (%s)" % ("Passwort" if password else "ohne Anmeldung"), ok)
        time.sleep(75)
        vm.photo("desktop")
        field = vm.sh("getent shadow test | cut -d: -f2 | wc -c")[1].strip()
        if password:
            check("Passwort ist gesetzt", field != "1")
        else:
            check("Passwortfeld ist leer", field == "1", field)
        check("Rechnername SyZ-PC", vm.sh("hostname")[1].strip() == "SyZ-PC")
        text = vm.sh("cat /etc/timezone; cat /etc/default/locale; " + user + "date; " + user + "locale")[1]
        check("Zeitzone Berlin, Sprache und Formate deutsch", "Europe/Berlin" in text and "LANG=de_DE" in text
              and "LC_TIME=\"en_US" not in text and "LC_TIME=en_US" not in text, text)
        check("Name SyZ OS", 'NAME="SyZ OS"' in vm.sh("cat /etc/os-release")[1])
        vm.sh("systemd-analyze; systemd-analyze blame | head -n 25; systemd-analyze critical-chain | head -n 30")
        vm.sh(user + "systemd-analyze --user blame | head -n 15")
        vm.sh("systemctl is-enabled NetworkManager-wait-online ModemManager cups avahi-daemon 2>&1; cat /proc/cmdline")
        vm.sh("systemctl --failed --no-legend")
        check("Zweites Startlogo (KDE-Startbild) ist aus", "Engine=none" in vm.sh("cat /etc/xdg/ksplashrc /home/test/.config/ksplashrc")[1])
        hidden = vm.sh("for a in org.kde.plasma.emojier org.kde.konsole org.kde.kate org.kde.kinfocenter org.kde.partitionmanager; do grep -c '^NoDisplay=true' /usr/share/applications/$a.desktop; done")[1].split()
        check("Fuenf Programme sind im Menue versteckt", hidden == ["1"] * 5, str(hidden))
        check("Installer: Stick wird versteckt", "blockdev --setro" in vm.sh("cat /usr/bin/calamares 2>&1; ls /usr/bin/calamares.real 2>&1")[1] and "calamares.real" in vm.sh("ls /usr/bin/calamares.real 2>&1")[1])
        text = vm.sh("rm -rf /tmp/h; mkdir -p '/tmp/h/pfx/drive_c/Program Files/Foo'; head -c 5000 /dev/zero > '/tmp/h/pfx/drive_c/Program Files/Foo/Foo.exe'; HOME=/tmp/h WINEPREFIX=/tmp/h/pfx timeout 120 /usr/local/bin/syz-windows-menu; ls /tmp/h/.local/share/applications /tmp/h/Desktop; grep -h Exec= /tmp/h/.local/share/applications/*.desktop")[1]
        check("Windows-Programme: Eintrag im Menue und auf dem Desktop", text.count("syz-win-foo.desktop") >= 2 and "wine start /unix" in text, text[-200:])
        check("Windows-Assistent: Doppelklick startet den Assistenten", "syz-windows %f" in vm.sh("grep Exec= /usr/share/applications/syz-exe.desktop")[1])
        check("Windows-Assistent: Programm laeuft los", vm.sh("python3 /usr/local/bin/syz-windows --selftest; echo rc=$?")[1].strip().endswith("rc=0"))
        check("Windows-Assistent: Symbol-Werkzeug und Lutris da", "NEIN" not in vm.sh("which wrestool icotool >/dev/null 2>&1 && echo JA || echo NEIN; PATH=$PATH:/usr/games which lutris >/dev/null 2>&1 && echo JA || echo NEIN")[1])
        text = vm.sh("rm -rf /tmp/h3; mkdir -p /tmp/h3/.local/share/applications/wine/Programs/Foo; printf '[Desktop Entry]\\nName=Foo Spiel\\nExec=env WINEPREFIX=/tmp/h3/p wine start /unix /tmp/foo.lnk\\nIcon=foo\\n' > /tmp/h3/.local/share/applications/wine/Programs/Foo/Foo.desktop; HOME=/tmp/h3 python3 /usr/local/bin/syz-windows --scan; ls /tmp/h3/.local/share/applications /tmp/h3/Desktop")[1]
        check("Windows-Assistent: Eintrag aus Wine wird ins Menue und auf den Desktop uebernommen", text.count("syz-win-foo-spiel.desktop") >= 2, text[-200:])
        check("Deinstallieren: Hilfsprogramm vorhanden", "SyZ Deinstallieren" in vm.sh("cat /etc/xdg/autostart/syz-deinstall.desktop; test -x /usr/local/bin/syz-deinstall && echo ja")[1] and vm.sh("python3 -m py_compile /usr/local/bin/syz-deinstall && echo ok")[1].strip().endswith("ok"))
        text = vm.sh("rm -rf /tmp/h4; mkdir -p /tmp/h4/.local/share/applications /tmp/h4/Desktop; printf '[Desktop Entry]\\nType=Application\\nName=Foo\\nExec=/bin/true\\n' > /tmp/h4/.local/share/applications/foo.desktop; printf '[Desktop Entry]\\nType=Application\\nName=Weg\\nExec=/usr/bin/flatpak run com.nichtda.App\\n' > /tmp/h4/.local/share/applications/weg.desktop; HOME=/tmp/h4 python3 /usr/local/bin/syz-deinstall --scan; ls /tmp/h4/.local/share/applications; grep -c 'Desktop Action Remove' /tmp/h4/.local/share/applications/foo.desktop")[1]
        check("Deinstallieren: Menuepunkt wird nachgetragen, tote Eintraege verschwinden", "weg.desktop" not in text and text.strip().endswith("1"), text[-200:])
        check("Windows-Assistent: Wine Mono (.NET) eingebaut", vm.sh("ls /usr/share/wine/mono/*.msi >/dev/null 2>&1 && echo JA || echo NEIN")[1].strip().endswith("JA"))
        check("Windows-Assistent: Mono wird nicht mehr abgeschaltet, Spiel-Start mit Meldung", "mscoree" not in vm.sh("grep -c mscoree /usr/local/bin/syz-windows; grep -n WINEDLLOVERRIDES /usr/local/bin/syz-windows")[1].split("\n",1)[-1] and "--run" in vm.sh("cat /usr/local/bin/syz-windows")[1] and vm.sh("python3 -m py_compile /usr/local/bin/syz-windows && echo ok")[1].strip().endswith("ok"))
        check("SyZ Update: Programm, Menueeintrag, Desktop-Symbol, Pruefung beim Start", vm.sh("python3 /usr/local/bin/syz-update --selftest && echo ok; test -f /usr/share/applications/syz-update.desktop && test -f /etc/xdg/autostart/syz-update-check.desktop && test -f /etc/skel/Desktop/syz-update.desktop && test -f /etc/syz-build && echo da")[1].strip().endswith("da"))
        check("Leerer Desktop nach Neustart, X11-Sitzung vorhanden", vm.sh("grep -q loginMode=emptySession /etc/xdg/ksmserverrc && echo da; ls /usr/share/xsessions/*.desktop 2>/dev/null | head -1")[1].strip().startswith("da"))
        namen = vm.sh("grep -h '^Name=' /usr/share/applications/org.kde.gwenview.desktop /usr/share/applications/libreoffice-writer.desktop /usr/share/applications/org.kde.kcalc.desktop /usr/share/applications/org.kde.dolphin.desktop 2>&1")[1]
        check("Namen: Bilderanzeige, Textverarbeitung, Rechner, Explorer", all(x in namen for x in ("Bilderanzeige", "Textverarbeitung", "Rechner", "Explorer")) and "Gwenview" not in namen and "Writer" not in namen, namen)
        check("Namen: Wine- und Discover-Eintraege ausgeblendet, Spiele-Eintrag da", vm.sh("grep -L NoDisplay=true /usr/share/applications/org.kde.discover.desktop /usr/share/applications/wine*.desktop 2>/dev/null | wc -l; test -f /usr/share/applications/syz-spiele.desktop && echo da")[1].strip().endswith("da"))
        check("Geraete-Meldung, Willkommensfenster, Transfer-Programm vorhanden", vm.sh("python3 /usr/local/bin/syz-geraete --selftest; QT_QPA_PLATFORM=offscreen python3 /usr/local/bin/syz-willkommen --selftest; test -f /etc/xdg/autostart/syz-geraete.desktop && test -f /etc/xdg/autostart/syz-willkommen.desktop && echo da", 120)[1].strip().endswith("da"))
        check("Tastenkuerzel wie bei Windows (Win+E, Win+L, Win+D, Win+Umschalt+S)", all(x in vm.sh("cat /etc/skel/.config/kglobalshortcutsrc")[1] for x in ("Meta+E", "Meta+L", "Meta+D", "Meta+Shift+S")))
        check("Startauswahl: Programm da, Dienst aktiv, ohne Windows keine Auswahl", "STARTAUSWAHL-OK" in vm.sh("python3 /usr/local/bin/syz-bootmenu --selftest 2>&1 || python3 /usr/local/sbin/syz-bootmenu --selftest; systemctl is-enabled syz-bootmenu.service; test ! -e /etc/default/grub.d/91-syz-dual.cfg && echo keine-auswahl")[1] and "keine-auswahl" in vm.sh("test ! -e /etc/default/grub.d/91-syz-dual.cfg && echo keine-auswahl")[1])
        check("Stick-Hinweis beim Herunterfahren eingerichtet, Wiederherstellungseintraege aus", "enabled" in vm.sh("systemctl is-enabled syz-stickhinweis.service; test -x /usr/local/sbin/syz-stickhinweis && grep -rl DISABLE_RECOVERY /etc/default/grub.d/")[1])
        check("Stick-Hinweis zaehlt 15 Sekunden herunter und startet dann neu", "ok" in vm.sh("grep -q 'SYZ_SEKUNDEN:-15' /usr/local/sbin/syz-stickhinweis && grep -q 'sysrq-trigger' /usr/local/sbin/syz-stickhinweis && echo ok")[1])
        check("Startmenue-Favoriten: Arbeitsplatz statt Discover", "ok" in vm.sh("grep -q syz-arbeitsplatz.desktop /usr/share/plasma/plasmoids/org.kde.plasma.kickoff/contents/config/main.xml && ! grep -A3 'name=\"favorites\"' /usr/share/plasma/plasmoids/org.kde.plasma.kickoff/contents/config/main.xml | grep -q discover && echo ok")[1])
        check("Partitionsseite: neue Titel, manuelle Partitionierung aus", "ok" in vm.sh("grep -q 'allowManualPartitioning: false' /etc/calamares/modules/partition.conf && grep -rlaq 'Parallel zu Windows installieren' /usr/lib/x86_64-linux-gnu/calamares && grep -rlaq 'Festplatte l.schen und nur SyZ OS installieren' /usr/lib/x86_64-linux-gnu/calamares && echo ok")[1])
        check("Bluetooth-Hinweis: Programm da", "BTHINWEIS-OK" in vm.sh("python3 /usr/local/bin/syz-bthinweis --selftest")[1])
        check("Strg+Alt wie Alt Gr: keyd und Einstellung da", "[control+alt]" in vm.sh("cat /etc/keyd/default.conf; systemctl is-enabled keyd")[1])
        check("Austausch: Programm, Dienst und Firewallregel da", "AUSTAUSCH-OK" in vm.sh("python3 /usr/local/bin/syz-austausch --selftest; ls /etc/xdg/autostart/syz-austausch.desktop; grep -c 47475 /etc/ufw/user.rules")[1])
        check("Ordner Programme gefuellt, C: zeigt nur Benutzer/Programme/Laufwerke", "PROGRAMME-OK" in vm.sh("python3 /usr/local/sbin/syz-programme --selftest; ls /Programme | head -3; grep -c Programme /.directory /Programme/.directory 2>&1; cat /.hidden | head -3")[1])
        check("Arbeitsplatz: Programm und Laufwerkswache da", "ARBEITSPLATZ-OK" in vm.sh("python3 /usr/local/bin/syz-arbeitsplatz --selftest; ls /etc/xdg/autostart/syz-laufwerkswache.desktop")[1])
        check("ZIP-Datei erstellen: Programm und Rechtsklick-Eintrag da", "ZIP-OK" in vm.sh("python3 /usr/local/bin/syz-zip --selftest; grep -l ZIP-Datei /usr/share/kio/servicemenus/syz-zip.desktop")[1])
        check("Kein Entfernen-Eintrag in SyZ OS (das geht nur per Windows-Programm vom Stick)", vm.sh("test ! -e /usr/share/applications/syz-remove-os.desktop && echo ok")[1].strip().endswith("ok"))
        check("Email: Thunderbird heisst im Menue Email", "Name=Email" in vm.sh("grep -h '^Name=' /usr/share/applications/*thunderbird.desktop")[1])
        check("Startknopf hat Rahmen-Symbol", "syz-start" in vm.sh("ls /usr/share/icons/hicolor/scalable/apps/")[1])
        check("Eingabegeraete: Regel gegen Tastatur-Zusatzanschluss als Maus", "Consumer Control" in vm.sh("cat /etc/udev/rules.d/91-syz-eingabegeraete.rules")[1])
        check("Store: entfernte Programme sind weg", vm.sh("grep -c -E 'PrismLauncher|pupgui2|usebottles|onlyoffice|org.kde.krita' /usr/local/bin/syz-store; true")[1].strip().startswith("0"))
        check("PDF-Viewer hat ein eigenes Symbol", "syz-pdf" in vm.sh("grep ^Icon= /usr/share/applications/syz-pdf.desktop")[1])
        check("Chrome ist fest eingebaut", "google-chrome-stable" in vm.sh("ls /usr/bin/google-chrome-stable 2>&1")[1] and "No such file" not in vm.sh("ls /usr/bin/google-chrome-stable 2>&1")[1])
        check("Chrome wird gleich nach dem Start geladen", "OnBootSec=10s" in vm.sh("systemctl cat syz-chrome.timer")[1])
        check("Druck-Taste startet das Screenshot-Programm", "_launch=Print" in vm.sh("grep -A1 syz-screenshot.desktop /etc/skel/.config/kglobalshortcutsrc /home/test/.config/kglobalshortcutsrc")[1])
        check("PDF-Viewer: Selbsttest", "SELFTEST OK" in vm.sh("QT_QPA_PLATFORM=offscreen python3 /usr/local/bin/syz-pdf --selftest /tmp/pdftest 2>&1 | tail -n 5", 180)[1])
        check("Bildschirm geht nie aus (Energie-Einstellung kommt an)", "TurnOffDisplayWhenIdle=false" in vm.sh("kreadconfig6 --file powerdevilrc --group AC --group Display --key TurnOffDisplayWhenIdle; cat /home/test/.config/powerdevilrc /etc/xdg/powerdevilrc 2>&1")[1] and "TurnOffDisplayWhenIdle=true" not in vm.sh("cat /home/test/.config/powerdevilrc /etc/xdg/powerdevilrc 2>&1")[1])
        check("Installer: Passwort-Satz mit (optional) vorhanden", "Sichern des Kontos (optional)" in vm.sh("grep -r -a -o 'Sichern des Kontos (optional)' /usr/lib --include=*calamares*.so* 2>&1 | head -n 3")[1])
        vm.sh("echo DIAG-LAUFWERKE; lsblk -o NAME,LABEL,FSTYPE,MOUNTPOINT 2>&1; findmnt / 2>&1; ls -l /dev/disk/by-label 2>&1; grep -v '^#' /etc/fstab 2>&1")
        vm.sh("echo DIAG-MELDUNGEN; grep -rH -a -i -E '^Name(\\[de\\])?=.*(Gerät|device)' /usr/share/knotifications6 2>&1 | cut -c1-200 | head -60")
        vm.sh("echo DIAG-PLACES; ls -la /home/test/.local/share/user-places.xbel 2>&1; grep -a -E 'href|title' /home/test/.local/share/user-places.xbel 2>&1 | head -60")
        check("Orte: Programm zur Umbenennung von Root in C: da", "ORTE-OK" in vm.sh("python3 /usr/local/bin/syz-orte --selftest; ls /etc/xdg/autostart/syz-orte.desktop")[1])
        check("Hauptlaufwerk wird C: genannt", "enabled" in vm.sh("systemctl is-enabled syz-laufwerksname.service; ls /var/lib/syz-laufwerksname; lsblk -no LABEL $(findmnt -no SOURCE /)")[1] and "C:" in vm.sh("lsblk -no LABEL $(findmnt -no SOURCE /)")[1])
        check("Zahnrad-Symbol bei den Systemeinstellungen", "syz-zahnrad" in vm.sh("grep -h '^Icon=' /usr/share/applications/systemsettings.desktop /usr/share/applications/org.kde.systemsettings.desktop 2>&1; ls /usr/share/icons/hicolor/scalable/apps/syz-zahnrad.svg 2>&1")[1])
        check("Systemueberwachung hat die Seite Hardware", "hardware.page" in vm.sh("find /usr/share -name hardware.page 2>&1")[1])
        check("Dolphin heisst Explorer", "Name=Explorer" in vm.sh("grep -m1 '^Name=' /usr/share/applications/org.kde.dolphin.desktop 2>&1")[1])
        check("Drei neue Hintergruende vorhanden", all(x in vm.sh("ls /usr/share/wallpapers/syz-himmel /usr/share/wallpapers/syz-blaugruen /usr/share/wallpapers/syz-schwarz 2>&1")[1] for x in ("metadata.json", "contents")))
        check("Himmel-Hintergrund ist Standard", "syz-himmel" in vm.sh("grep -rh Image /home/test/.config/plasma-org.kde.plasma.desktop-appletsrc 2>&1; cat /usr/share/sddm/themes/breeze/theme.conf.user 2>&1")[1])
        check("PDF-Viewer ist Standard fuer PDF", "syz-pdf.desktop" in vm.sh("grep application/pdf /etc/xdg/mimeapps.list")[1])
        vm.sh("python3 /usr/local/sbin/syz-mo; grep -l -a 'Uninstall or Manage Add-Ons' /usr/share/locale/de/LC_MESSAGES/*.mo; grep -c -a 'Erweiterungen verwalten' /usr/share/locale/de/LC_MESSAGES/libkicker.mo")
        vm.sh("ls /usr/bin/plasma-discover*; head -n 5 /usr/bin/plasma-discover")
        gone = vm.sh("SYZ_UNINSTALL_YES=1 plasma-discover --application appstream://org.kde.kcalc.desktop; test -f /usr/share/applications/org.kde.kcalc.desktop && echo NOCH_DA || echo WEG", 300)[1]
        check("Deinstallieren: Programm ist weg", "wurde entfernt" in gone and "WEG" in gone and "NOCH_DA" not in gone, gone[-400:])
        keep = vm.sh("SYZ_UNINSTALL_YES=1 plasma-discover --application appstream://syz-store.desktop; ls /usr/local/bin/syz-store")[1]
        check("Deinstallieren: Systemprogramm bleibt", "zu SyZ OS und kann nicht entfernt werden" in keep and "/usr/local/bin/syz-store" in keep, keep[-300:])
        vm.sh("ls /etc/sddm.conf.d /etc/sddm.conf; cat /etc/sddm.conf /etc/sddm.conf.d/*.conf")
        vm.sh("ls /usr/share/wallpapers; ls /home/test/Desktop; cat /etc/apt/sources.list")
        vm.sh("cat /sys/block/sda/queue/rotational; udevadm test /sys/block/sda 2>&1 | grep -i hdparm")
        if uefi:
            text = vm.sh("efibootmgr")[1]
            check("UEFI-Eintrag heisst SyZ OS", re.search(r"Boot\w{4}\*? SyZ OS", text)
                  and not re.search(r"Boot\w{4}\*? debian\b", text))
        vm.sh("sleep 5; " + user + "wpctl status")
        text = vm.sh(user + "wpctl inspect @DEFAULT_AUDIO_SINK@")[1]
        check("Ton: Stereo-Ausgang ist Standard", "analog-stereo" in text)
        text = vm.sh(user + "wpctl get-volume @DEFAULT_AUDIO_SINK@")[1]
        check("Ton: nicht stumm", "Volume" in text and "MUTED" not in text, text)

        # Systemaenderung bestaetigen
        vm.sh("rm -f /root/bestaetigt")
        vm.sh(start + "--unit=syz-frage pkexec touch /root/bestaetigt")
        asked = vm.see("OK", "Passwort", "Authentifizierung", "Legitimierung", timeout=40)
        time.sleep(2)
        vm.photo("rueckfrage-systemaenderung")
        check("Systemaenderung fragt nach", asked)
        check("Vor der Bestaetigung ist nichts geaendert", vm.sh("test -e /root/bestaetigt")[0] != 0)
        try:
            if password:
                vm.type(password)
                vm.key("ret")
            else:
                vm.key("ret")
        except Abort as error:
            log("Kein Klick moeglich:", error)
            vm.sh("journalctl -b | grep -iE 'polkit|pkexec|pam_exec' | tail -n 20; cat /etc/pam.d/polkit-1")
        time.sleep(6)
        check("Systemaenderung nach Bestaetigung ausgefuehrt", vm.sh("test -e /root/bestaetigt")[0] == 0)
        vm.photo("nach-bestaetigung")
        if not password:
            check("Verwaltungsbefehl ohne Passwort", vm.sh("su test -c 'sudo true' < /dev/null")[0] == 0)

        # Menue, Systeminformationen, Store
        vm.key("meta_l")
        time.sleep(5)
        vm.photo("menue")
        vm.key("esc")
        vm.sh(start + "--unit=syz-info kinfocenter")
        time.sleep(12)
        vm.photo("systeminfo")
        vm.sh(user + "systemctl --user stop syz-info")
        vm.sh(start + "--unit=syz-laden syz-store")
        time.sleep(10)
        vm.photo("store")
        vm.sh(user + "systemctl --user stop syz-laden")

        # Schreiben geht ohne Nachinstallieren
        files = "cd /usr/share/applications && ls libreoffice-writer.desktop libreoffice-calc.desktop libreoffice-impress.desktop"
        check("LibreOffice: Writer, Calc und Impress vorhanden", vm.sh(files)[0] == 0)
        vm.sh(start + "--unit=syz-schreiben libreoffice --writer")
        check("LibreOffice: neues Textdokument oeffnet sich", vm.see("Unbenannt", timeout=60))
        time.sleep(5)
        vm.photo("schreiben")
        vm.sh(user + "systemctl --user stop syz-schreiben")

        # Sperren von Hand und wieder entsperren
        vm.sh("loginctl lock-sessions")
        time.sleep(10)
        vm.key("shift")
        time.sleep(3)
        vm.photo("gesperrt")
        if password:
            vm.type(password)
        vm.key("ret")
        time.sleep(8)
        vm.photo("entsperrt")
        check("Entsperren klappt", vm.sh("pgrep -u test -f kscreenlocker_greet")[0] != 0)

        if not password:
            log("16 Minuten ohne Eingabe")
            time.sleep(960)
            picture = vm.photo("nach-16-minuten")
            mean = float(subprocess.run(["convert", picture, "-colorspace", "Gray", "-format", "%[fx:mean]", "info:"],
                                        capture_output=True, text=True).stdout or 0)
            check("Nach 16 Minuten: Bildschirm an", mean > 0.02, str(mean))
            check("Nach 16 Minuten: nicht gesperrt", vm.sh("pgrep -u test -f kscreenlocker_greet")[0] != 0)
            vm.sh("journalctl -b | grep -iE 'suspend|sleep|dpms' | tail -n 20")

        # Zweiter Start: direkt wieder da
        vm.serial.sendall(b"systemctl reboot\n")
        time.sleep(40)
        vm.wait_shell(300)
        time.sleep(40)
        vm.photo("zweiter-start")
        if not password:
            check("Zweiter Start ohne Anmeldung", vm.wait_for(desktop, 120))
        if uefi:
            check("UEFI startet nach Umbenennen weiter", "SyZ OS" in vm.sh("efibootmgr")[1])
    finally:
        vm.stop(clean_shutdown=True)


# ---------- Stick-Betrieb mit Internet ----------
def live():
    audio = ["-audiodev", "none,id=ton", "-device", "intel-hda", "-device", "hda-duplex,audiodev=ton",
             "-device", "usb-audio,id=headset,audiodev=ton"]
    vm = VM("live", cdrom=True, kernel=True, network=True, extra=audio, memory=12288)
    user = session("syz")
    start = user + "systemd-run --user --quiet "
    try:
        if not vm.wait_shell():
            raise Abort("Das Live-System startet nicht.")
        vm.see("installieren", timeout=300)
        time.sleep(40)
        vm.photo("desktop")
        text = vm.sh("ls -l /etc/os-release /usr/lib/os-release; cat /etc/os-release; dpkg-query -W base-files")[1]
        check("Name SyZ OS im Stick-Betrieb", 'NAME="SyZ OS"' in text and "Debian GNU" not in text)
        vm.sh(user + "wpctl status")
        text = vm.sh(user + "wpctl inspect @DEFAULT_AUDIO_SINK@")[1]
        check("Ton: USB-Kopfhoerer hat Vorrang", "alsa_output.usb" in text)
        vm.command("device_del", id="headset")
        time.sleep(10)
        text = vm.sh(user + "wpctl inspect @DEFAULT_AUDIO_SINK@")[1]
        check("Ton: nach Abziehen Stereo-Ausgang", "analog-stereo" in text and "alsa_output.pci" in text)
        text = vm.sh(user + "wpctl get-volume @DEFAULT_AUDIO_SINK@")[1]
        check("Ton: nicht stumm", "MUTED" not in text, text)
        vm.sh("grep -r . /etc/wireplumber/wireplumber.conf.d/ | head -n 5; journalctl -b | grep -i wireplumber | tail -n 15")
        if not vm.wait_for("ping -c1 -W2 dl.flathub.org > /dev/null || wget -q --spider https://dl.flathub.org/repo/flathub.flatpakrepo", 120):
            check("Internet im Testlauf", False)

        # Store in der Oberflaeche: ein Balken, Teile, Abbrechen
        vm.sh(start + "--unit=syz-laden syz-store")
        vm.see("Firefox", timeout=60)
        time.sleep(5)
        vm.photo("store")
        vm.press_button("#2dd4bf", minx=250)
        shown = vm.see("Teil", timeout=120, pause=2)
        vm.photo("store-laeuft")
        check("Store zeigt Teile und Prozent", shown)
        vm.click("Abbrechen", timeout=30)
        time.sleep(12)
        vm.photo("store-abgebrochen")
        check("Store: Abbrechen beendet die Installation", vm.sh("pgrep -f syz-flatpak")[0] != 0)
        check("Store: keine Fehlermeldung nach Abbruch", not vm.find("fehlgeschlagen")[0])
        vm.sh(user + "systemctl --user stop syz-laden")

        flatpak = start + "--wait --pipe /usr/local/bin/syz-flatpak "
        code, text = vm.sh("(sleep 6; echo cancel; sleep 20) | " + flatpak + "org.gimp.GIMP", timeout=200)
        check("Flathub: Abbruch meldet Abbruch", code == 3, str(code))
        code, text = vm.sh(flatpak + "org.gnome.Calculator < /dev/null > /tmp/rechner.txt 2>&1; r=$?; tail -n 5 /tmp/rechner.txt; (exit $r)", timeout=1000)
        text = vm.sh("cat /tmp/rechner.txt", show=False)[1]
        values = [int(m.group(1)) for m in re.finditer(r"^SYZ \d+ \d+ (\d+)", text, re.M)]
        log("Fortschritt:", values[:5], "...", values[-5:], len(values))
        check("Flathub: Installation klappt", code == 0, str(code))
        check("Flathub: ein Balken, nur vorwaerts bis 100", values and values == sorted(values) and values[-1] == 100)

        code, text = vm.sh("(sleep 1; echo cancel; sleep 20) | /usr/local/sbin/syz-epic install", timeout=400)
        check("Epic: Abbruch beim Download", code == 3 or "SYZ-NOCANCEL" in text, str(code))
        code, text = vm.sh("/usr/local/sbin/syz-epic install < /dev/null > /tmp/epic.txt 2>&1; r=$?; grep -E '^SYZ' /tmp/epic.txt | tail -n 5; tail -n 8 /tmp/epic.txt; (exit $r)", timeout=900)
        check("Epic: Installation klappt", code == 0, str(code))
        check("Epic: Programm vorhanden", vm.sh("test -x /usr/bin/EpicGamesLauncher")[0] == 0)
        check("Epic: Aktualisierung laeuft durch", vm.sh("/usr/local/sbin/syz-epic update; r=$?; cat /var/lib/syz/epic.tag; (exit $r)", timeout=300)[0] == 0)
        code, text = vm.sh("/usr/local/sbin/syz-claude install < /dev/null > /tmp/claude.txt 2>&1; r=$?; grep -E '^SYZ' /tmp/claude.txt | tail -n 4; tail -n 8 /tmp/claude.txt; (exit $r)", timeout=900)
        check("Claude: Installation klappt", code == 0, str(code))
        check("Claude: Programm vorhanden", vm.sh("dpkg -s claude-desktop 2>&1 | grep -c 'Status: install ok installed'")[1].strip().endswith("1"))
        code, text = vm.sh("/usr/local/sbin/syz-claude remove < /dev/null > /tmp/claude2.txt 2>&1; r=$?; tail -n 5 /tmp/claude2.txt; (exit $r)", timeout=600)
        check("Claude: Entfernen klappt", code == 0 and vm.sh("dpkg -s claude-desktop 2>&1 | grep -c 'Status: install ok installed'")[1].strip().endswith("0"), str(code))
        code, text = vm.sh("/usr/local/sbin/syz-chatgpt install < /dev/null > /tmp/chatgpt.txt 2>&1; r=$?; grep -E '^SYZ' /tmp/chatgpt.txt | tail -n 4; tail -n 8 /tmp/chatgpt.txt; (exit $r)", timeout=900)
        check("ChatGPT: Installation klappt", code == 0, str(code))
        pkg = r"sed -n 's/^PACKAGE = \"\(.*\)\"/\1/p' /usr/local/sbin/syz-chatgpt"
        check("ChatGPT: Programm vorhanden", vm.sh("dpkg -s $(" + pkg + ") 2>&1 | grep -c 'Status: install ok installed'")[1].strip().endswith("1"))
        code, text = vm.sh("/usr/local/sbin/syz-chatgpt remove < /dev/null > /tmp/chatgpt2.txt 2>&1; r=$?; tail -n 5 /tmp/chatgpt2.txt; (exit $r)", timeout=600)
        check("ChatGPT: Entfernen klappt", code == 0, str(code))
        vm.sh("systemctl list-timers --no-pager | grep -E 'epic|flatpak'")
        vm.sh(start + "--unit=syz-laden2 syz-store")
        vm.see("Firefox", timeout=60)
        vm.click("Spiele", which=0, minx=250)
        time.sleep(4)
        vm.photo("store-spiele")
    finally:
        vm.stop()


def main():
    try:
        extract_kernel()
        if MODE == "live":
            live()
        else:
            uefi = MODE == "uefi"
            password = PASSWORD if uefi else ""
            disk = install(uefi, password)
            inspect_disk(disk, uefi)
            installed(disk, uefi, password)
    except (Abort, subprocess.CalledProcessError, OSError, ValueError, IndexError) as error:
        check("Testlauf vollstaendig", False, repr(error))
    log("===== Ergebnis", MODE)
    for name, ok in results:
        print("OK    " if ok else "FEHLER", name)
    return 0 if results and all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
