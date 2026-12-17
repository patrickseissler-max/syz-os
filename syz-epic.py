#!/usr/bin/python3 -I
"""Epic Games Launcher installieren, entfernen und aktualisieren (laeuft als root).

syz-epic install   Ausgabe "SYZ <Teil> 2 <Gesamtprozent>", Abbruch nur im Teil 1
                   ueber die Zeile "cancel" auf der Standardeingabe
syz-epic remove
syz-epic update    installiert nur, wenn Epic eine neuere Version anbietet
Rueckgabe: 0 fertig, 1 Fehler, 3 abgebrochen.
"""
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

URL = ("https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/"
       "installer/download/EpicGamesLauncher-x86_64.deb")
PACKAGE = "epic-games-launcher"
STATE = "/var/lib/syz/epic.tag"
LOCK = "/run/lock/syz-epic.lock"
CACHE = "/var/cache/apt/archives"
APT = ["apt-get", "-o", "DPkg::Lock::Timeout=900"]
cancelled = threading.Event()


def say(part, percent):
    print("SYZ %d 2 %d" % (part, percent), flush=True)


def parse_headers(text):
    """Groesse und Kennung der letzten Antwort (nach allen Weiterleitungen)."""
    size, tag = 0, ""
    for line in text.splitlines():
        name, _, value = line.strip().partition(":")
        name, value = name.lower(), value.strip()
        if name == "content-length" and value.isdigit():
            size = int(value)
        elif name in ("etag", "last-modified") and value and (name == "etag" or not tag):
            tag = value
    return size, tag


def remote():
    result = subprocess.run(["wget", "--spider", "-S", "--tries=3", "--timeout=30", URL],
                            capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    if result.returncode != 0:
        raise RuntimeError("Der Server von Epic ist nicht erreichbar.")
    return parse_headers(result.stderr)


def listen():
    # Direkt vom Dateideskriptor lesen: ein wartender Hintergrundfaden darf das Beenden nicht stoeren
    data = b""
    while True:
        chunk = os.read(0, 100)
        if not chunk:
            return
        data += chunk
        if b"cancel\n" in data:
            cancelled.set()
            return


def download(path, size, report):
    """Laedt die Datei; liefert False bei Abbruch."""
    process = subprocess.Popen(["wget", "-q", "--tries=3", "--timeout=60", "-O", path, URL])
    try:
        while process.poll() is None:
            if cancelled.wait(0.3):
                return False
            if size and os.path.exists(path):
                report(min(100, os.path.getsize(path) * 100 // size))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    if cancelled.is_set():
        return False
    if process.returncode != 0:
        raise RuntimeError("Der Download ist fehlgeschlagen.")
    return True


def status_percent(line, seen_download):
    """Eine Zeile von APT::Status-Fd in 0..100 fuer den Installationsteil umrechnen."""
    fields = line.split(":")
    if len(fields) < 3 or fields[0] not in ("dlstatus", "pmstatus"):
        return None
    try:
        value = float(fields[2])
    except ValueError:
        return None
    if fields[0] == "dlstatus":
        return int(value / 2)
    return int(50 + value / 2) if seen_download else int(value)


def apt_install(deb, report, extra=()):
    subprocess.run(["dpkg", "--configure", "-a"], check=False)
    subprocess.run(APT + ["update"], check=False)
    read_end, write_end = os.pipe()
    process = subprocess.Popen(
        APT + ["-o", "APT::Status-Fd=%d" % write_end, "install", "-y", *extra, deb],
        pass_fds=(write_end,), env=dict(os.environ, DEBIAN_FRONTEND="noninteractive"),
        stdin=subprocess.DEVNULL)
    os.close(write_end)
    seen_download, best = False, 0
    with os.fdopen(read_end, errors="replace") as status:
        for line in status:
            seen_download = seen_download or line.startswith("dlstatus:")
            value = status_percent(line, seen_download)
            if value is not None and report:
                best = max(best, min(100, value))
                report(best)
    if process.wait() != 0:
        raise RuntimeError("Die Installation ist fehlgeschlagen.")


def field(deb, name):
    return subprocess.run(["dpkg-deb", "-f", deb, name], capture_output=True, text=True, check=True).stdout.strip()


def installed_version():
    result = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", PACKAGE],
                            capture_output=True, text=True)
    status, _, version = result.stdout.partition(" ")
    return version.strip() if status == "installed" else ""


def newer(new, old):
    """Neuere Versionsnummer, oder gleiche Nummer mit anderem Bau-Kennzeichen."""
    if new == old:
        return False
    number = lambda v: v.split("+")[0]
    older = subprocess.run(["dpkg", "--compare-versions", number(new), "lt", number(old)]).returncode == 0
    return not older


def remember(tag):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        f.write(tag + "\n")


def known():
    try:
        with open(STATE) as f:
            return f.read().strip()
    except OSError:
        return ""


def fetch_and_install(update):
    size, tag = remote()
    if update and tag and tag == known():
        return 0
    os.makedirs(CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="syz-epic-", dir=CACHE) as folder:
        os.chmod(folder, 0o755)
        deb = os.path.join(folder, PACKAGE + ".deb")
        last = [-1]

        def part_one(percent):
            if percent != last[0]:
                last[0] = percent
                say(1, percent * 7 // 10)

        say(1, 0)
        if not download(deb, size, part_one):
            return 3
        if field(deb, "Package") != PACKAGE:
            raise RuntimeError("Die heruntergeladene Datei ist nicht der Epic Games Launcher.")
        extra = ()
        if update:
            old, new = installed_version(), field(deb, "Version")
            if not newer(new, old):
                remember(tag)
                return 0
            extra = ("--allow-downgrades",)
        print("SYZ-NOCANCEL", flush=True)
        say(2, 70)
        apt_install(deb, lambda p: say(2, 70 + p * 3 // 10), extra)
    remember(tag)
    say(2, 100)
    return 0


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action not in ("install", "remove", "update"):
        print("Aufruf: syz-epic install|remove|update")
        return 1
    if action == "update" and not installed_version():
        return 0
    if action == "install":
        threading.Thread(target=listen, daemon=True).start()
    try:
        with open(LOCK, "w") as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if cancelled.is_set():
                        return 3
                    time.sleep(1)
            if action == "remove":
                os.execvpe(APT[0], APT + ["remove", "-y", PACKAGE],
                           dict(os.environ, DEBIAN_FRONTEND="noninteractive"))
            return fetch_and_install(action == "update")
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
