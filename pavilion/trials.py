"""Run Pavilion Mini against an explicitly selected loopback model."""
import argparse
import json
from pathlib import Path

from .agent import Agent
from .benchmark import TASKS, finish, start


def run(folder, port, model, seconds=300, *, connections=None, connection="", auto=False):
    folder.mkdir(parents=True, exist_ok=False)
    for task in TASKS:
        trial = folder / task
        from .adaptive import initial
        first = initial(TASKS[task].prompt, "code")[0] if auto else model
        settings = "auto-compact-6" if auto else "compact-retrieve-16"
        info = start(trial, task, "Pavilion", first, settings, seconds)
        agent = Agent(Path(info["project"]), trial / "state", local_port=port)
        try:
            if connections is not None:
                agent.connections = connections
            identifier = agent.start(info["prompt"], "code", "connected" if connections else "local",
                                     model, connections is not None, connection=connection,
                                     profile="compact", options={"seconds": seconds, "retrieve": True,
                                        "autoModel": auto, "calls": 6 if auto else 16})
            agent.worker.join(seconds)
            if agent.worker.is_alive() and agent.run_id == identifier:
                agent.stop(identifier)
        finally:
            agent.shutdown()
        record = agent.store.get(identifier)
        export = trial / "run.json"
        export.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tree = Path(record["worktree"]) if record["worktree"] else None
        receipt = finish(trial, submission=tree, pavilion_run=export)
        yield {"task": task, "status": record["status"], "accepted": receipt["accepted"],
               "seconds": receipt["seconds"], "metrics": record["metrics"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or not 1 <= args.seconds <= 7200:
        parser.error("Choose a valid port and 1 to 7200 seconds per task.")
    for result in run(args.folder, args.port, args.model, args.seconds):
        print(json.dumps(result), flush=True)
