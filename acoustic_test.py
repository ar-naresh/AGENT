"""Opt-in acoustic test. Prints event types only."""
import subprocess, time, os
from pavilion.listener import Listener

def speak(text):
    exe=os.path.join(os.environ["SystemRoot"],"System32","WindowsPowerShell","v1.0","powershell.exe")
    subprocess.run([exe,"-NoProfile","-NonInteractive","-Command",
        "Add-Type -AssemblyName System.Speech; $s=[System.Speech.Synthesis.SpeechSynthesizer]::new(); $s.Speak('"+text+"'); $s.Dispose()"],check=True,timeout=8)

if __name__=="__main__":
    listener=Listener()
    try:
        owner=listener.action(dict(cmd="start",approved=True,dictate=True))["owner"]
        end=time.monotonic()+25
        while time.monotonic()<end:
            for event in listener.action(dict(cmd="poll",owner=owner))["events"]:
                kind=event["kind"]
                print(kind,flush=True)
                if kind=="dictating": speak("Open calculator")
                if kind=="miss": raise SystemExit("No clear words")
                if kind=="wake": speak("Open calculator")
                if kind=="transcript":
                    print("command matched",event["text"].lower().strip(". ")=="open calculator")
                    raise SystemExit
            time.sleep(.1)
        raise SystemExit("No matching acoustic sequence within 25 seconds")
    finally:
        listener.close()
