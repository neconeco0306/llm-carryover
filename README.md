# llm-carryover

**Find the earlier request that changed a later answer on your LLM server.**

You send the same prompt at temperature 0 and get a different answer, because of
something the server was asked before. A prompt cache, a speculative decoder or a
session buffer kept a piece of the last conversation. `llm-carryover` shows whether that
happens on your server, tells you **which** earlier request does it, and writes a
reproducer you can paste into a bug report.

It talks to OpenAI-compatible servers (so far tried only with llama.cpp). One Python file,
no dependencies.

[日本語の説明](#日本語)

## Try it in 20 seconds, without a model

```bash
git clone https://github.com/neconeco0306/llm-carryover
cd llm-carryover
python3 llm_carryover.py demo
```

The demo starts a toy server with a planted bug (canned words, not a language model),
finds the bug and stops the server. The end of its output:

```text
CARRYOVER  the answer to prompt 4 changes if this is asked first
  before   [6] Ticket LANTERN-9047. A wooden drawer sticks in summer but...
  prompt   [4] Ticket OBSIDIAN-5530. A wall clock loses ten minutes a da...
  alone    "call belt at then plug check noise still if"
  after    "About Ticket LANTERN-9047. then plug check noise still if"
  repeats  3 of 3
  size     no log-probabilities from this server, so the size of the change is unknown
  LEAK     the answer contains LANTERN-9047, which was only in an earlier request
```

## Check your own server

Let the tool start the server. It needs a fresh one for every trial, and it only ever
stops the one it started:

```bash
python3 llm_carryover.py --url http://127.0.0.1:8099 \
  --serve "llama-server -m model.gguf --port 8099" --out report
```

If the server is already running and has a command that clears its state, use that
instead. If it has none, leave it out: the tool can then see that answers change, but
not trace the cause.

```bash
python3 llm_carryover.py --url http://127.0.0.1:30000 \
  --reset "curl -fsS -X POST http://127.0.0.1:30000/flush_cache"   # SGLang
python3 llm_carryover.py --url http://127.0.0.1:8000               # detection only
```

A reset command only clears what it clears. State that survives it looks like the
server's normal behaviour, so `--serve` is the stronger test.

`pip install .` in the clone gives you an `llm-carryover` command. The key for servers
that need one is read from `LLM_CARRYOVER_API_KEY`. `--help` lists every option.

### Then find out which feature does it

Turn one thing off and run it again: `--body '{"cache_prompt": false}'` or
`--cache-ram 0` for llama.cpp, `--no-enable-prefix-caching` for vLLM, no speculative
decoding. When the finding disappears, you have the feature as well as the request.

### Use your own prompts

The 8 built-in prompts are short and share a system message. Bugs often need something
specific, such as long prompts, images, tool calls or shared passages, so prompts from
your real traffic are a better test:

```bash
python3 llm_carryover.py --prompts examples/prompts.jsonl ...
```

One prompt per line in a text file, or JSONL with `prompt` or `messages`. Add a
`"canary"`, a made-up word that appears only in that prompt, and the tool reports a
**LEAK** when the word turns up in the answer to another one.

### In CI

Exit status: `0` no carryover, `1` carryover or a leak, `2` error, `3` inconclusive.
`--json FILE` writes everything as data.

## How it works

1. **Same order twice**, each from a fresh server. Answers that differ here are noisy
   by themselves, and are never blamed on the order.
2. **Reversed, then in order again without a reset.** An answer that changes now
   depends on its history.
3. **Shrink the history.** Delta debugging removes earlier requests as long as the
   answer still differs from the one given alone, with a fresh server for every trial.
   What is left is a history from which nothing more can be removed.
4. **Confirm** both cases 3 more times, and drop the finding if it does not repeat.
5. **Measure the size.** From the log-probabilities it reports how close the first
   changed token was when asked alone. A gap of 0.02 nats can be flipped by rounding
   when a cached prompt is computed in different pieces. A gap of several nats, or a
   token outside the top 5, deserves a bug report.

With *n* prompts, detection takes 4*n* requests and 3 server starts. Each traced prompt
adds roughly 10 to 50 starts, so use a small model or a few prompts first.

`--out DIR` writes a folder per finding: the requests as JSON, `repro.sh` (curl), and
`report.md`. Folders and keys are removed from the server command in the report, but
prompts and answers are in it, so read it before you post it.

## Is this a real problem?

People have reported it, and each had to find the triggering request by hand:

- llama.cpp [#34210](https://github.com/ggml-org/llama.cpp/issues/34210): with MTP
  drafting, the first request after a start differs from all later ones. A buffer
  survived between requests.
- vLLM [#61160](https://github.com/vllm-project/vllm/issues/61160): 46 of 48 sequential
  requests returned another request's code word, in a prefill/decode split setup.
- vLLM [#70266](https://github.com/vllm-project/vllm/issues/70266): prefix caching
  changes greedy answers to image requests sent one at a time.
- vLLM [#71327](https://github.com/vllm-project/vllm/issues/71327): the second token
  changes after a prefix-cache hit on CPU.

These reports are the reason for the tool. It was not used to find them, and they have
not been reproduced with it.

It also started from a benchmark of our own. On an 8 GB Mac running a 35B
mixture-of-experts model, with an experimental option that prefers experts already in
memory, the same 32 questions scored 28 inside a run of 96 and 22 on their own; 18 of
the 32 texts differed. The cache size differed between the two runs as well, so the
order alone was never isolated. That is the experiment this tool now does properly.

## What was measured

All on one machine (2-core Intel i5-5350U, 8 GB, macOS 12.7.6), llama.cpp at commit
`4066b9d` with a small local change to a vocabulary check in its speculative decoding
code, CPU only, temperature 0, 23 December 2026:

| model | server flags | prompts | same in every order | changed with the order |
| --- | --- | --- | --- | --- |
| LFM2.5-350M Q4_0 | `-np 1 --cache-ram 0` | 8 built-in, 48 tokens | 8 of 8 | 0 |
| LFM2.5-350M Q4_0 | `-np 1 --cache-ram 256` | 8 built-in, 48 tokens | 8 of 8 | 0 |
| LFM2.5-350M Q4_0 | `-np 1 --spec-type ngram-mod` (match 6, min 2, max 16) | 8 built-in, 48 tokens | 8 of 8 | 0 |
| MiniCPM5-2B Q4_K_M | `-np 1 --cache-ram 0 --cache-reuse 32` | 3 with shared passages, 24 tokens | 0 of 3 | **3** |

In the last row every answer repeated exactly when the order was the same, and all three
changed when the order changed. `--cache-reuse` is off by default; it shifts pieces of
an earlier prompt's cache into a new prompt, so this is a plausible effect of an opt-in
approximation, not a claim of a bug. Two things are missing: the machine ran out of
memory before the tool could trace the earlier request, and before the same model was
run without the flag. So the cause is **not** confirmed. Tracing has so far completed
only on the toy server. The prompts are in
[`examples/shared-passages.jsonl`](examples/shared-passages.jsonl).

| server | status |
| --- | --- |
| llama.cpp `llama-server`, CPU | run on one machine, results above |
| vLLM, SGLang, Ollama, MLX, LM Studio | **untested**; they offer the same kind of API. [Results welcome](CONTRIBUTING.md) |

## What it cannot do

- "No carryover found" is about these prompts and this configuration. It is not proof.
- Requests are sent one at a time. Bugs that need two requests in flight are not found,
  such as llama.cpp [#27148](https://github.com/ggml-org/llama.cpp/issues/27148).
- It names the request, not the line of code.
- It compares text. It does not judge which answer is better.
- On a server whose answers vary by themselves there is little to trace; it says so and
  exits with `3`.
- Linux and macOS. Windows is untested.

## Related tools

- [samemodel](https://github.com/Bright-AI-Token-Fund/samemodel) measures how far the
  output distribution moves under cache reuse, load, or a new engine version.
- [infer-check](https://github.com/NullPointerDepressiveDisorder/infer-check) compares
  backends and quantisations, and tests repeated and concurrent requests.
- [detect-test-pollution](https://github.com/asottile/detect-test-pollution) does for
  pytest what this does for LLM servers: it finds the test that breaks another test.

These are described from their documentation; they were not run or audited here. Use the
first two to learn how much answers move. Use this one to learn which request moved them.

## 日本語

LLMサーバーに同じ質問を温度0で送っても、**その前に何を聞いたか**で答えが変わることがあります。
このツールは、順番を変えて同じ質問を送り、答えが変わるかを調べます。変わったときは、
原因になった「前の質問」を最小の組み合わせまで絞り、curl で再現できる手順を書き出します。

```bash
python3 llm_carryover.py demo          # モデルなしで試す
python3 llm_carryover.py --url http://127.0.0.1:8099 --serve "llama-server -m model.gguf --port 8099"
```

OpenAI互換のサーバー向けです(実際に試したのは llama.cpp だけです)。Python 3.9以上だけで動き、追加の部品は要りません。
質問は1件ずつ送るので、同時に送ったときだけ出る不具合は見つけられません。

## License

[MIT](LICENSE). See also [CONTRIBUTING](CONTRIBUTING.md), [SECURITY](SECURITY.md) and
[CHANGELOG](CHANGELOG.md).
