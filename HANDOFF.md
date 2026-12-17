# Developer handoff

Start with `README.md`, `DESKTOP.md`, and `VOICE.md`. Use Python 3.11+, Git, and Windows for native controls. `Launch-PavilionAgent.cmd` opens the standard UI (`pavilion home --open`). `Launch-Pavilion-Assistant.cmd` enables reviewed Windows workflows (`--screen-control`). Configure a fresh provider key in Settings or via environment variables (`NVIDIA_API_KEY`). Credentials and user sessions are excluded from Git and exports.

## Verification commands

- Full unit suite: `python -m unittest discover -s tests -v` (2 MCP tests skip unless `pip install -e ".[mcp]"` is installed).
- Browser smoke tests (requires `pip install -e ".[browser]"` and `playwright install chromium`): `python -m unittest discover -s tests -p "*smoke.py" -v`.
- Interactive Windows checks (requires foreground desktop focus / physical audio hardware): `python native_smoke.py`, `python acoustic_test.py`.
- Package check: `python -m pip wheel --no-build-isolation --no-deps -w dist .` (clean `dist/` afterwards).

## Licensing and third-party notices

- Bundled upstream inspirations in `pavilion/notices/`: **OpenDex** (MIT) and **Opensky** (MIT).
- Research reference inspected: `https://github.com/p-e-w/heretic` (archived Nov 2026, **AGPL-3.0**). Because AGPL-3.0 is strong copyleft with network-source-disclosure obligations and Heretic targets alignment/refusal removal, **zero code or dependencies** were copied or added. Only benign local evaluation concepts (paired multi-objective scoring and user-selectable persona options) inform PavilionAgent's existing benchmark/options modules while keeping all safety boundaries intact.

## Known issues and open work

- **Physical speaker-to-microphone test (`acoustic_test.py`)**: On machines where render audio routes to an external display speaker (`1970W`) while capture uses the laptop microphone array, acoustic loopback peak level measures `1–4/100` and `System.Speech` reports `low_confidence` / `low_signal`. The new **Test microphone & speech** diagnostic surfaces this clearly instead of failing opaquely. Real spoken mic dictation and Tamil speech recognition still require an interactive microphone test and (for Tamil) local `whisper.cpp` or a browser on-device speech pack.
- **`native_smoke.py`**: Creates a temporary Win32 window and aborts if Windows does not grant foreground focus to the test window within 70s (for example when launched from a non-foreground/background shell). Run directly from an interactive desktop PowerShell window.
- **External benchmarks**: `challenges.py` / `fresh.py` / `pavilion.benchmark` require live provider credentials (`NVIDIA_API_KEY`) for PavilionAgent runs and installed `codex.cmd` / `agy.exe` + `quickjs-ng` for competitor comparison. Never combine unlike token counters or claim superiority without repeatable multi-run evidence.
