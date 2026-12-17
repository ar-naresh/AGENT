# Pavilion Mini v1

Use this small offline grader to compare actual files produced by PavilionAgent, Codex, Antigravity or other tools. It requires Python 3.11+ and Git. The grader never calls a model. An operator runs each product separately and gives it only a fresh project and the printed prompt.

This suite is separate from the original CSV parser and browser audit T1/T2 tasks. Those require the original prompts, target, grader, model and settings. Results here measure two narrow tasks and do not establish overall product superiority.

| Task | Independent checks |
| --- | --- |
| `queue` | A SQLite query repair. Four in-memory datasets test unresolved tickets, severity, time and stable ordering. The grader permits read-only SELECTs with bounded operations and no functions. |
| `incidents` | A JSON report from CSV. Tests exact quoted fields, deduplication, Tamil text, zero-padded IDs, second precision and final ordering. |

## Run a trial

From the extracted folder that contains `pyproject.toml`, choose an unused sibling folder for each trial. Adjust the model and settings labels to describe the actual run. Avoid secrets and personal data in labels and artifacts.

```powershell
$trial = '..\trials\pavilion-queue'
python -m pavilion.benchmark start $trial --task queue --agent Pavilion --model model-id --settings compact --budget 300
```

1. Open the printed `project` directory in the chosen product. Keep the implementation, grader, evidence, and other agents' answers outside its workspace. Start a new conversation with no saved memory. Submit the printed prompt verbatim in a mode that permits edits.
2. Stop work at the budget. The wall clock runs from fixture creation completion to entry into `finish`. This includes operator time, model load, handoff and export. Use the same procedure for each product. The grader marks late submissions failed. It cannot interrupt an external tool or prevent charges.
3. For an agent that edits the project in place, immediately run the following command. Record failed and untouched trials as well.

```powershell
python -m pavilion.benchmark finish $trial
```

For an isolated worktree, use the following form instead, substituting the actual final worktree and optional export path. Pavilion's **Export run** produces the JSON file. If the run failed before it created a worktree, score the untouched fixture. Never apply a patch to the agent implementation.

```powershell
python -m pavilion.benchmark finish $trial --submission 'C:\path\to\worktree' --pavilion-run 'C:\path\to\export.json'
```

The export must match the exact prompt and model ID. Token counts are imported only when all calls reported usage. For tools without a compatible export, use optional `--input-tokens` and `--output-tokens` flags with measured counts. Add `--cost-usd`, `--peak-mib` and `--interventions` to either command if known. Use the same RAM measurement method across products. Interventions default to zero. Missing cost, RAM or token values stay unknown. The grader never infers provider prices or RAM consumption.

## Compare paired trials

Repeat with `--task incidents` and a new folder, then repeat both tasks for each agent. Keep the same time budget across all trials. Use the same declared model and settings for a matched comparison, including when comparing two builds. For independently configured products, explicitly add `--systems` to label the comparison. One agent must keep one configuration across both tasks.

```powershell
python -m pavilion.benchmark report ..\trials\pavilion-queue ..\trials\pavilion-incidents ..\trials\codex-queue ..\trials\codex-incidents ..\trials\antigravity-queue ..\trials\antigravity-incidents --out ..\trials\summary --systems
```

Each fresh trial saves `start.json`, an isolated Git project, and `evidence` containing the target file, review diff, and `result.json`. Passing requires all task checks, an actual target change, the original input bytes, only permitted filenames and an on-time finish. A missing, linked, oversized (over 8 KiB), or invalid UTF-8 target scores as empty. Scope checks inspect top-level filenames except Git metadata. The two regression flags track input modification and unexpected files.

The report regrades saved targets, checks their hashes, rejects incomplete or duplicate pairs, and creates `results.csv` plus `summary.json` in a new folder. It totals reported tokens, cost and output bytes and takes maximum peak RAM. Incomplete measurement series stay unknown. The clock, scope observations, configuration labels and manual numbers rely on an honest operator. These local files are unsigned. Keep the judge folder private to the evaluator and use a separate OS sandbox for untrusted submissions.

## Calibrate without a model

```powershell
python -m unittest discover -s tests -p test_benchmark.py -v
```

The tests run known answers, untouched fixtures, invalid queries, timestamp errors, late submissions, incomplete token counts, and altered evidence. Synthetic controls only test the grader. They supply no agent scores.

## Run both tasks automatically with a local provider

From this directory, choose a fresh sibling path and replace MODEL_ID with an ID served by your trusted OpenAI-compatible loopback server.

```powershell
python -m pavilion.trials ..\mini-live-01 --port 8080 --model MODEL_ID --seconds 300
```

Each trial includes an isolated Git fixture, state, run.json and graded evidence. A failed run can still have partial artifacts. Inspect both status and acceptance. The run timer is cooperative and the grader rejects late results. Use the same model, settings and time allowance for paired comparisons. Automated and manual handoff timings differ.
## Automatic NVIDIA routing

Connect NVIDIA NIM and select minimaxai/minimax-m3.1-flash or moonshotai/kimi-k3.1-pro. In Tools and options (+), expand Run settings and enable Auto. Both models can receive the same project context on this connection. Auto overrides the selected starting model and disables the manual economy override. Review route changes in Activity.

Local prompt rules use MiniMax low for short questions, medium for ordinary coding, and Kimi high for complex tasks such as migrations or concurrency bugs. Repair prompts, unsuccessful tool batches and failing checks escalate to high effort. A timeout, selected transient HTTP errors or invalid completion can switch once per run to the other model at medium effort. Authentication errors stop the run. Auto can wait once on rate limiting when budgets permit, using a numeric Retry-After of at most 60 seconds or 30 seconds if absent. It stays on the same model. Requests still share the run limits. A token stop prevents another call after missing usage.

For a live Auto trial, test the selected model in Model connections first. Use Benchmark Auto in Run settings. It uses two isolated synthetic tasks with six calls and 300 seconds each, independent of composer limits. Both tasks normally start on MiniMax. A passing file can survive an interrupted run. Review run status separately.

## Repository challenge suite

See COMPLEX-RESULTS.md for the independent four-project benchmark. Start each round with fresh directories. The SQL grader uses only hidden in-memory fixtures. A failed run and a wrong output are both retained. Report timing, scope and all attempts. Never substitute a successful earlier answer for a failed submission.

Small edits with Auto and retrieval enabled can load up to four named files within 3072 UTF-8 bytes. An explicit request to follow referenced files can extend this to twelve tracked text files within the same byte cap. Repository safety filters still apply. The model may finish several independent replacements together. This is not a transaction. Review partial changes if any replacement fails. No fast finish is available with launcher checks or browser QA enabled.

For SQLite requests the agent can check some whole-file queries with EXPLAIN in a separate in-memory database. This checks compilation only. The benchmark grader has its own tests and runs outside the agent.
## Recovery and orchestration

Auto uses the same NVIDIA account throughout a run. The primary models are MiniMax Flash and Kimi Pro. GLM 5.3 Flash and Qwen4 35B are eligible only if discovery returned their IDs. This order is a heuristic. Listing a model does not guarantee access. Reserve models use provider-default reasoning. A transient model failure removes that model from the current run and puts it on cooldown for 90 seconds on this connection. Another request may choose a different model during that period. Connection state is held in memory.

A provider rate limit blocks the connection for the indicated delay. Auto permits one retry per run after a delay of at most 60 seconds, defaulting to 30 seconds if no header was supplied. HTTP dates and integer seconds are supported. The retry does not consume the model-switch allowance. A single writer inference is bounded by the number of candidates plus one, the shared call limit, the time budget and token-stop policy. Authentication failure stops the run. Missing token counts stop subsequent calls if token stop is enabled. Socket timeouts are not hard wall-clock guarantees. Cancellation interrupts waits. Exhausted budgets or providers leave the worktree available for inspection.

Enable read-only review under Tools and options. Manual mode can run two advisers concurrently. Auto uses at most one read-only adviser, chosen for implementation or testing. It skips advice when the connection is throttled, under 25 seconds remain or token stop is enabled. The adviser receives limited excerpts without tools. Only the writer can edit the project. Advice is optional and is not independent evidence of correctness.

## Hidden multi-project suite (`hidden_bench.py`)

`hidden_bench.py` defines four additional multi-file projects (`quota`, `billing_sql`, `sessions_sql`, `deps_json`) with independent Python/SQLite/JSON graders, raw output preservation (`outputs.json`, `events.txt`, `run.json`), peak RSS sampling (`psutil`), wall time, tool counts, failure/timeout tracking, and separate input/output/cached token counters without combining unlike token metrics across clients. Calibrate offline with `python -m unittest discover -s tests -p test_hidden_bench.py -v`. Live paired runs require `NVIDIA_API_KEY` for PavilionAgent and authenticated `codex.cmd` / `agy.exe` CLIs.

