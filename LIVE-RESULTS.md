# Pavilion Mini v1 · December 17, 2026

One local timed pair per configuration. Each task uses a fresh fixture and a 300 second outer budget. Pavilion has a 120 second internal limit. Both tasks are small, previously seen and used during tuning. These results are descriptive and cannot predict performance on unseen repositories.

| System | SQL seconds | CSV seconds | Accepted outputs | Total seconds | Reported input + output |
|---|---:|---:|---:|---:|---:|
| Pavilion Auto, small edits low |7.91|7.67|2/2|15.58|2764 + 477|
| Pavilion Auto, small edits medium |6.28|25.94|2/2|32.22|2764 + 800|
| Codex CLI, default model |16.23|13.78|2/2|30.01|50752 + 542|
| Antigravity CLI, Gemini 4 Hydrogen High |47.44|52.96|2/2|100.39|46020 + 3499|

Pavilion edited isolated worktrees via MiniMax Flash, one tool call per task. Codex ran ephemeral read-only with its final output saved as the target. Antigravity returned its answer under response, while the first harness looked for result. Its original file receipts show zero and were preserved. The untouched response strings passed all eight content checks separately using query_checks and incident_checks. This is a content comparison, not equivalent autonomous editing. Wall times include startup. Cached input accounting differs. Codex reported 34620 cached tokens and Antigravity separately reported 94585 cache reads. No measured dollar costs were supplied.

Earlier baseline SQL took four calls and 14.31 seconds. CSV passed file grading but hit a rate limit during follow-up. Preloading alone reduced SQL to two calls but also hit a rate limit. The final-edit tool eliminates the need for a separate summary when the model explicitly chooses to finish a single replacement without checks. Completion alone does not guarantee correctness.

Two independent Kimi high effort probes received HTTP 503 after 16.05 and 15.36 seconds. Automatic fallback produced nonempty MiniMax replies in 8.06 and 20.50 additional seconds. Probes are excluded from task totals. Successful live Kimi generation remains unverified.

Run python -m pavilion.live_auto FRESH_DIRECTORY from the project root for an independent NVIDIA probe and trials. Supply NVIDIA_API_KEY via environment or the masked prompt. Add --skip-probe for the coding pair only. Each task allows six calls and stops the suite on rate limiting. Do not include credentials in command arguments.
