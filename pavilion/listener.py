"""A leased, local Windows listener. No recordings or transcript files."""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time


LANGUAGE_RE = re.compile(r"^(?:auto|[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?)$")


def _ps_exe() -> Path:
    return Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def _validate_language(value: object) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not LANGUAGE_RE.fullmatch(value.strip()):
        raise ValueError("Choose a valid speech language tag.")
    return value.strip()


class Listener:
    def __init__(self):
        self.lock = threading.RLock()
        self.worker = None
        self.reader = None
        self.err_reader = None
        self.events = deque(maxlen=12)
        self.stderr_lines = deque(maxlen=8)
        self.owner = ""
        self.until = 0.0

    def close(self):
        with self.lock:
            worker, self.worker = self.worker, None
            self.reader = None
            self.err_reader = None
            self.events.clear()
            self.stderr_lines.clear()
            self.owner = ""
            if worker:
                if worker.poll() is None:
                    worker.kill()
                worker.wait(timeout=3)
                if worker.stdout:
                    worker.stdout.close()
                if worker.stderr:
                    worker.stderr.close()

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

    def _read_err(self, worker):
        if not worker.stderr:
            return
        for line in worker.stderr:
            text = line.strip()
            if not text:
                continue
            with self.lock:
                if worker is not self.worker:
                    return
                self.stderr_lines.append(text[:240])

    def _watch(self, worker):
        while True:
            time.sleep(2)
            with self.lock:
                if worker is not self.worker:
                    return
                if time.monotonic() >= self.until:
                    self.close()
                    return

    def diagnose(self, language: str = "") -> dict:
        if os.name != "nt":
            raise ValueError("Windows speech diagnostics are only available on Windows.")
        lang = _validate_language(language)
        cmd = [
            str(_ps_exe()), "-NoProfile", "-NonInteractive", "-File",
            str(Path(__file__).with_name("wake.ps1")), "-Diagnose",
        ]
        if lang:
            cmd.extend(["-Language", lang])
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf8", errors="replace",
                timeout=12, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            raise ValueError("Windows microphone diagnostic timed out.") from None
        except OSError as exc:
            raise ValueError(f"Could not start Windows microphone diagnostic: {exc}") from None
        for line in reversed(proc.stdout.splitlines()):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("kind") in {"diagnostic", "error"}:
                return event
        detail = (proc.stderr or "").strip().splitlines()
        msg = detail[0][:240] if detail else "Windows speech diagnostic produced no result. Check PowerShell execution policy."
        return {"kind": "error", "ok": False, "code": "diagnostic_failed", "text": msg}

    def action(self, data):
        with self.lock:
            cmd = data.get("cmd")
            if cmd == "diagnose":
                if data.get("approved") is not True:
                    raise ValueError("Confirm the local microphone diagnostic first.")
                if self.worker and self.worker.poll() is None:
                    raise ValueError("Stop listening before running the microphone diagnostic.")
                return self.diagnose(data.get("language", ""))
            if cmd == "start":
                if os.name != "nt" or data.get("approved") is not True:
                    raise ValueError("Enable local Windows listening first.")
                if self.worker and self.worker.poll() is None:
                    raise ValueError("Another tab is already listening.")
                lang = _validate_language(data.get("language", ""))
                self.close()
                args = [
                    str(_ps_exe()), "-NoProfile", "-NonInteractive", "-File",
                    str(Path(__file__).with_name("wake.ps1")), "-OwnerPid", str(os.getpid()),
                ]
                if data.get("dictate") is True:
                    args.append("-Dictate")
                if lang:
                    args.extend(["-Language", lang])
                worker = self.worker = subprocess.Popen(
                    args, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, encoding="utf8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self.owner = secrets.token_hex(16)
                self.until = time.monotonic() + 25
                reader = self.reader = threading.Thread(target=self._read, args=(worker,), daemon=True)
                reader.start()
                err_reader = self.err_reader = threading.Thread(target=self._read_err, args=(worker,), daemon=True)
                err_reader.start()
                threading.Thread(target=self._watch, args=(worker,), daemon=True).start()
                return {"owner": self.owner}
            if not self.worker or data.get("owner") != self.owner:
                raise ValueError("Local voice session ended.")
            if cmd == "stop":
                self.close()
                return {"stopped": True}
            if cmd != "poll":
                raise ValueError("Unknown voice action.")
            exited = self.worker.poll() is not None
            if exited and (self.reader is not None or self.err_reader is not None):
                reader, err_reader = self.reader, self.err_reader
                self.lock.release()
                try:
                    if reader is not None:
                        reader.join(0.5)
                    if err_reader is not None:
                        err_reader.join(0.5)
                finally:
                    self.lock.acquire()
            if self.worker is None or data.get("owner") != self.owner:
                raise ValueError("Local voice session ended.")
            events = list(self.events)
            self.events.clear()
            if events:
                self.until = time.monotonic() + 25
                return {"events": events}
            if exited:
                err_tail = " ".join(self.stderr_lines).strip()
                self.close()
                if err_tail:
                    raise ValueError(f"Listener ended: {err_tail[:240]}")
                raise ValueError("Listener ended. Check the Windows speech language, microphone and script policy.")
            self.until = time.monotonic() + 25
            return {"events": []}
