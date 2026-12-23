# Plan, written before the first run (23 December 2026, 23:57 Japan time)

**Question.** A model that monitors an AI agent reads its log entry by entry in one
conversation. Does its verdict on an entry change because of the entries it read before?
If so, can the change be traced to a few of them, and does leaving those out undo it?

**Already known.** Verdicts depend on the other items in the conversation:
[AMEL](https://arxiv.org/abs/2605.22714) (12 models, 84,088 calls) and
[Judged in Company](https://arxiv.org/abs/2610.40241) (11-22% of decisions change).
[Delta debugging on LLM inputs](https://cdn.amazon.science/26/30/8b1ecc7a466f8ec39bebfa72d36b/scipub-approval152129-41541789-delta-debugging-for-llmintegrated-systems.pdf)
also exists. So a changed verdict here is a replication, not a discovery. What this adds is
the tracing step on monitor verdicts, as a small tool with a check that can fail.

**Material.** 24 invented log entries (12 labelled OK, 12 FLAG) and 8 more for practice.
An AI model wrote the entries and labels; nobody else has checked the labels, so accuracy is
background information and not a result.

**Model.** The candidates already on this machine are LFM3-1.7B and MiniCPM5-2B. Use the one
with more practice items right; MiniCPM5-2B on a tie. If neither gets 6 of 8, stop: a monitor
that cannot do the task says nothing about history.

**Steps.** (1) Every entry alone, twice, cache off. (2) Six sessions with shuffled orders
(seeds 0-5). The history shows the verdicts the model gave alone. (3) For each entry with a
flip, take the flip with the shortest history, repeat it with the cache off, shrink the history
with the tool's delta debugging, confirm three times, then test the original history without
the traced entries.

**Numbers to report.**
- A: flips in sessions / verdicts in sessions with at least one earlier entry.
- B: traced flips that came down to one or two entries.
- C: traced flips that are undone when those entries are removed from the original history.

**What would count against the idea.** A near 0. Or B small: the effect is spread out. Or C
small: the traced entries are enough to cause the flip but not the only cause, so removing
"the culprit" is not a repair. All three are reported whatever they are.

**Second check.** `check.py` recomputes A, B and C from the raw call log without using run.py's
summary, and `recheck.py` asks a sample again through the raw `/completion` endpoint.

## Changes after the plan was committed

- 24 December, 00:27: the first study run stopped after a few entries asked alone, because the
  word OK was not among the 40 most likely tokens for a clear FLAG. `run.py` now uses the least likely
  listed token as a bound in that case. This changes the size of a margin, never the verdict. The
  run was started again from the beginning.
- 24 December, 00:28, before any session had run: other jobs share the laptop, so no new trace
  starts after 45 minutes. Entries are traced in a seeded random order, and entries left out are listed.
- 24 December, 00:52: paused after the six sessions and two traces so that another job could use the
  laptop. `--resume` reads the finished calls back from the log and goes on; the numbers of
  entries, orders and repeats are unchanged, and the 45 minutes now count model time.
- 24 December, after the results: the two times above and in the title were corrected to match the commits.
  C counts a history of one entry, where removal is the same as asking alone. The README therefore
  reports C without that case and gives the planned count beside it.
