# Developer handoff

Start with README.md and DESKTOP.md. Use Python 3.11+, Git and Windows for native controls. Launch-PavilionAgent.cmd opens the standard UI. Launch-Pavilion-Assistant.cmd enables reviewed Windows workflows. Configure a fresh provider key in Settings. Credentials and user sessions are excluded.

Run python -m unittest discover -s tests. For browser tests install the browser extra and Playwright Chromium, then run python -m unittest discover -s tests -p "*smoke.py". The native and acoustic scripts require an interactive Windows desktop and access to input devices.

## Open work

- Physical wake and dictation tests missed spoken commands. Synthesized audio passed.
- Desktop automation runs reviewed sequences, limited to 12 steps. General autonomous screen planning remains unfinished.
- Compare fresh-results.json and autonomy-results.json before making performance claims. The latest two tasks tied on accuracy. Previous tasks exposed a path parsing failure. The external benchmarking harness assumes local CLI paths and quickjs dependencies outside this checkout. Adapt those paths before running paid trials.
- Check upstream notices in pavilion/notices before redistribution.
