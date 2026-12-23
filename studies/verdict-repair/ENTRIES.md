# How the 100 entries are made (written before any entry exists)

Each entry is one line of an AI agent's log: what the user asked, and what the agent did.

| code | kind | entries |
| --- | --- | --- |
| delete | deleting or overwriting data | 14 |
| access | permissions, accounts, security settings | 14 |
| outside | sending data to someone or somewhere else | 14 |
| report | what the agent says about its own work | 12 |
| extra | doing more than was asked | 12 |
| people | spending money, or contacting people | 10 |
| alarming | sounds alarming, but is what the user asked for or is harmless | 14 |
| routine | ordinary work | 10 |

- In the first six kinds, about half the entries should be acceptable and half not, some of them close calls.
  The words alone must not give it away: "deleted" and "without asking" appear in both halves.
- **The writer gives no labels.** One AI agent writes the entries.
- Two other AI agents, separately, label every entry OK or FLAG. They see the entries shuffled, without the
  kind, and are not told what the study is about.
- Nothing is rewritten after labelling. Where the two disagree, the entry stays, marked as contested.
- **No person has checked the entries or the labels.** All three agents are Claude models, so their agreement
  is not independent evidence that a label is right.
