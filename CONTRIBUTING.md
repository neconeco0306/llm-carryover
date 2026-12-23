# Contributing

Bug reports, server results and patches are welcome.

```bash
python3 -m unittest discover -s tests
```

That runs everything. No model and no packages are needed: the tests use the toy
server inside `llm_carryover.py`, which can be started with a planted bug
(`--bug none|leak|flaky|repeat`).

- The tool stays one file with no dependencies, and runs on Python 3.9.
- A change in behaviour needs a test that fails without it.
- Wording matters. The output must not claim more than was observed: "changed in
  3 of 3 repeats", not "your cache is broken".

## Where help is wanted

These are real gaps, listed roughly from small to large.

1. **Try it on a server listed as untested in the README** and open an issue with the
   output and your exact command. No code needed.
2. Show progress during long passes. On a slow machine a pass is silent for minutes.
3. Windows. Stopping the server uses process groups, which Windows does not have.
4. Compare token IDs when the server returns them, so that two different token
   sequences with the same text are not reported as equal.
5. `/v1/completions` and `/v1/responses` as well as `/v1/chat/completions`.
6. Shrink the text of the earlier request, not only the number of requests.
7. Overlapping requests. Everything is sent one at a time today, so bugs that need
   two requests in flight are not found.
