#!/usr/bin/python3
"""Installiert ein Programm von Flathub und meldet einen einzigen Fortschritt.

Ausgabe je Zeile: "SYZ <Teil> <Teile> <Gesamtprozent>".
Die Zeile "cancel" auf der Standardeingabe bricht ab.
Rueckgabe: 0 fertig, 1 Fehler, 3 abgebrochen.
"""
import os
import sys
import threading

import gi

gi.require_version("Flatpak", "1.0")
from gi.repository import Flatpak, Gio, GLib  # noqa: E402


def overall(sizes, done, percent):
    """Fortschritt ueber alle Teile, nach Downloadgroesse gewichtet.

    sizes: Groessen aller Teile, done: Zahl der fertigen Teile,
    percent: Fortschritt des laufenden Teils.
    """
    weights = [max(s, 1) for s in sizes] or [1]
    if not any(s > 0 for s in sizes):
        weights = [1] * len(weights)
    finished = sum(weights[:done])
    current = weights[done] if done < len(weights) else 0
    return min(100, int((finished + current * percent / 100) * 100 / sum(weights)))


class Job:
    def __init__(self, cancellable=None):
        self.sizes, self.started, self.total = [], 0, 0
        self.cancellable = cancellable

    def say(self, percent):
        count = max(len(self.sizes), self.started, 1)
        sizes = self.sizes + [0] * (count - len(self.sizes))
        value = overall(sizes, max(self.started - 1, 0), percent)
        self.total = max(self.total, value)
        print("SYZ %d %d %d" % (max(self.started, 1), count, self.total), flush=True)

    def ready(self, transaction):
        operations = [o for o in transaction.get_operations()
                      if not (hasattr(o, "get_is_skipped") and o.get_is_skipped())]
        self.sizes = [o.get_download_size() for o in operations]
        self.say(0)
        return True

    def new_operation(self, transaction, operation, progress):
        self.started += 1
        progress.set_update_frequency(300)
        progress.connect("changed", lambda p: self.say(p.get_progress()))
        self.say(0)

    def failed(self, transaction, operation, error, details):
        print(error.message, flush=True)
        if self.cancellable is not None and self.cancellable.is_cancelled():
            return False
        # Nebensachen (Sprachpakete, Grafik-Zusaetze) duerfen fehlschlagen, das Programm selbst nicht.
        # "details" kommt in Python nicht brauchbar an, deshalb entscheidet die Art des Teils.
        # Fehlt eine noetige Laufzeit, meldet Flatpak danach auch beim Programm einen Fehler.
        return not operation.get_ref().startswith("app/")


def listen(cancellable):
    # Direkt vom Dateideskriptor lesen: ein wartender Hintergrundfaden darf das Beenden nicht stoeren
    data = b""
    while True:
        chunk = os.read(0, 100)
        if not chunk:
            return
        data += chunk
        if b"cancel\n" in data:
            cancellable.cancel()
            return


def main():
    if len(sys.argv) != 2:
        print("Aufruf: syz-flatpak <Programmkennung>")
        return 1
    cancellable = Gio.Cancellable()
    threading.Thread(target=listen, args=(cancellable,), daemon=True).start()
    job = Job(cancellable)
    try:
        installation = Flatpak.Installation.new_system(cancellable)
        transaction = Flatpak.Transaction.new_for_installation(installation, cancellable)
        transaction.add_default_dependency_sources()
        transaction.connect("ready", job.ready)
        transaction.connect("new-operation", job.new_operation)
        transaction.connect("operation-error", job.failed)
        transaction.connect("choose-remote-for-ref", lambda *_: 0)
        transaction.connect("add-new-remote", lambda *_: True)
        transaction.add_install("flathub", "app/%s/x86_64/stable" % sys.argv[1], None)
        transaction.run(cancellable)
    except GLib.Error as error:
        if cancellable.is_cancelled():
            return 3
        if error.matches(Flatpak.error_quark(), Flatpak.Error.ALREADY_INSTALLED):
            return 0
        print(error.message, flush=True)
        return 1
    print("SYZ %d %d 100" % (max(job.started, 1), max(job.started, 1)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
