# Pavilion desktop assistant for Windows

Run Launch-Pavilion-Assistant.cmd with Python 3.11+ and Git. The normal launcher keeps desktop input disabled. Open folder selects the project. Connect a provider in Settings or start home with --local-model-port for a compatible local endpoint. The existing serve command supports configured MCP resources and local transcription. Project memory uses saved decisions and notes. The skill library and task-based selection remain in place. Home does not enable arbitrary MCP actions.

## Using the dock

1. Open Assistant and select a personality. Start listening requires the Windows speech recognizer, an installed Windows speech pack (matching your language or falling back to an installed English recognizer), a microphone, and permission to run the bundled PowerShell script. Use **Settings → Voice → Test microphone & speech** for an explicit diagnostic of capture devices, installed recognizers, and input signal levels. Say “Hey Jarvis”, pause, then speak. “Jarvis stop” interrupts playback. Escape ends listening.
2. Review transcripts by default. Optional hands-free mode sends eligible foreground chat turns to the selected provider. Sent conversations can be retained in normal run history. Avoid sensitive speech. Recognition has a 25-second client lease and a two-hour session limit. A suspended tab may lose the lease.
3. Select a window to share. Keep the preview enabled to see local change notices. While visible, the browser hashes a 64 by 36 sample every 1.2 seconds. Attach and review a frame explicitly for a vision-capable model. A response may mark a location (`mark_frame` / `[[point:X,Y]]`) or propose a draft desktop workflow (`draft_desktop_workflow` / `[[workflow:...]]`). Drafted workflows only populate the editor for review with approval cleared—never auto-executed.
4. For input, bind a visible, unminimized foreground window and review each action. Return focus during the countdown. A changed title, class, client size (for coordinate steps), process, minimized state, foreground window or obscured click target stops the action. Supported launch targets are Notepad, Calculator and Paint. Some applications ignore posted keyboard messages. No elevation, unrestricted shell, unattended UI loop or login service is installed.

## Reuse and licensing

* [OpenDex](https://github.com/wassgha/opendex/tree/3e898343d1127c8d5075b459acdd55da83b83f04) uses Electron, Vosk wake detection, realtime sessions and voice timing. Pavilion adapts transition timing and uses Windows System.Speech plus the existing browser playback and interruption code. This is sequential wake and dictation, without continuous duplex audio.
* [Opensky](https://github.com/saadkamal/opensky/tree/ca12072ad70d0e4c46b455dbab54dc7afca42c2c) includes screen capture, frame hashing, overlay guidance and input guards. Pavilion adapts frame hashing and pointer alignment to the existing screen panel and Windows API. It does not overlay other apps.
* Both upstream projects use MIT licenses. See pavilion/notices for the full notices. No additional runtime packages or downloaded speech model are required. Optional benchmarks use psutil and browser tests use Playwright.

## Measurements and limits

Run python desktop_bench.py from this directory. desktop-results.json includes 30 warm local home-page fetches after one warmup, a three-second idle process sample and a separate synthetic speech test including PowerShell startup, synthesis and recognition. Browser, models and continuous microphone usage are excluded. These are single-machine measurements under concurrent test load.

fresh-results.json records two new multi-file JavaScript trials before the latest review and timeout adjustments. Pavilion edited a worktree. The other CLIs returned JSON files materialized by the harness. Each task had four checks. No pricing or equivalent token accounting was available. The first Pavilion task had three timeouts before Qwen completed it. The next failed on leading empty path segments. The local JS/TS check now flags the observed pattern in a replay. It is a heuristic, not a general proof or a new live score. Shorter automatic timeout caps apply with three or more ready models. An unavailable automatic reviewer falls back to a local checklist and pauses remote reviews for 90 seconds.

Run python -m unittest discover -s tests and python -m unittest discover -s tests -p "*smoke.py". The assistant smoke test substitutes audio events, screen input, speech output and a model. native_smoke.py requires an interactive Windows desktop and sends test input to its own disposable window. It skips the normal countdown. Physical microphone quality, sustained background behavior, third-party app compatibility and provider-specific vision accuracy remain unverified.

## Windows workflows and new trials

In Settings, open Screen and Windows controls, choose a foreground window and switch to it during the countdown. Open Run a desktop workflow. Each run requires a fresh review. Editing steps clears approval. The browser can also draft a workflow from a transcript such as “Desktop workflow tab then type Hello”. Dictate once stops capture after one utterance and does not submit it to the model.

Example for a disposable blank editor with a white pixel at client location 250,25

    wait-color 250 25 #ffffff
    click 20 20
    type Pavilion 42
    wait-change
    pause 200
    verify-change

The local runner uses no model calls. Color and screen-change checks (`wait-color X Y #RRGGBB`, `wait-change [X Y W H]`) wait up to four seconds each using in-memory client pixel hashing (no screenshots saved). `pause MS` waits 50–2000 ms cooperatively. `verify-change` checks that the bound window visually changed relative to the pre-workflow baseline. A workflow has up to 12 steps and a 30-second deadline. Hold Escape or use Stop workflow to interrupt between actions. Already sent input remains; if a workflow stops mid-way, **Load remaining steps** stages only the unexecuted tail for fresh review. This is a bounded workflow executor. It cannot infer an arbitrary workflow from an unfamiliar screen or verify that an application accepted posted keyboard messages. Check the result before retrying.

The native smoke test observed a pixel in an actual Win32 window, clicked and typed, checked the resulting text, then verified stale-title rejection. The workflow took 3.46 seconds including its countdown. The test skips the initial binding delay. The browser test uses simulated devices and desktop calls. Windows recognized a generated wave file. Physical speaker-to-microphone recognition failed on this machine even though input levels registered. Run python acoustic_test.py for an opt-in one-shot microphone test. It plays a phrase at system volume, without saving audio.

See autonomy-results.json for the leases and ledger trials. Each uses two source files and four hidden checks. Pavilion used a single MiniMax low-effort request per project. Its total was 27.99 seconds and 3,846 reported tokens. Codex took 80.19 seconds and reported 101,121 tokens. Antigravity took 231.09 seconds and reported 94,724 tokens. All passed eight checks. These are elapsed sums and CLI/provider input plus output counts. Different prompt overhead, caching, tokenizers and editing interfaces limit comparison. No monetary cost data was reported. Including the preceding streaks and routes trials gives 12/16 for Pavilion and 16/16 for each competitor.
