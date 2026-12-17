"""Run independent NVIDIA trials. Credentials stay in process memory."""
import getpass
import json
import os
from pathlib import Path
import sys
import time

from .adaptive import AdaptiveModel, MINI
from .connections import Connections
from .provider import ProviderError
from .trials import run


def main():
    folder = Path(sys.argv[1])
    if folder.exists():
        raise SystemExit("Choose a fresh trial directory.")
    connections = Connections()
    key = os.environ.get("NVIDIA_API_KEY") or getpass.getpass("NVIDIA key: ")
    entry = connections.add({"preset": "nvidia", "key": key})
    prompt = "Identify the race condition in a non-atomic read-modify-write. Reply in one sentence."
    adapter = AdaptiveModel(MINI, entry, prompt, "chat")
    adapter.output_limit = 512
    adapter.timeout = 25
    for attempt in range(0 if "--skip-probe" in sys.argv[2:] else 2):
        started = time.monotonic()
        print(adapter.model, adapter.effort, flush=True)
        try:
            answer = adapter.complete([{"role":"user","content":prompt}], [])
        except ProviderError as error:
            print(str(error), round(time.monotonic()-started, 2), flush=True)
            if adapter.fallback(error):
                continue
            if "401" in str(error) or "403" in str(error) or "rate-limited" in str(error):
                return
            break
        print("Nonempty response", bool(answer.get("content")), adapter.last_usage,
              round(time.monotonic()-started, 2), flush=True)
        break
    for score in run(folder, None, MINI, 120, connections=connections, connection=entry.id, auto=True):
        print(json.dumps(score), flush=True)
        record = json.loads((folder / score["task"] / "run.json").read_text(encoding="utf8"))
        print([e["message"] for e in record["events"] if e["message"].startswith("Auto")], flush=True)
        if "rate-limited" in record["answer"]:
            break


if __name__ == "__main__":
    main()
