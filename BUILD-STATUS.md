# PavilionAgent 1.1.1

- Recover standalone tool-call JSON, including fenced JSON, `<tool_call>` tags, and null/omitted argument payloads, when the provider returns it as text. Run it through the existing structured dispatch and workspace policy.
- Report schema failures and repeated actions, return current source after a replacement conflict, stop a failed tool batch from appearing to be a successful run, and preserve partial worktree patches on budget exhaustion, cancellation, or provider failure.
- Explicitly request automatic tool selection from compatible model servers, normalize HTTP 200 JSON error bodies, and retry transient non-auth errors once within run budget.
- Exercise a launcher-approved loopback POST path, wait for browser text, and save screenshot evidence to a new PNG in the worktree.
- Provide explicit, user-triggered Windows microphone diagnostics (`Test microphone & speech`), continuous async wake recognition, and bounded desktop workflows with `wait-change`, `pause`, `verify-change`, step traces, recovery staging, and vision-grounded draft conversion.
- Compare model behavior separately from deterministic unit and Chromium tests. Live NVIDIA/provider inference depends on a configured key.
