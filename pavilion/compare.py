"""Score paired agent runs using independent acceptance results."""
from __future__ import annotations

import csv
from pathlib import Path
from statistics import median


def compare(file: Path) -> dict:
    required = {"task", "agent", "accepted", "regressions", "seconds", "interventions"}
    table = {}
    with file.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not required <= set(reader.fieldnames or []):
            raise ValueError("CSV headers must include task, agent, accepted, regressions, seconds and interventions.")
        for index, row in enumerate(reader, 2):
            task, agent = ((row[field] or "").strip() for field in ("task", "agent"))
            try:
                accepted, regressions, interventions = (int(row[field]) for field in ("accepted", "regressions", "interventions"))
                seconds = float(row["seconds"])
                if accepted not in (0, 1) or min(regressions, interventions, seconds) < 0 or not 0 <= seconds < float("inf"):
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError(f"Invalid outcome values on row {index}.") from None
            if not task or not agent or agent in table.setdefault(task, {}):
                raise ValueError(f"Missing or duplicate task and agent pair on row {index}.")
            table[task][agent] = (accepted, regressions, interventions, seconds)
    agents = sorted({agent for task in table.values() for agent in task})
    if len(agents) < 2 or not table or any(set(results) != set(agents) for results in table.values()):
        raise ValueError("Provide a complete paired result for each agent on every task.")
    summaries = {}
    for agent in agents:
        results = [task[agent] for task in table.values()]
        summaries[agent] = {
            "accepted": sum(item[0] for item in results),
            "regressions": sum(item[1] for item in results),
            "interventions": sum(item[2] for item in results),
            "median_seconds": median(item[3] for item in results),
        }
    matchups = []
    for index, left in enumerate(agents):
        for right in agents[index + 1:]:
            scores = [(results[left][0], results[right][0]) for results in table.values()]
            matchups.append({
                "first": left, "second": right,
                "first_accepted_only": sum(a > b for a, b in scores),
                "second_accepted_only": sum(b > a for a, b in scores),
                "ties": sum(a == b for a, b in scores),
            })
    return {"tasks": len(table), "agents": summaries, "paired_acceptance": matchups}
