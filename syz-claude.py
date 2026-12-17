#!/usr/bin/python3 -I
"""Claude (Desktop-App) installieren und entfernen (laeuft als root).

syz-claude install   Ausgabe "SYZ <Teil> 2 <Gesamtprozent>", nicht abbrechbar
syz-claude remove
Die App kommt aus der offiziellen Paketquelle von Anthropic, Updates laufen ueber die normalen Systemupdates.
Rueckgabe: 0 fertig, 1 Fehler.
"""
import fcntl
import os
import subprocess
import sys

PACKAGE = "claude-desktop"
KEY_URL = "https://downloads.claude.ai/claude-desktop/key.asc"
KEY = "/usr/share/keyrings/claude-desktop-archive-keyring.asc"
LIST = "/etc/apt/sources.list.d/claude-desktop.list"
LINE = ("deb [arch=amd64,arm64 signed-by=" + KEY + "] "
        "https://downloads.claude.ai/claude-desktop/apt/stable stable main\n")
LOCK = "/run/lock/syz-claude.lock"
APT = ["apt-get", "-o", "DPkg::Lock::Timeout=900"]
ENV = dict(os.environ, DEBIAN_FRONTEND="noninteractive")


def say(part, percent):
    print("SYZ %d 2 %d" % (part, percent), flush=True)


def status_percent(line, seen_download):
    """Eine Zeile von APT::Status-Fd in 0..100 umrechnen."""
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


def install():
    print("SYZ-NOCANCEL", flush=True)
    say(1, 0)
    result = subprocess.run(["wget", "-q", "--tries=3", "--timeout=60", "-O", KEY, KEY_URL])
    if result.returncode != 0:
        raise RuntimeError("Der Server von Anthropic ist nicht erreichbar.")
    with open(LIST, "w") as f:
        f.write(LINE)
    say(1, 40)
    subprocess.run(["dpkg", "--configure", "-a"], check=False)
    if subprocess.run(APT + ["update"], env=ENV).returncode != 0:
        raise RuntimeError("Die Paketliste konnte nicht geladen werden.")
    say(2, 10)
    read_end, write_end = os.pipe()
    process = subprocess.Popen(
        APT + ["-o", "APT::Status-Fd=%d" % write_end, "install", "-y", PACKAGE],
        pass_fds=(write_end,), env=ENV, stdin=subprocess.DEVNULL)
    os.close(write_end)
    seen_download, best = False, 0
    with os.fdopen(read_end, errors="replace") as status:
        for line in status:
            seen_download = seen_download or line.startswith("dlstatus:")
            value = status_percent(line, seen_download)
            if value is not None:
                best = max(best, min(100, 10 + value * 9 // 10))
                say(2, best)
    if process.wait() != 0:
        raise RuntimeError("Die Installation ist fehlgeschlagen.")
    say(2, 100)


def remove():
    if subprocess.run(APT + ["purge", "-y", PACKAGE], env=ENV).returncode != 0:
        raise RuntimeError("Das Entfernen ist fehlgeschlagen.")
    for path in (LIST, KEY):
        try:
            os.remove(path)
        except OSError:
            pass


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action not in ("install", "remove"):
        print("Aufruf: syz-claude install|remove")
        return 1
    try:
        with open(LOCK, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            install() if action == "install" else remove()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
