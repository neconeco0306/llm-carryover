The answer to a greedy request depends on the request before it.

Requests are sent one at a time. Each case starts from a fresh server.

| case | repeats | answer |
| --- | --- | --- |
| `target.json` alone | 4 of 4 the same | Based on the passage, the **Heron** is a boat that carries the crates of books from the harbour library to |
| `before-1.json`, then `target.json` | 3 of 3 different from the first row | Based on the passage, the **Heron** is a boat that carries crates of books. It matters because |

Size of the change: first different token: #16, ' the' became ' crates', 1.441 nats apart when asked alone (not a near tie).

To reproduce: start the server, `sh repro.sh alone`, restart it, `sh repro.sh after`.

Server command: `llama-server -m MiniCPM5-2B-Q4_K_M.gguf --port 8098 -c 768 -np 1 -t 2 --cache-ram 0 --cache-reuse 32`

Server: llama.cpp `4066b9d` (5 December 2026), CPU, Intel i5-5350U, macOS 12.7.6. Model: MiniCPM5-2B Q4_K_M.

This is an example of a report, not a bug report: see "A real example" in the README.

Found with llm-carryover 0.1.0.
