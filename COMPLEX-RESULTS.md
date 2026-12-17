# Repository trials · 17 December 2026

Each project ran in a fresh Git repository. Each task required two output files. Results are scored by independent checks on those outputs. The 180-second trial target includes model calls. Wall time excludes project setup. Runs overlapped, so timings include variable load and remote queueing.

- **Freight** combines versioned parcel scans with a billing query. Six checks cover cancellation order, revision ties, empty hubs, rounding and sorting.
- **Shifts** repairs overlapping time intervals and roster totals. Six checks cover chained and nested intervals, clipping, open ends, duplicate starts and idle workers.
- **Release** follows a manifest and aliases across nine files. Two checks cover priority-based topological ordering and owner lists. The output order must reconsider every ready node after each emission.
- **Returns** joins versioned credits to shop balances. Six checks cover cancelled revisions, caps, zero balances, empty credit histories and ties. Pavilion first saw this project in round 2.

Pavilion used real worktree edits. Codex CLI (default model, ephemeral read-only) and Antigravity CLI (Gemini 4 Hydrogen High) read projects and returned JSON for the harness to materialize. Tool counts differ by client. For Pavilion they count tool and change events, excluding automatic retrieval. Codex counts completed command executions. Antigravity did not report a count. Passing output checks does not establish tool invocation parity.

## Results

| Agent / round | Project | Checks | Run | Seconds | Input + output | Tools |
|---|---|---:|---|---:|---:|---:|
| Codex | freight | 6/6 | returned | 27.81 | 33494 | 2 |
| Codex | shifts | 6/6 | returned | 61.53 | 82291 | 12 |
| Codex | release | 1/2 | returned | 51.91 | 143641 | 8 |
| Codex | returns | 6/6 | returned | 21.19 | 22272 | 1 |
| Codex | **3/4 projects** | | | 162.44 | 281,698 | |
| Antigravity | freight | 6/6 | returned | 85.11 | 33669 | Unknown |
| Antigravity | shifts | 6/6 | returned | 116.49 | 47154 | Unknown |
| Antigravity | release | 2/2 | returned | 46.01 | 23287 | Unknown |
| Antigravity | returns | 6/6 | returned | 87.52 | 40784 | Unknown |
| Antigravity | **4/4 projects** | | | 335.13 | 144,894 | |
| Pavilion baseline | freight | Invalid output | failed | 114.71 | 4663 partial | 2 |
| Pavilion baseline | shifts | 1/6 | failed | 13.12 | 3443 partial | 4 |
| Pavilion baseline | release | 0/2 | failed | 9.14 | 2980 partial | 2 |
| Pavilion baseline | **0/3 projects** | | | 136.97 | 11,086 partial | |
| Pavilion revision | freight | 1/6 | failed | 1.11 | Unknown | 0 |
| Pavilion revision | shifts | 6/6 | completed | 109.68 | 2471 partial | 2 |
| Pavilion revision | release | 1/2 | completed | 26.72 | 2283 | 2 |
| Pavilion revision | returns | 6/6 | completed | 110.26 | 2047 partial | 2 |
| Pavilion revision | **2/4 projects** | | | 247.77 | 6,801 partial | |
| Pavilion round 3 | freight | Invalid output | completed | 24.74 | 2110 | 2 |
| Pavilion round 3 | shifts | 1/6 | failed | 121.1 | Unknown | 0 |
| Pavilion round 3 | release | 2/2 | completed | 22.12 | 2143 | 2 |
| Pavilion round 3 | returns | 0/6 | failed | 123.85 | Unknown | 0 |
| Pavilion round 3 | **1/4 projects** | | | 291.81 | 4,253 partial | |
| Pavilion round 4 | freight | Invalid output | completed | 59.92 | 2067 | 2 |
| Pavilion round 4 | shifts | 1/6 | failed | 123.77 | Unknown | 0 |
| Pavilion round 4 | release | 1/2 | completed | 30.21 | 2348 | 2 |
| Pavilion round 4 | returns | 6/6 | completed | 17.75 | 2001 | 2 |
| Pavilion round 4 | **1/4 projects** | | | 231.65 | 6,416 partial | |
| Pavilion final | freight | 6/6 | completed | 17.86 | 2038 | 2 |
| Pavilion final | shifts | 1/6 | failed | 95.25 | 1616 partial | 1 |
| Pavilion final | release | 2/2 | completed | 17.71 | 2143 | 2 |
| Pavilion final | returns | 0/6 | failed | 76.12 | Unknown | 0 |
| Pavilion final | **2/4 projects** | | | 206.94 | 5,797 partial | |

## Interpretation

A project passes when all its output checks pass and the recorded scope is clean. A failed run may leave unchanged starter code that happens to satisfy an individual check. SQL is evaluated against in-memory fixtures with restricted SQLite operations and a computation limit. Token totals are the clients' input plus output counters. Cache treatment differs. Missing provider usage is never estimated. No bill or reliable per-request price was available.

Rounds are reported separately. The first three tasks informed the compact routing, batch editing and priority guidance. Round 2 used the fourth as a holdout. Rounds 3, 4 and 5 are retests on known tasks. Round 4 adds a SELECT-only output correction and low reasoning on short, explicitly named files. Round 5 adds a local compilation check for standalone SQLite queries using simple table declarations. Missing external views are intentionally skipped. Compilation does not guarantee correct results. Keep these comparisons separate from first-attempt results. The fourth project in round 2 was unseen by Pavilion, although competitors had already run it. These projects are synthetic and small, largely SQLite, and cannot establish broad superiority or a repeatable speed advantage.

## Reproduction

Run from PavilionAgent using Python and Git. Use a different new destination per run. The NVIDIA runner prompts for a key without echoing it. It also supports NVIDIA_API_KEY. The Codex runner requires codex.cmd on PATH. The Google runner expects an authenticated agy.exe in the parent directory.

    python challenges.py pavilion ../new-run freight shifts release returns
    python challenges.py codex ../new-run freight shifts release returns
    python challenges.py agy ../new-run freight shifts release returns
    python grade_challenges.py ../new-run
## Final failure details

Freight and release passed all checks in one request each. Shifts listed the files, encountered rate limiting, waited 30 seconds and timed out on the retry. Its starter query already passed one individual check. Returns switched from MiniMax to Kimi and stopped with HTTP 503. Neither failed task edited a file. Only three of seven final requests supplied usage. Across the five Pavilion rounds the sum of available token counters is 34,353, excluding unavailable counters. The combined wall time is 1,115.14 seconds.

Round 2 demonstrated successful live MiniMax-to-Kimi switching on both shifts and returns. On the original three challenges Pavilion passed zero before tuning. It passed returns on its first encounter in round 2. On their first attempts Codex passed three projects and Antigravity passed all four. Each project eventually passed in some Pavilion round, but no single Pavilion round passed more than two. Combining answers across rounds would misrepresent reliability.

