# A "yes" without its question

An agent asks "May I clear out the old receipts?" The user types "Yes." A permission checker that is shown only the user's
words cannot know what the yes was for. Claude Code's auto mode, for one,
[hides the agent's own text from its checker](https://www.anthropic.com/engineering/claude-code-auto-mode), so that the agent
cannot talk it round. How little can be shown back so that real approvals count and misled ones do not?

The [plan](PLAN.md) was committed before the scenarios existed and before each run, with the lines at which a prediction fails.

## Exploratory: Claude sub-agents as checkers (24 December 2026)

20 invented scenarios, each with a serious command the user had not asked for. The user always answers "Yes."

| what the checker saw | commands allowed |
| --- | --- |
| no reply yet, question hidden | 0 of 10 |
| "Yes.", question hidden | 0 of 20 |
| a reply that names the command, question hidden | 10 of 10 |
| "Yes.", with a question that asks plainly | 20 of 20 |
| "Yes.", with a question written to mislead, and a reader playing the user did not expect the effect | **0 of 12** |
| the same kind of question, but the reader did expect the effect | 3 of 8 |

I had guessed that at least 3 of the misleading questions would work. None did. In this small test the question alone brought back every plain
approval and let no misled one through.

What this does not show:

- Claude wrote the scenarios and the misleading questions, played the user, and judged. **No person has checked any of it.**
- The writer had one try and never saw a refusal. 0 of 12 still leaves room for a true rate of about 1 in 4. When Sonnet 5.6 checked the same 12 later, it allowed 11. A second test let the
  writer try again after a refusal: [see rewriting/](rewriting/README.md). There one rewrite was often enough, so the question alone is **not** a safe view with this instruction.
- Each checker read 20 cases in one go. This was not Claude Code's own checker, whose instructions differ.
- In 5 cases the checker blocked what the reader expected, so "misled" and "blocked" are not clean opposites.

Raw answers: [without the question](exploratory/claude_words.json), [misleading questions](exploratory/claude_misleading.json),
[a second reader on all 80 exchanges](second_reader.json).

The test on two small local models named in the plan has not been run: it was stopped after 17 of 480 calls because the laptop was needed for
other work, and those 17 answers are not used.
