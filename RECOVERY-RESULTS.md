# Fresh JavaScript trials · 17 December 2026

Six new repositories with two target files each. Four hidden behavior checks per project, executed using quickjs-ng 0.18.0.2 with no host callbacks, an 8 MiB heap limit and a 150 ms JS execution limit per case. A project passes only if all four checks pass and the recorded scope is clean. One sample per agent per new project. No previous SQL results are included.

|Agent|Projects|Checks|Seconds|Reported tokens|
|---|---:|---:|---:|---:|
|Antigravity|6/6|24/24|521.17|188,043|
|Codex|6/6|24/24|192.99|232,914|
|Pavilion|4/6|19/24|360.13|13,636 partial|

Times sum individual runs, including provider waits. Some clients ran concurrently. The clients count cache hits differently. Missing usage is unknown. No reliable dollar amounts were available. The total excludes the meter retest.

|Batch|Project|Agent|Checks|Seconds|Tokens|
|---|---|---|---:|---:|---:|
|1|meter|Antigravity|4/4|99.01|30241|
|1|scanner|Antigravity|4/4|87.51|29377|
|1|telemetry|Antigravity|4/4|80.54|34079|
|1|tickets|Antigravity|4/4|128.68|41301|
|1|meter|Codex|4/4|44.07|67943|
|1|scanner|Codex|4/4|21.8|26080|
|1|telemetry|Codex|4/4|39.37|55486|
|1|tickets|Codex|4/4|24.39|26131|
|1|meter|Pavilion|1/4|21.01|1860|
|1|scanner|Pavilion|4/4|95.53|1979 partial|
|1|telemetry|Pavilion|4/4|77.0|2561 partial|
|1|tickets|Pavilion|4/4|14.73|2042|
|2|bands|Antigravity|4/4|67.17|27712|
|2|ledger|Antigravity|4/4|58.26|25333|
|2|bands|Codex|4/4|28.37|22466|
|2|ledger|Codex|4/4|34.99|34808|
|2|bands|Pavilion|4/4|24.31|2460|
|2|ledger|Pavilion|2/4|127.55|2734 partial|
|Retest|meter|Pavilion|0/4|125.58|2551 partial|

## Method and findings

Codex CLI used its default model with ephemeral read-only access. Antigravity CLI used Gemini 4 Hydrogen High. Both returned JSON files for the harness to materialize. Pavilion edited isolated worktrees. Output checks do not establish equivalent tool operation. Batch 1 used the writer alone. Batch 2 enabled a read-only adviser and used shorter writer timeouts. These are development results across two configurations, not a frozen-model leaderboard.

Tickets tests scheduling, meter tests wraparound billing, scanner tests escaping, and telemetry follows a manifest to parse measurements. Ledger and bands are new holdouts for balance reconciliation and interval subtraction. The meter retest is excluded from first-attempt comparisons.

GLM Flash completed scanner after a MiniMax timeout and a Kimi 503. MiniMax later recovered telemetry from a GLM timeout. Qwen produced ledger outputs after three timeouts, but mishandled unordered timestamps and arbitrary keys. Meter initially used timestamps instead of readings. Advisers failed to provide usable suggestions in batch 2. Later reviewer prompt, output-cap and unfinished-code guard changes have local test coverage but no fresh live comparison.

## Reproduction

From the PavilionAgent directory, use Python with Git, authenticated codex.cmd and agy.exe in the parent folder. Install the grading dependency separately. Use new output folders for each repeat. Replace AGENT with pavilion, codex or agy. Set TRIAL_REVIEW=1 only for Pavilion batch 2. The NVIDIA runner prompts without echoing credentials.

    python -m pip install --target ../.trial-libs quickjs-ng==0.18.0.2
    python fresh.py AGENT ../trial-a tickets meter scanner telemetry
    python fresh.py AGENT ../trial-b ledger bands
    python grade_fresh.py ../trial-a ../trial-b