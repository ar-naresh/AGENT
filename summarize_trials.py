from pathlib import Path
import json
from grade_challenges import grade

rows = []
lines = ["""# Repository trials · 17 December 2026

Each project ran in a fresh Git repository. Each task required two output files. Results are scored by independent checks on those outputs. The 180-second trial target includes model calls. Wall time excludes project setup. Runs overlapped, so timings include variable load and remote queueing.

- **Freight** combines versioned parcel scans with a billing query. Six checks cover cancellation order, revision ties, empty hubs, rounding and sorting.
- **Shifts** repairs overlapping time intervals and roster totals. Six checks cover chained and nested intervals, clipping, open ends, duplicate starts and idle workers.
- **Release** follows a manifest and aliases across nine files. Two checks cover priority-based topological ordering and owner lists. The output order must reconsider every ready node after each emission.
- **Returns** joins versioned credits to shop balances. Six checks cover cancelled revisions, caps, zero balances, empty credit histories and ties. Pavilion first saw this project in round 2.

Pavilion used real worktree edits. Codex CLI (default model, ephemeral read-only) and Antigravity CLI (Gemini 4 Hydrogen High) read projects and returned JSON for the harness to materialize. Tool counts differ by client. For Pavilion they count tool and change events, excluding automatic retrieval. Codex counts completed command executions. Antigravity did not report a count. Passing output checks does not establish tool invocation parity.

## Results

| Agent / round | Project | Checks | Run | Seconds | Input + output | Tools |
|---|---|---:|---|---:|---:|---:|"""]
for agent,folder in [('Codex','complex-1/codex'),('Antigravity','complex-1/agy'),('Pavilion baseline','complex-1/pavilion'),('Pavilion revision','complex-2/pavilion'),('Pavilion round 3','complex-3/pavilion'),('Pavilion round 4','complex-4/pavilion'),('Pavilion final','complex-5/pavilion')]:
 total=passed=seconds=tokens=0
 complete=True
 for task in ['freight','shifts','release','returns']:
    d=Path('..')/folder/task
    if not (d/'metrics.json').exists():continue
    m=json.loads((d/'metrics.json').read_text(encoding='utf8'))
    usage=m.get('usage',{})
    try:
        scores=grade(task,json.loads((d/'outputs.json').read_text(encoding='utf8')))
        score=f'{sum(scores)}/{len(scores)}'
        ok=all(scores) and m['scoped']
    except Exception:
        ok=False
        score='Invalid output'
    total+=1
    passed+=int(ok)
    seconds+=m['seconds']
    count=usage.get('input',usage.get('input_tokens',0))+usage.get('output',usage.get('output_tokens',0))
    full=bool(count) and usage.get('reported')==usage.get('calls')
    tokens+=count
    complete &= full
    line=[agent,task,score,m['status'],m['seconds'],count if full else (f'{count} partial' if count else 'Unknown'),m.get('tools') if m.get('tools')!=None else 'Unknown']
    lines.append('| '+' | '.join(map(str,line))+' |')
    rows.append(dict(agent=agent,task=task,passed=ok,checks=score,**m))
 summary=f'{agent} | **{passed}/{total} projects** | | | {seconds:.2f} | {tokens:,}'+('' if complete else ' partial')
 print(summary)
 lines.append('| '+summary+' | |')
lines.append("""
## Interpretation

A project passes when all its output checks pass and the recorded scope is clean. A failed run may leave unchanged starter code that happens to satisfy an individual check. SQL is evaluated against in-memory fixtures with restricted SQLite operations and a computation limit. Token totals are the clients' input plus output counters. Cache treatment differs. Missing provider usage is never estimated. No bill or reliable per-request price was available.

Rounds are reported separately. The first three tasks informed the compact routing, batch editing and priority guidance. Round 2 used the fourth as a holdout. Rounds 3, 4 and 5 are retests on known tasks. Round 4 adds a SELECT-only output correction and low reasoning on short, explicitly named files. Round 5 adds a local compilation check for standalone SQLite queries using simple table declarations. Missing external views are intentionally skipped. Compilation does not guarantee correct results. Keep these comparisons separate from first-attempt results. The fourth project in round 2 was unseen by Pavilion, although competitors had already run it. These projects are synthetic and small, largely SQLite, and cannot establish broad superiority or a repeatable speed advantage.

## Reproduction

Run from PavilionAgent using Python and Git. Use a different new destination per run. The NVIDIA runner prompts for a key without echoing it. It also supports NVIDIA_API_KEY. The Codex runner requires codex.cmd on PATH. The Google runner expects an authenticated agy.exe in the parent directory.

    python challenges.py pavilion ../new-run freight shifts release returns
    python challenges.py codex ../new-run freight shifts release returns
    python challenges.py agy ../new-run freight shifts release returns
    python grade_challenges.py ../new-run
""")
Path('COMPLEX-RESULTS.md').write_text('\n'.join(lines),encoding='utf8')
Path('complex-results.json').write_text(json.dumps(rows,indent=2),encoding='utf8')


