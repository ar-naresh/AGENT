# PavilionAgent 1.1.1

PavilionAgent brings repository inspection, isolated code edits, review evidence, local browser QA and voice into one workspace. It runs with Python 3.11+ and Git. The standard browser workspace and offline demo need no additional Python packages.

PavilionAgent is a local Codex-style agent shell: it supplies the workspace, tools, plugin discovery and safety boundaries, while the connected model supplies natural-language reasoning. It is not the proprietary Codex backend and does not reproduce account-hosted services automatically.

## Start the workspace

On Windows, double-click `Launch-PavilionAgent.cmd` or open PowerShell in the extracted folder and run

```powershell
python -m pavilion home --open
```

Use **Open folder** in the sidebar or on the home page. Browse or paste an absolute local path, then choose **Open project**. Git projects use committed files. Ordinary folders are imported as a private snapshot of eligible text. Reopen to refresh. Code edits stay in a separate worktree for patch review.

Choose **Connect model** for a provider, enter its model ID, and test the connection. Chat uses recent conversation without repository tools. Short greetings work locally without a model. Plan inspects files. Code can edit a separate copy. Voice controls are in Settings and run details are in the top-right panel.

### Optional Sculta 3D modeling tools

When `sculta` (`sculta.exe`) is installed on `PATH`, under `%LOCALAPPDATA%\sculta\bin\sculta.exe`, or set via `PAVILION_SCULTA`, PavilionAgent (DEMON) automatically enables headless pure-Rust 3D modeling via `sculta_spec`, `sculta_eval`, and `sculta_inspect`, exposes the **Sculta 3D Workbench** panel in the UI, renders preview PNGs in the conversation, and serves exported `.glb`/`.stl`/`.obj`/`.step`/`.3mf`/`.svg` files per run (`--no-fs`, isolated output folder). Use `/3d` or ask naturally in **Auto** mode even on Home without an open project folder. Set `PAVILION_SCULTA=off` to disable auto-detection.

Alternatively, you can connect the external Sculta MCP server (`sculta.mcp.example.json`) via `python -m pavilion home --mcp-config C:\path\to\mcp.json` when the optional `mcp` Python dependency is installed. PavilionAgent does not bundle Sculta source code (Sculta is GPL-3.0-or-later, executed optionally as an external process).

For a specific trusted Git project at launch, run

```powershell
python -m pavilion serve --repo "C:\path\to\project" --open
```

Use **Plan** for read-only inspection or **Code** for edits in an isolated Git worktree. The repository must have a committed HEAD. The default app address is `http://127.0.0.1:8765`.

A follow-up uses the previous revision and restores the saved patch into a new worktree. It gives the model recent requests, prior milestones and the original request. Start a fresh run to use the repository's latest committed revision. Completed runs can be searched, exported to JSON or downloaded as a Git patch. Runs from version 0.1 remain readable. Code runs created before patch snapshots were introduced can still be reviewed from their saved worktrees. Repeating an interrupted operation may create a new run. Git changes are available in the prior worktree for manual recovery.

For a trusted repository you can choose a check when launching the app. Put this option last.

```powershell
python -m pavilion serve --repo "C:\path\to\project" --open --check-argv python -m unittest discover -s tests
```

A check executes project code as your OS account, with a reduced environment. Git worktrees separate edits. Use this feature on repositories and commands you trust.

## Choose a model and context

Set `NVIDIA_API_KEY` in the terminal environment and restart the app. Select **NVIDIA NIM**, enter the model ID, and confirm that run's data transfer. The supplied default is `moonshotai/kimi-k3.1-pro`. The prompt, selected source, previous run excerpts and tool output can be sent to the chosen provider.

For a trusted local OpenAI-compatible, tool-calling server, launch with `--local-model-port 8080`. Select **Local model server** and enter the model ID configured there. The inference server and weights are separate downloads. The **Compact**, **Balanced**, and **Wide** options bound the request in bytes. Effective token capacity depends on the selected model and its backend. Large tool outputs can be trimmed while the original request remains in context.

Select one of the bundled review, refactor, visual QA and Excel skills. The runtime also reads eligible committed root `AGENTS.md` instructions and supports user-configured MCP resource servers.

## Add browser QA, microphone and a desktop window

To inspect a local development server, install the optional browser package and Chromium.

```powershell
python -m pip install -e ".[browser]"
python -m playwright install chromium
python -m pavilion serve --repo "C:\path\to\project" --qa-port 5173 --open
```

Open **Browser QA**, enter the page path and select a viewport. PavilionAgent records the status, headings, page errors, HTTP failures, horizontal overflow and screenshot. The coding agent can also request a screenshot from this configured development server. The check uses a fresh browser context and reads from the configured loopback origin. Start the development server before running a check.

For local speech input, obtain a whisper.cpp executable and compatible multilingual model and launch with `--voice-cli PATH` and `--voice-model PATH`, or place `onnx-community/whisper-tiny` under `~/.pavilion/voices/whisper-tiny-onnx` for automatic offline **Auto detect**, **Tamil**, and **English** dictation. For compact ~8.5 MB Tamil and English voice output, place `Paradee-8M-v1.3` (`paradee-1.3`) and `paradee-tamil-tts` (`paradee-tamil`) under `~/.pavilion/voices/` (see `VOICE.md`). **Read result** and **Stop voice** also support local browser voices, automatically selecting a matching Tamil voice when Tamil text is present.

For an optional native app window, install `python -m pip install -e ".[desktop]"` and use `python -m pavilion demo --desktop` or add `--desktop` to `serve`. The desktop extra includes Pillow for model-requested screenshots of the bound window. The main app can always be opened using `--open`.

## Codex-compatible plugins and full agent tools

Pavilion discovers local Codex plugin manifests at `.codex-plugin/plugin.json` from the project, `~/.agents/plugins`, `~/plugins`, and `~/.codex/plugins`. Plugin `skills/` folders are available to the model as reusable skills. Plugin `.mcp.json` files and project `.mcp.json` files are merged into the MCP catalog; stdio entries may use either a command array or the usual `{ "command": "...", "args": [...] }` form. Plugin code is not imported or executed automatically.

The coding model has a `run_shell` tool in Code mode. Commands run from the isolated worktree, so builds, package managers, test runners and Git inspection can operate on the current project without writing to the original checkout until you apply the reviewed patch. `--browser` enables a persistent Chromium profile with `browser_open`, `browser_read` and `browser_act` tools for ordinary web navigation and interaction. Cookies and local storage persist in the Pavilion state directory, separate from the user's normal Chrome profile.

The assistant launcher enables both `--browser` and `--screen-control`. With screen control enabled and a foreground window bound in Settings, the model can use one `desktop_action` at a time for clicks, pointer movement, scrolling, typing and navigation keys. For full visible-desktop input, launch with `--full-computer-control`; this is an explicit opt-in and keeps the same reviewed action path. Browser tools automatically try Chrome DevTools at `http://127.0.0.1:9222` (or `PAVILION_CHROME_CDP_URL`) before using Pavilion's profile, so an existing Chrome session launched with remote debugging can be taken over. The action remains reviewed and the browser takeover does not copy credentials into the model context.

## Schedule local plans and read MCP resources

In **Scheduled plans**, enter the request in the composer and use **Schedule current request**. Scheduled plans run read-only with the offline demo or configured local model. They persist if the app closes and are picked up when the workspace reopens. The local app must be running for a job to execute at its due time.

For MCP, install `python -m pip install -e ".[mcp]"`. Pass `--mcp-config resources.json` with a JSON object mapping trusted server names to command arrays, for example

```json
{
  "project-notes": ["python", "C:/tools/project_notes_mcp.py"]
}
```

The model can discover and read an advertised text resource from these servers. The MCP panel also discovers prompts and tools and can make an individually confirmed tool call. Configuration belongs to the launcher. Launch only servers you trust because they run as local processes.

## Excel and comparative evaluation

```powershell
python -m pip install -e ".[excel]"
python -m pavilion excel --workbook old.xlsx --csv incidents.csv --output updated.xlsx
python -m pavilion compare --csv outcomes.csv
```

Excel input uses `Date and time`, `Camera`, and `AI Detection` headers. The CSV stores timestamps in `YYYY-MM-DD HH:MM:SS` format. The command adds unique triples to a new workbook and preserves existing Ground Truth and Result values. Use `--sheet` to choose a worksheet.

The comparison CSV takes one row per task and agent, using `task,agent,accepted,regressions,seconds,interventions`. Use the same repository snapshot, instructions and acceptance criteria to generate each row. The scorer reports acceptance, regressions, interventions, median time and paired outcomes from recorded results. It requires acceptance results from the agents being compared.

## Tests and storage

```powershell
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p browser_smoke.py -v
```

Browser tests require Chromium and Playwright. PavilionAgent stores run history, checks, screenshots and worktrees under `~/.pavilion/` by default. Use `--state` to select a different directory outside the repo. Workspace state contains project data. See `BUILD-STATUS.md` for the release verification and the remaining roadmap items.

## PavilionAgent 1.1 connections and controls

Open **Connections**, choose **NVIDIA NIM**, and enter only the API key. PavilionAgent discovers and tests a suitable model, enables NVIDIA Auto failover, and selects the connected model automatically. Keys stay in server memory until disconnect or restart. A model request with a connected remote provider can include project excerpts, prior run context, explicitly enabled workspace notes and any attached screen frame. The NIM sharing toggle is enabled by this explicit connection action and can be turned off before sending.

For custom hosts, choose the API protocol and key format. Enter the full Chat Completions, Responses or Messages URL. For the Gemini protocol, enter the Gemini API version root. Use HTTPS for remote connections and HTTP for loopback servers. Disconnect a provider to remove its session credential.

The **MCP servers** panel can add Streamable HTTP or legacy SSE servers with optional bearer credentials, discover items and run a confirmed tool. Existing stdio configurations still launch through `--mcp-config`. A model run can discover or read resources from configured servers. Use **Add result to request** when you intend to include an MCP result in model input.

To check one HTTPS site in the isolated browser, launch with `--browser-origin https://example.com` in place of `--qa-port`. The Browser QA panel accepts up to eight clicks, fills, navigation-key presses or visibility assertions specified by accessible role and name. For example

```json
[
  {"action":"click","role":"button","name":"Show details"},
  {"action":"assert","role":"heading","name":"Details"}
]
```

Use **Share a screen or window** to choose a browser-managed capture source. **Attach frame** adds one JPEG to the next request if your chosen model accepts images. **Stop sharing** closes the live feed. The frame is separate from the feed and can be removed before launching the run.

On Windows, launch against a repo with `--screen-control` to enable one confirmed click, move or scroll in a selected foreground window. The three-second countdown lets you bring the selected window to the foreground. Coordinates are relative to the window's client area. This adapter requires target Windows verification.

See `FEATURE-AUDIT.md` for the documented comparison with Codex, Antigravity, OpenCode and Hermes Agent.

## PavilionAgent 1.1.1 tool execution

The runner accepts native tool calls and standalone JSON tool envelopes from models that return tool requests as text. Recovered calls pass the same schema, mode and workspace checks as native calls. The app feeds results back to the model, requests correction for malformed tool envelopes and records repeated action failures. Plain prose and embedded examples remain ordinary output.

Browser checks can wait for visible text and save PNG screenshots to a new path in the current worktree. For a trusted local development server, pair `--qa-port PORT` with one or more explicit `--qa-post-path /path` options when a UI test needs a form submission. The approval applies to exact POST paths on that loopback origin. Remote HTTPS targets still use GET and HEAD.

## Reliability diagnostics

Read files in inclusive pages of up to 250 lines. For example, request start=1 and end=250, then start=251 and end=500. The agent stops after three consecutive repeated repository observations with unchanged arguments and results. A different observation resets the counter.

Local inference retries one socket timeout per model turn. Remote requests are never automatically retried, except NVIDIA NIM failover: unavailable, timeout and transient NIM models are cooled down and the run switches to another model in the same NIM account. The connected-NIM Auto pool includes MiniMax Flash, Kimi Pro and any discovered reserve models. The direct NVIDIA provider uses those two defaults plus optional comma-separated `PAVILION_NIM_FALLBACK_MODELS`. The default socket timeout is 60 seconds. Set `PAVILION_RUN_SECONDS` to a positive integer before launching to limit the run, including retries. Zero or unset keeps the original step limit alone. The deadline is cooperative. The agent checks between model calls and before tool dispatch and caps the socket timeout by the remaining budget. A running tool or a response that continues delivering data can overrun the deadline. Review the saved patch and events before resuming a failed run.

## Development build · December 2026

Use python -m pavilion demo --open only for the sample. The offline demo only lists files. Choose a provider and model for real tasks. Use a trusted Git project and a trusted check command for verified changes.

- Run settings controls automatic code lookup, optional parallel advisers, an economy model on the same endpoint, and request, time and token limits. Compatible providers also expose up to three model-invoked, read-only delegated subagents; only the main agent has tools and writes the isolated worktree. Token stops depend on provider reporting and concurrent calls may exceed the threshold.
- Code mode with checks can require a fresh patch and a successful check. The agent can request two repairs. Review the actual diff and evidence before applying changes.
- Send correction updates an active model run before its next step. Existing actions can finish. Follow up restores saved snapshots. Select answer text and use Save decision to review and save notes for future opt-in use.
- Screen guide can annotate a frame or draft a reviewable desktop workflow in this tab without running actions. Use **Test microphone & speech** in Settings → Voice to verify Windows audio devices, speech languages, and input signal levels. See `VOICE.md` and `DESKTOP.md` for details.
- See `CONTEXT.md` and `BENCHMARK.md` for lookup bounds and paired trials. No live leaderboard results have been established.

## Developer setup, permissions and troubleshooting

- **Windows prerequisites**: Python 3.11+, Git on `PATH`, and an interactive Windows desktop session for native window controls or `System.Speech` microphone features. Standard web/CLI usage requires no external pip packages; optional extras are `.[browser]` (plus `playwright install chromium`), `.[desktop]`, `.[mcp]`, and `.[excel]`.
- **Providers and local models**: Configure session-only API keys in **Settings → Model connections** (held in server memory only until disconnect or restart, never written to run exports or SQLite). For local OpenAI-compatible servers (e.g., llama.cpp, vLLM, Ollama, LM Studio), pass `--local-model-port PORT` or add an Ollama/LM Studio loopback connection in Settings.
- **MCP, memory and skills**: Configure stdio MCP servers via `--mcp-config resources.json` or remote Streamable HTTP/SSE servers in Settings. Individual MCP tool calls require explicit checkbox confirmation. Project memory (`Workspace notes`) is strictly opt-in per run via **Include saved project notes**. Bundled skills live under `pavilion/skills/*/SKILL.md` and project-level `AGENTS.md` is read from committed HEAD within the workspace scope.
- **Permissions and safety boundaries**: Code runs edit only an isolated Git worktree, never your original checkout directly. Native desktop input (`--screen-control`) stays scoped to one user-bound foreground window; `--full-computer-control` extends reviewed clicks, keys, typing and screenshots to the visible desktop without elevation, stealth, persistence or background control. Microphone listening/diagnostics run only on explicit user action and never record or transmit audio automatically.
- **Troubleshooting**:
  - *Listener or dictation fails*: Open **Settings → Voice** and click **Test microphone & speech** to inspect installed `System.Speech` language packs, capture devices, and live input level (`0–100`).
  - *Desktop action rejected*: Ensure the target window is visible, unminimized, unchanged in title/size/class, and in the foreground during the 3-second countdown.
  - *Provider timeouts or HTTP 502/503/429*: Non-Auto connections retry transient failures once within budget; NVIDIA Auto cools down failing models for 90s and switches across ready pool models while preserving partial worktree patches.
  - *Known limitations*: `System.Speech` depends on installed Windows speech packs (e.g. `en-US` does not recognize Tamil); browser `SpeechRecognition` requires Chromium on-device language packs; persistent browser automation requires the optional Chromium extra; desktop workflows remain bounded to 12 steps and 30 seconds; scheduled plans require the local app process to remain running; Chrome takeover requires Chrome to be launched with remote debugging; hosted Codex team services and Codex account OAuth are not provided.
