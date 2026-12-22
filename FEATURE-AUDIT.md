# PavilionAgent 1.1 feature audit

This release checks a documented capability inventory across the four reference products. Cloud verification covers the PavilionAgent behavior described under “Verification.” Vendor columns describe publicly documented capabilities and vary by plan, platform and product surface. Pavilion also discovers local Codex plugin manifests, loads plugin skills, imports plugin MCP configuration, runs shell commands inside Code worktrees, and provides a persistent browser profile plus direct enabled-window actions.

## Coding, planning and collaboration

| Capability | Reference products | PavilionAgent 1.1 status |
| --- | --- | --- |
| Chat, repo search, file edits and shell-backed checks | Codex, Antigravity, OpenCode, Hermes | Implemented with Git search, typed patch tools and a launcher-selected check command. |
| Project‑specific instructions and reusable skills | Codex, OpenCode, Hermes and project rules in Antigravity | Root AGENTS.md and four bundled skills. Nested instruction discovery, skill marketplace and automatic skill generation are gaps. |
| Plan mode, structured reports and persistent goals | Codex, Antigravity, OpenCode and Hermes routines | Read-only Plan mode, milestone events, persistent runs and scheduled local plans. Persistent long-horizon goal ownership is a gap. |
| Follow-up context, conversation compaction and project memory | Codex, OpenCode and Hermes. Antigravity also keeps task artifacts | Implemented follow-up history, bounded context, and editable project notes with per-run opt-in. Semantic memory and automatic self-improvement are gaps. |
| Git worktrees, patch inspection and independent review | Codex worktrees/review and Antigravity artifact reviews | Isolated detached worktrees, saved patch restoration and review/export. A distinct reviewer agent and PR delivery are gaps. |
| Parallel tasks, delegates and named agents | Codex worktree concurrency, Antigravity agent swarms, OpenCode agent roles, Hermes named agents | Up to three model-invoked read-only delegated subagents share the writer's budget and failover path; read-only advisers can also run in parallel. One active editing run per workspace, independent worktree concurrency and delegate monitoring remain gaps. |
| IDE, terminal integration and language intelligence | Antigravity IDE/extensions, Codex IDE/CLI, OpenCode LSP/terminal | Local browser, persistent browser automation, isolated `run_shell` and optional desktop window, plus launch, Excel and evaluation CLI commands. LSP and editor extensions remain gaps. |
| Hosted remote work, mobile control and team flows | Selected Codex, Antigravity and Hermes surfaces | Local install. Hosted team workspaces, mobile remote operation, remote workers and a signed installer are gaps. |
| Scheduled work and messaging bridges | Codex scheduling and Hermes routines/messaging gateways | Persistent scheduled read-only plans with offline or local model. Telegram, Slack, Teams and WhatsApp gateways are gaps. |

## Models, MCP, browser and screen

| Capability | PavilionAgent 1.1 status |
| --- | --- |
| Enter API key in Settings | Implemented using the Model connections form. Connection status and model testing are available in the UI. Secrets live in server memory for the current session. |
| Model APIs | OpenAI Responses, OpenAI-compatible Chat Completions, Anthropic Messages and Gemini generateContent. Built-in presets also cover NVIDIA, OpenRouter, Groq, DeepSeek, Mistral, xAI, Together, Fireworks, Moonshot, Perplexity, Hugging Face Router, Amazon Bedrock bearer keys, Azure OpenAI, Ollama and LM Studio. A custom endpoint can choose its protocol and header format. Exact model IDs, tool support, billing and live provider settings are provider-specific. |
| Additional authentication and routing | Bearer, API-Key, X-API-Key, X-Goog-Api-Key and keyless endpoints. Consumer account OAuth, cloud service accounts, AWS SigV4, provider-specific SDK clients and automatic provider failover are gaps. |
| MCP connection and discovery | Configured stdio, Streamable HTTP and legacy SSE. UI adds remote servers with optional bearer tokens. The app discovers advertised tools, prompts and resources, reads text resources and prompts, and can execute an explicitly confirmed tool. The model can discover/read configured resources. |
| MCP extensions | OAuth login flows, resource-template expansion, subscription/notification interfaces, sampling, elicitation, multi-page catalogs, binary result rendering and MCP Apps UI are gaps. Use a bearer token where supported. |
| Browser QA and interaction | A fresh Playwright browser on one user-configured loopback port or approved HTTPS origin. Reads, screenshots, errors, overflowing layout, accessible-role click/fill/press and visibility assertions are available. Model can request local browser checks and constrained test sequences. |
| Browser profiles and live operation | Existing signed-in tabs, arbitrary origin hopping, authenticated handoff, unrestricted website actions and visual browser takeover | Persistent Chromium profile and model browser tools are implemented when `--browser` is enabled. Browser tools also attach to an existing Chrome DevTools session at `--chrome-cdp` or port 9222 when Chrome was launched with remote debugging. Browser extension integration remains a gap. The separate Browser QA mode remains origin-scoped. |
| Screen access | The browser screen picker selects a screen or window. Live preview stays in the browser. A user can attach one JPEG frame explicitly to a vision-capable model. |
| Native screen control | Optional Windows mode supports one confirmed pointer action at a time in a foreground window chosen by the user. This covers click, move, scroll, typing and navigation keys. Model `desktop_action` is available after `--screen-control` is enabled; `--full-computer-control` extends the same reviewed actions and screenshots to the visible desktop. Windows validation is pending; unrestricted autonomous native loops and cross-platform control remain gaps. |
| Voice | Optional local Whisper input and local browser speech output. Exact installed voices and audio capture depend on the target machine. |
| Comparative quality | The benchmark scorer consumes independently recorded results. The four products have no measured performance ranking in this release. |

## Verification

The automated suite exercises request encoding and response normalization for the model protocols, including native tool continuations and image attachment conversion. It verifies that the connection key is absent from connection listings and run exports. MCP interoperability is exercised against local servers. Chromium checks the connection UI, browse-and-review flow, and a controlled browser action on a test page. Full live vendor validation needs user credentials and the model selected in the UI. Windows pointer actions and real screen sharing need the user's Windows session and OS/browser permissions.

## Reference documentation

- [Codex worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees), [Code review](https://learn.chatgpt.com/docs/code-review), [Long-running work](https://learn.chatgpt.com/docs/long-running-work) and [Skills](https://learn.chatgpt.com/docs/build-skills)
- [Antigravity surfaces](https://antigravity.google/docs/overview/), [Browser](https://antigravity.google/docs/browser/), [Agent capabilities](https://antigravity.google/docs/agent/) and [MCP Apps](https://antigravity.google/docs/mcp-apps/)
- [OpenCode providers](https://opencode.ai/docs/providers/), [MCP](https://opencode.ai/docs/mcp-servers/) and [LSP](https://opencode.ai/docs/lsp/)
- [Nous Research Hermes Agent documentation](https://hermesagent.com/docs)
- [OpenAI API](https://developers.openai.com/api/reference/resources/chat), [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages), [Google Gemini API](https://ai.google.dev/api/generate-content) and [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

- [Amazon Bedrock Chat Completions API](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions.html) and [Hugging Face Router Chat Completion](https://huggingface.co/docs/inference-providers/main/tasks/chat-completion)
