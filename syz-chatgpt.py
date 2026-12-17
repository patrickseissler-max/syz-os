#!/usr/bin/python3 -I
"""ChatGPT (Desktop-App von OpenAI) installieren und entfernen (laeuft als root).

syz-chatgpt install   Ausgabe "SYZ <Teil> 2 <Gesamtprozent>", nicht abbrechbar
syz-chatgpt remove
Rueckgabe: 0 fertig, 1 Fehler.
"""
import fcntl
import os
import subprocess
import sys
import tempfile

URL = "https://persistent.oaistatic.com/codex-app-prod/linux/deb/latest/chatgpt_amd64.deb"
PACKAGE = "CHATGPTPAKET"
LOCK = "/run/lock/syz-chatgpt.lock"
CACHE = "/var/cache/apt/archives"
APT = ["apt-get", "-o", "DPkg::Lock::Timeout=900"]
ENV = dict(os.environ, DEBIAN_FRONTEND="noninteractive")


def say(part, percent):
    print("SYZ %d 2 %d" % (part, percent), flush=True)


def size_of(url):
    result = subprocess.run(["wget", "--spider", "-S", "--tries=3", "--timeout=30", url],
                            capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    if result.returncode != 0:
        raise RuntimeError("Der Server von OpenAI ist nicht erreichbar.")
    size = 0
    for line in result.stderr.splitlines():
        name, _, value = line.strip().partition(":")
        if name.lower() == "content-length" and value.strip().isdigit():
            size = int(value.strip())
    return size


def status_percent(line, seen_download):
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
    size = size_of(URL)
    os.makedirs(CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="syz-chatgpt-", dir=CACHE) as folder:
        os.chmod(folder, 0o755)
        deb = os.path.join(folder, "chatgpt.deb")
        process = subprocess.Popen(["wget", "-q", "--tries=3", "--timeout=60", "-O", deb, URL])
        last = -1
        while process.poll() is None:
            if size and os.path.exists(deb):
                percent = min(100, os.path.getsize(deb) * 100 // size) * 7 // 10
                if percent != last:
                    last = percent
                    say(1, percent)
            try:
                process.wait(0.3)
            except subprocess.TimeoutExpired:
                pass
        if process.returncode != 0:
            raise RuntimeError("Der Download ist fehlgeschlagen.")
        subprocess.run(["dpkg", "--configure", "-a"], check=False)
        subprocess.run(APT + ["update"], env=ENV, check=False)
        say(2, 70)
        read_end, write_end = os.pipe()
        apt = subprocess.Popen(
            APT + ["-o", "APT::Status-Fd=%d" % write_end, "install", "-y", deb],
            pass_fds=(write_end,), env=ENV, stdin=subprocess.DEVNULL)
        os.close(write_end)
        seen_download, best = False, 0
        with os.fdopen(read_end, errors="replace") as status:
            for line in status:
                seen_download = seen_download or line.startswith("dlstatus:")
                value = status_percent(line, seen_download)
                if value is not None:
                    best = max(best, min(100, 70 + value * 3 // 10))
                    say(2, best)
        if apt.wait() != 0:
            raise RuntimeError("Die Installation ist fehlgeschlagen.")
    say(2, 100)


def remove():
    if subprocess.run(APT + ["purge", "-y", PACKAGE], env=ENV).returncode != 0:
        raise RuntimeError("Das Entfernen ist fehlgeschlagen.")


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action not in ("install", "remove"):
        print("Aufruf: syz-chatgpt install|remove")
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
