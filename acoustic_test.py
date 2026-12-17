"""Opt-in acoustic test. Prints event types and diagnostic details only."""
import os
import subprocess
import time
from pavilion.listener import Listener


def speak(text):
    exe = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    subprocess.run(
        [
            exe, "-NoProfile", "-NonInteractive", "-Command",
            "Add-Type -AssemblyName System.Speech; $s=[System.Speech.Synthesis.SpeechSynthesizer]::new(); "
            "$s.Volume=100; $s.Speak('" + text + "'); $s.Dispose()",
        ],
        check=True, timeout=8,
    )


if __name__ == "__main__":
    listener = Listener()
    try:
        owner = listener.action(dict(cmd="start", approved=True, dictate=True))["owner"]
        end = time.monotonic() + 25
        while time.monotonic() < end:
            for event in listener.action(dict(cmd="poll", owner=owner))["events"]:
                kind = event["kind"]
                print(kind, event.get("text", ""), flush=True)
                if kind == "dictating":
                    speak("Open calculator")
                elif kind == "error":
                    raise SystemExit(event.get("text") or "Speech error")
                elif kind == "miss":
                    diag = listener.action(dict(cmd="stop", owner=owner))
                    report = listener.action(dict(cmd="diagnose", approved=True))
                    raise SystemExit(f"No clear words ({event.get('detail', 'unknown')}, peak={event.get('peak_level')}). {report.get('text', '')}")
                elif kind == "wake":
                    speak("Open calculator")
                elif kind == "transcript":
                    print("command matched", event["text"].lower().strip(". ") == "open calculator")
                    raise SystemExit
            time.sleep(0.1)
        raise SystemExit("No matching acoustic sequence within 25 seconds")
    finally:
        listener.close()
