# PavilionAgent 1.1.1

- Recover standalone tool-call JSON, including fenced JSON and tool-call tags, when the provider returns it as text. Run it through the existing structured dispatch and workspace policy.
- Report schema failures and repeated actions, return current source after a replacement conflict and stop a failed tool batch from appearing to be a successful run.
- Explicitly request automatic tool selection from compatible model servers.
- Exercise a launcher-approved loopback POST path, wait for browser text and save screenshot evidence to a new PNG in the worktree.
- Compare model behavior separately from deterministic unit and Chromium tests. Live NVIDIA inference depends on a configured key.
