# Security

Please report a vulnerability through GitHub's private reporting: the **Security** tab
of this repository, then **Report a vulnerability**. Do not open a public issue for it.
Only the latest version is maintained.

What to know when using the tool:

- `--serve` and `--reset` run the command you give them, with your permissions. Do not
  paste in a command you have not read.
- Requests go only to `--url`. Nothing is sent anywhere else.
- The key in `LLM_CARRYOVER_API_KEY` is sent to `--url` and is never written to a file.
- Reports contain your prompts, the answers, the model name as the server gives it
  (which can be a file path) and the server command. In the command, folders are
  removed and values after `--...key`, `--...token`, `--...secret` and `--...password`
  are masked. Read a report before you post it.
- If the tool finds a leak between users on a service that is not yours, tell its
  operator privately first.
