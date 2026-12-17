"""A leased, local Windows listener. No recordings or transcript files."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
from collections import deque


class Listener:
    def __init__(self):
        self.lock = threading.RLock()
        self.worker = None
        self.events = deque(maxlen=6)
        self.owner = ""
        self.until = 0.0

    def close(self):
        with self.lock:
            worker, self.worker = self.worker, None
            self.events.clear()
            self.owner = ""
            if worker:
                if worker.poll() is None:
                    worker.kill()
                worker.wait(timeout=3)
                worker.stdout.close()

    def _read(self, worker):
        for line in worker.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                if worker is not self.worker:
                    return
                self.events.append(event)

    def _watch(self, worker):
        while True:
            time.sleep(2)
            with self.lock:
                if worker is not self.worker:
                    return
                if time.monotonic() >= self.until:
                    self.close()
                    return

    def action(self, data):
        with self.lock:
            cmd = data.get("cmd")
            if cmd == "start":
                if os.name != "nt" or data.get("approved") is not True:
                    raise ValueError("Enable local Windows listening first.")
                if self.worker and self.worker.poll() is None:
                    raise ValueError("Another tab is already listening.")
                self.close()
                exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                worker = self.worker = subprocess.Popen(
                    [str(exe), "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_name("wake.ps1")),
                     "-OwnerPid", str(os.getpid())] + (["-Dictate"] if data.get("dictate") is True else []), stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, encoding="utf8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
                self.owner = secrets.token_hex(16)
                self.until = time.monotonic()+25
                for fn in (self._read, self._watch):
                    threading.Thread(target=fn, args=(worker,), daemon=True).start()
                return {"owner": self.owner}
            if not self.worker or data.get("owner") != self.owner:
                raise ValueError("Local voice session ended.")
            if cmd == "stop":
                self.close()
                return {"stopped": True}
            if cmd != "poll":
                raise ValueError("Unknown voice action.")
            if self.worker.poll() is not None:
                self.close()
                raise ValueError("Listener ended. Check the Windows speech language, microphone and script policy.")
            self.until = time.monotonic()+25
            events = list(self.events)
            self.events.clear()
            return {"events": events}
