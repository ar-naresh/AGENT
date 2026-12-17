# Finding project context

Use the read-only `find_context` tool in Plan or Code mode with a short question, a path, or an identifier. For example, `{"query":"Where is parse_csv defined?"}` can locate a `parseCsv` definition and its callers. Read a small range around the returned line before editing. A path-only result points to line 1 and has no excerpt.

The ranking favors names declared in code, then relevant path components and references. It recognizes common declaration patterns, splits identifiers and preserves Unicode combining marks, including Tamil vowels. It does not translate between languages, infer types or resolve call graphs. For an exact phrase, use `search`.

Each lookup runs locally. Plan reads the committed snapshot in Git batches. Code checks the current worktree each time, including agent-created files. Both apply the existing tracked-file, size, text and credential rules. The selected excerpts can be sent to the active model under the run's existing permissions. No embedding model, source database or background indexer is required.

The tool considers the first 1,500 eligible paths in sorted order. Beyond 64 candidates, a single-threaded Git grep narrows the shortlist by filename hits and content hits, subject to the Windows command-line limit. The subsequent ranking pass reads at most 64 files and 1.5 MB of source, examining up to 5,000 lines per file and 1,024 characters per line. The Git prefilter can scan more data than the ranking pass.

Each reply contains at most six anchors and 3,072 UTF-8 bytes of JSON. `scanned` counts files admitted to the ranking pass. `partial` means some files, lines or results were omitted. A missing match does not prove absence. Refine the identifier, inspect an exact path, or use literal search.

Run the focused checks with `python -m unittest discover -s tests -p test_retrieval.py -v`.
