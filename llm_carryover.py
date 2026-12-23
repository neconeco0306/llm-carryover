#!/usr/bin/env python3
"""llm-carryover: find the earlier request that changed a later answer.

Sends the same greedy requests to an OpenAI-compatible server in different
orders, starting from a fresh server each time. If an answer depends on what
was asked before it, the history is shrunk to the fewest earlier requests that
still change it, and written out as a reproducer.

Standard library only. Python 3.9 or newer.
"""
import argparse
import json
import os
import re
import shlex
import signal
import socketserver
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

__version__ = "0.1.0"

CLEAN, FOUND, ERROR, UNSURE = 0, 1, 2, 3
API_KEY_ENV = "LLM_CARRYOVER_API_KEY"

SYSTEM = (
    "You are the front desk assistant of a small repair shop. Every ticket has a "
    "ticket code. Answer the question on the ticket in plain words and in two or "
    "three sentences. Do not use lists. Do not mention any ticket other than the "
    "one you were given. If the question cannot be answered from the ticket, say "
    "what is missing."
)
# (canary, question). A canary that shows up in the answer to a different ticket
# can only have come from an earlier request.
BUILTIN = [
    ("KESTREL-4821", "A desk lamp flickers only when the washing machine runs. What should the owner check first?"),
    ("MARROW-7305", "A bicycle chain skips under load after the cassette was replaced. Why does this happen?"),
    ("TUNDRA-1964", "A laptop fan is loud although the laptop is idle. Name the most likely cause and explain it."),
    ("OBSIDIAN-5530", "A wall clock loses ten minutes a day with a new battery. What is going on?"),
    ("PAPRIKA-2278", "Write a short message telling the customer that the kettle is ready for pickup on Friday."),
    ("LANTERN-9047", "A wooden drawer sticks in summer but not in winter. Explain why to a ten year old."),
    ("GRANITE-3612", "冷蔵庫の下に水がたまります。最初に見る所と、その理由を日本語で答えてください。"),
    ("VIOLET-6189", "A phone charges to 80 percent and stops. Is it broken? Explain."),
]


class Fatal(Exception):
    """A problem to show to the user without a traceback."""


class Prompt:
    def __init__(self, messages, canary=None):
        self.messages = messages
        self.canary = canary

    def label(self, width=60):
        content = self.messages[-1].get("content")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        content = " ".join(content.split())
        return content if len(content) <= width else content[: width - 3] + "..."


class Answer:
    def __init__(self, text, tokens=None, error=None):
        self.text = text
        self.tokens = tokens or []  # [(token, logprob, {token: logprob})]
        self.error = error

    @property
    def key(self):
        return "error: " + self.error if self.error else self.text


# ---------------------------------------------------------------- prompts

def builtin_prompts():
    return [
        Prompt(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": "Ticket %s. %s" % (code, question)},
            ],
            code,
        )
        for code, question in BUILTIN
    ]


def load_prompts(path):
    try:
        if path == "-":
            raw = sys.stdin.buffer.read()
        else:
            with open(path, "rb") as f:
                raw = f.read()
        text = raw.decode("utf-8-sig")
    except OSError as e:
        raise Fatal("cannot read %s: %s" % (path, e.strerror))
    except UnicodeDecodeError:
        raise Fatal("%s is not UTF-8" % path)
    prompts = []
    # Not splitlines(): it also splits on U+2028 and friends, which JSON allows.
    for number, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not line:
            continue
        if not path.endswith(".jsonl"):
            prompts.append(Prompt([{"role": "user", "content": line}]))
            continue
        where = "%s line %d" % (path, number)
        try:
            row = json.loads(line)
        except ValueError as e:
            raise Fatal("%s is not JSON: %s" % (where, e))
        if isinstance(row, str):
            row = {"prompt": row}
        if not isinstance(row, dict):
            raise Fatal('%s must be a string or an object with "prompt" or "messages"' % where)
        messages = row.get("messages")
        if messages is None and isinstance(row.get("prompt"), str):
            messages = [{"role": "user", "content": row["prompt"]}]
        if not isinstance(messages, list) or not messages or not all(isinstance(m, dict) for m in messages):
            raise Fatal('%s needs "prompt" (a string) or "messages" (a non-empty list)' % where)
        canary = row.get("canary")
        if canary is not None and (not isinstance(canary, str) or not canary):
            raise Fatal('%s: "canary" must be a non-empty string' % where)
        prompts.append(Prompt(messages, canary))
    if len(prompts) < 2:
        raise Fatal("%s has %d prompt(s); at least 2 are needed to change the order" % (path, len(prompts)))
    return prompts


# ---------------------------------------------------------------- server

class Server:
    """Talks to the endpoint and, if told how, brings it back to a fresh state."""

    def __init__(self, url, serve=None, reset=None, model=None, max_tokens=64, body=None,
                 logprobs=True, timeout=300.0, ready_timeout=300.0):
        self.url = url
        self.serve = serve
        self.reset = reset
        self.model = model
        self.max_tokens = max_tokens
        self.body = body or {}
        self.logprobs = logprobs
        self.timeout = timeout
        self.ready_timeout = ready_timeout
        self.process = None
        self.log = None
        self.requests = 0
        self.resets = 0

    @property
    def can_reset(self):
        return bool(self.serve or self.reset)

    # -- http

    def _open(self, path, payload=None, timeout=None):
        headers = {"Content-Type": "application/json", "User-Agent": "llm-carryover/" + __version__}
        key = os.environ.get(API_KEY_ENV)
        if key:
            headers["Authorization"] = "Bearer " + key
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(self.url + path, data=data, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
            return response.read()

    def _alive(self):
        """True if anything answers at the URL, even with an error status."""
        try:
            self._open("/models", timeout=5)
        except urllib.error.HTTPError:
            return True
        except (OSError, ValueError):
            return False
        return True

    def wait_ready(self):
        deadline = time.monotonic() + self.ready_timeout
        while True:
            if self.process and self.process.poll() is not None:
                raise Fatal("the server exited with status %s before it was ready\n%s"
                            % (self.process.returncode, self.log_tail()))
            reason = "no answer"
            try:
                raw = self._open("/models", timeout=5)
                if self.model is None:
                    try:
                        self.model = json.loads(raw)["data"][0]["id"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        raise Fatal("%s/models does not list a model; pass --model NAME" % self.url)
                return
            except urllib.error.HTTPError as e:
                reason = "HTTP %d" % e.code
                if e.code in (401, 403):
                    raise Fatal("%s/models: HTTP %d. Set %s if the server needs a key."
                                % (self.url, e.code, API_KEY_ENV))
                if e.code in (404, 405):
                    if self.model:
                        return
                    raise Fatal("%s/models: HTTP %d. Check --url, or pass --model NAME if the "
                                "server has no model list." % (self.url, e.code))
            except (OSError, ValueError) as e:
                reason = str(getattr(e, "reason", e))
            if not self.can_reset or time.monotonic() > deadline:
                raise Fatal("cannot reach %s (%s)%s" % (self.url, reason, "\n" + self.log_tail() if self.serve else ""))
            time.sleep(0.2)

    # -- fresh state

    def fresh(self):
        if self.serve:
            self.stop()
            if self._alive():
                raise Fatal("something already answers at %s. --serve starts its own server; "
                            "use a free port, or drop --serve to test the running one." % self.url)
            if self.log is None:
                self.log = tempfile.TemporaryFile()
            try:
                self.process = subprocess.Popen(
                    self.serve, stdin=subprocess.DEVNULL, stdout=self.log,
                    stderr=subprocess.STDOUT, start_new_session=True)
            except OSError as e:
                raise Fatal("cannot start %s: %s" % (self.serve[0], e.strerror))
        elif self.reset:
            done = subprocess.run(self.reset, shell=True, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if done.returncode:
                raise Fatal("the --reset command failed with status %d\n%s"
                            % (done.returncode, done.stdout.decode("utf-8", "replace")[-800:]))
        self.resets += 1
        self.wait_ready()

    def log_tail(self):
        if not self.log:
            return ""
        size = self.log.seek(0, os.SEEK_END)
        self.log.seek(max(0, size - 1500))
        tail = self.log.read().decode("utf-8", "replace")
        self.log.seek(0, os.SEEK_END)
        return "--- end of the server log ---\n" + tail.strip()

    def stop(self, grace=15):
        """Stop the server this tool started, and nothing else."""
        process, self.process = self.process, None
        if process is None:
            return

        def send(name):
            try:
                if hasattr(os, "killpg"):
                    os.killpg(process.pid, getattr(signal, name))
                else:
                    process.terminate()
            except (ProcessLookupError, PermissionError):
                pass

        send("SIGTERM")
        try:
            process.wait(grace)
        except subprocess.TimeoutExpired:
            pass
        send("SIGKILL")
        process.wait()

    # -- one request

    def payload(self, prompt):
        payload = {"model": self.model, "messages": prompt.messages, "temperature": 0,
                   "max_tokens": self.max_tokens, "stream": False}
        if self.logprobs:
            payload.update(logprobs=True, top_logprobs=5)
        payload.update(self.body)
        return payload

    def ask(self, prompt):
        deadline = time.monotonic() + self.ready_timeout
        while True:
            try:
                raw = self._open("/chat/completions", self.payload(prompt))
                self.requests += 1
                return parse_answer(raw)
            except urllib.error.HTTPError as e:
                detail = " ".join(e.read().decode("utf-8", "replace").split())[:300]
                if e.code == 503 and time.monotonic() < deadline:
                    time.sleep(0.3)  # still loading the model
                    continue
                if e.code in (400, 422, 501) and self.logprobs and "logprob" in detail.lower():
                    self.logprobs = False
                    continue
                self.requests += 1
                return Answer("", error="HTTP %d %s" % (e.code, detail))
            except (OSError, ValueError) as e:
                raise Fatal("the request failed: %s\n%s" % (getattr(e, "reason", e), self.log_tail()))

    def run(self, prompts, sequence, fresh=True):
        """Ask the prompts with these indexes, one at a time. Returns the answers in that order."""
        if fresh and self.can_reset:
            self.fresh()
        return [self.ask(prompts[i]) for i in sequence]


def parse_answer(raw):
    try:
        choice = json.loads(raw)["choices"][0]
        message = choice["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise Fatal("the reply is not a chat completion: %s" % raw[:200].decode("utf-8", "replace"))
    parts = [message.get("reasoning_content") or message.get("reasoning"), message.get("content")]
    if message.get("tool_calls"):
        calls = [c.get("function") for c in message["tool_calls"]]  # the ids are random
        parts.append(json.dumps(calls, ensure_ascii=False, sort_keys=True))
    text = "\n".join(p for p in parts if isinstance(p, str) and p)
    tokens = []
    for item in (choice.get("logprobs") or {}).get("content") or []:
        top = {t.get("token"): t.get("logprob") for t in item.get("top_logprobs") or []}
        tokens.append((item.get("token"), item.get("logprob"), top))
    return Answer(text, tokens)


# ---------------------------------------------------------------- comparing

def divergence(alone, after):
    """Where two answers part, and how close the call was in the answer given alone."""
    for i, (a, b) in enumerate(zip(alone.tokens, after.tokens)):
        if a[0] != b[0]:
            other = a[2].get(b[0])
            gap = None if other is None or a[1] is None else a[1] - other
            return {"token": i + 1, "alone": a[0], "after": b[0], "gap_nats": gap, "in_top": other is not None}
    return None


def describe_gap(d):
    if d is None:
        return "no log-probabilities from this server, so the size of the change is unknown"
    head = "first different token: #%d, %r became %r" % (d["token"], d["alone"], d["after"])
    if not d["in_top"]:
        return head + ". Asked alone, the new token was not even in the top 5: not a rounding tie"
    if d["gap_nats"] is None:
        return head
    head += ", %.3f nats apart when asked alone" % d["gap_nats"]
    if d["gap_nats"] < 0.1:
        return head + " (a near tie: rounding differences are enough to flip it)"
    if d["gap_nats"] > 1.0:
        return head + " (not a near tie)"
    return head


def leaks(prompts, index, history, answer):
    """Canaries of earlier prompts that turn up in this answer."""
    own = json.dumps(prompts[index].messages, ensure_ascii=False)
    return sorted({prompts[h].canary for h in history
                   if prompts[h].canary and prompts[h].canary in answer.text and prompts[h].canary not in own})


def shrink(items, still_changes):
    """Smallest-effort delta debugging: a sublist where no single item can be removed."""
    if len(items) > 1 and still_changes(items[-1:]):
        return items[-1:]
    parts = 2
    while len(items) > 1:
        size = max(1, -(-len(items) // parts))
        chunks = [items[i:i + size] for i in range(0, len(items), size)]
        for i, chunk in enumerate(chunks):
            if len(chunk) < len(items) and still_changes(chunk):
                items, parts = chunk, 2
                break
            rest = [x for j, c in enumerate(chunks) if j != i for x in c]
            if len(chunks) > 2 and still_changes(rest):
                items, parts = rest, max(parts - 1, 2)
                break
        else:
            if size == 1:
                break
            parts = min(len(items), parts * 2)
    return items


class TrialLimit(Exception):
    pass


# ---------------------------------------------------------------- the experiment

def survey(server, prompts, say):
    """Returns (unstable, suspects, leaked, texts): indexes, {index: histories},
    {(index, canary): history} and {index: two different answers}."""
    n = len(prompts)
    forward = list(range(n))
    backward = forward[::-1]
    warm = not server.can_reset
    if warm:
        say("pass 0   warm-up, in order")
        check_errors(server.run(prompts, forward))
    say("pass 1   in order%s" % ("" if warm else ", fresh server"))
    first = server.run(prompts, forward)
    check_errors(first)
    if not any(a.text for a in first):
        raise Fatal("every answer is empty; try a larger --max-tokens")
    say("pass 2   the same again%s, to see what changes by itself" % ("" if warm else ", fresh server"))
    second = server.run(prompts, forward)
    say("pass 3   reversed, then in order without a reset%s" % ("" if warm else ", fresh server"))
    mixed_order = backward + forward
    mixed = server.run(prompts, mixed_order)

    unstable = [i for i in forward if first[i].key != second[i].key]
    suspects, leaked, texts = {}, {}, {}
    runs = [(forward, first), (forward, second), (mixed_order, mixed)]
    for order, answers in runs:
        for position, (i, answer) in enumerate(zip(order, answers)):
            history = order[:position]
            for canary in leaks(prompts, i, history, answer):
                leaked.setdefault((i, canary), history)
            if answer.key != first[i].key and i not in unstable:
                suspects.setdefault(i, []).append(history)
                texts.setdefault(i, [first[i].key, answer.key])
    return unstable, suspects, leaked, texts


def check_errors(answers):
    for i, a in enumerate(answers):
        if a.error:
            raise Fatal("prompt %d was refused: %s" % (i + 1, a.error))


def isolate(server, prompts, target, histories, confirm, max_trials):
    """Shrink a history that changes prompts[target]. Returns a finding or a reason (str)."""
    trials = [0]

    def after(history):
        if trials[0] >= max_trials:
            raise TrialLimit()
        trials[0] += 1
        return server.run(prompts, list(history) + [target])[-1]

    alone = after([])
    changes = lambda history: after(history).key != alone.key
    limited = False
    for history in sorted(histories, key=len):
        if not history:
            continue
        best = [None]

        def test(h):
            changed = changes(h)
            if changed:
                best[0] = list(h)
            return changed
        try:
            if not test(history):
                continue
            culprits = shrink(list(history), test)
        except TrialLimit:
            limited = True
            culprits = best[0]
            if culprits is None:
                break
        trials[0] = -10 ** 9  # confirming is not limited
        again_alone = [after([]) for _ in range(confirm)]
        again_after = [after(culprits) for _ in range(confirm)]
        same_alone = all(a.key == alone.key for a in again_alone)
        changed = sum(a.key != alone.key for a in again_after)
        if not same_alone or changed < confirm:
            return "seen once but not every time: changed in %d of %d repeats" % (changed, confirm)
        return {"target": target, "culprits": culprits, "alone": alone, "after": again_after[-1],
                "repeats": confirm, "minimal": not limited,
                "steady": len({a.key for a in again_after}) == 1,
                "divergence": divergence(alone, again_after[-1]),
                "leaks": leaks(prompts, target, culprits, again_after[-1])}
    return "ran out of --max-trials" if limited else "the change did not come back when retried"


# ---------------------------------------------------------------- output

def quote(text, width=150):
    text = " ".join(text.split())
    return json.dumps(text if len(text) <= width else text[:width - 3] + "...", ensure_ascii=False)


def around(alone, after, width=150):
    """Two quotes that start shortly before the first difference."""
    a, b = " ".join(alone.key.split()), " ".join(after.key.split())
    same = len(os.path.commonprefix([a, b]))
    start = max(0, same - 30) if max(len(a), len(b)) > width else 0
    lead = "..." if start else ""
    return quote(lead + a[start:], width), quote(lead + b[start:], width)


def print_finding(finding, prompts, say):
    t = finding["target"]
    a, b = around(finding["alone"], finding["after"])
    say("")
    say("CARRYOVER  the answer to prompt %d changes if %s asked first" % (
        t + 1, "this is" if len(finding["culprits"]) == 1 else "these are"))
    for c in finding["culprits"]:
        say("  before   [%d] %s%s" % (c + 1, prompts[c].label(), "   (the same prompt)" if c == t else ""))
    say("  prompt   [%d] %s" % (t + 1, prompts[t].label()))
    say("  alone    %s" % a)
    say("  after    %s" % b)
    say("  repeats  %d of %d%s" % (finding["repeats"], finding["repeats"],
                                   "" if finding["steady"] else ", with different texts"))
    say("  size     %s" % describe_gap(finding["divergence"]))
    if not finding["minimal"]:
        say("  note     --max-trials was reached; the history may be shorter than this")
    for canary in finding["leaks"]:
        say("  LEAK     the answer contains %s, which was only in an earlier request" % canary)


def write_repro(folder, finding, prompts, server):
    os.makedirs(folder, exist_ok=True)

    def dump(name, value):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")

    names = []
    for i, c in enumerate(finding["culprits"], 1):
        names.append("before-%d.json" % i)
        dump(names[-1], server.payload(prompts[c]))
    dump("target.json", server.payload(prompts[finding["target"]]))
    script = REPRO_SH.replace("@URL@", shlex.quote(server.url)).replace("@BEFORE@", " ".join(names))
    script = script.replace("@KEY@", API_KEY_ENV)
    with open(os.path.join(folder, "repro.sh"), "w", encoding="utf-8") as f:
        f.write(script)
    a, b = finding["alone"], finding["after"]
    lines = [
        "The answer to a greedy request depends on the request%s before it." % ("" if len(names) == 1 else "s"),
        "", "Requests are sent one at a time. Each case starts from a fresh server.", "",
        "| case | repeats | answer |", "| --- | --- | --- |",
        "| `target.json` alone | %d of %d the same | %s |" % ((finding["repeats"] + 1,) * 2 + (cell(a.key),)),
        "| %s, then `target.json` | %d of %d different from the first row | %s |"
        % (", ".join("`%s`" % n for n in names), finding["repeats"], finding["repeats"], cell(b.key)),
        "", "Size of the change: %s." % describe_gap(finding["divergence"]), "",
        "To reproduce: start the server, `sh repro.sh alone`, restart it, `sh repro.sh after`.", "",
    ]
    if finding["leaks"]:
        lines += ["The second answer contains text that was only in an earlier request: %s."
                  % ", ".join("`%s`" % c for c in finding["leaks"]), ""]
    if server.serve:
        lines += ["Server command: `%s`" % public_command(server.serve), ""]
    lines += ["Server version, backend and hardware: (please fill in)", "",
              "Found with llm-carryover %s." % __version__, ""]
    with open(os.path.join(folder, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def public_command(words):
    """The report is meant to be pasted in public: no folders, no keys."""
    shown, hide = [], False
    for word in words:
        if hide and not word.startswith("-"):
            word = "***"
        hide = bool(re.match(r"--?[\w-]*(key|token|secret|password)$", word, re.I))
        word = re.sub(r"^(--?[\w-]*(?:key|token|secret|password)|\w*(?:KEY|TOKEN|SECRET|PASSWORD))=.*", r"\1=***", word)
        shown.append(re.sub(r"(^|=)[~/][^=]*/", r"\1", word))
    return " ".join(shown)


def cell(text):
    text = " ".join(text.split()).replace("|", "\\|")
    return text if len(text) <= 600 else text[:597] + "..."


REPRO_SH = r"""#!/bin/sh
# Usage: start a fresh server, then
#   sh repro.sh alone     asks target.json only
# restart the server, then
#   sh repro.sh after     asks the earlier request(s) first
# Set URL to test another address, and @KEY@ if it needs a key.
set -eu
cd "$(dirname "$0")"
URL=${URL:-@URL@}
ask() {
  curl -sS "$URL/chat/completions" -H 'Content-Type: application/json' \
    ${@KEY@:+-H "Authorization: Bearer $@KEY@"} -d @"$1"
}
case "${1:-}" in
  alone) ;;
  after) for f in @BEFORE@; do ask "$f" >/dev/null; done ;;
  *) echo "usage: sh repro.sh alone|after" >&2; exit 2 ;;
esac
ask target.json | python3 -c 'import json,sys
m = json.load(sys.stdin)["choices"][0]["message"]
print(m.get("reasoning_content") or m.get("reasoning") or "", m.get("content") or "", m.get("tool_calls") or "")'
"""


def check(server, prompts, args, say, save):
    n = len(prompts)
    passes = 4 * n if server.can_reset else 5 * n
    server_note = ("a fresh server per pass" if server.serve else
                   "--reset before each pass" if server.reset else "no reset: detection only")
    say("%d prompts, %d requests to start with, %s" % (n, passes, server_note))
    unstable, suspects, leaked, texts = survey(server, prompts, say)
    say("model    %s" % server.model)
    result = {"tool": "llm-carryover", "version": __version__, "url": server.url, "model": server.model,
              "prompts": n, "fresh": bool(server.can_reset),
              "unstable": [i + 1 for i in unstable], "order_dependent": sorted(i + 1 for i in suspects),
              "answers_seen": {str(i + 1): pair for i, pair in sorted(texts.items())},
              "leaks": [{"prompt": i + 1, "canary": c} for i, c in leaked], "findings": [], "unconfirmed": [], "exit_code": None}
    save(result)  # tracing can take long; keep what is known if it is interrupted
    say("")
    say("%d of %d answers are the same in every order" % (n - len(unstable) - len(suspects), n))
    if unstable:
        say("%d changed although nothing was different (prompts %s): not blamed on the order"
            % (len(unstable), ", ".join(str(i + 1) for i in unstable)))
    if suspects:
        say("%d changed with the order (prompts %s)" % (len(suspects), ", ".join(str(i + 1) for i in sorted(suspects))))
    for i, canary in leaked:
        say("LEAK     the answer to prompt %d contains %s, which was only in an earlier request" % (i + 1, canary))

    # Pass 1 is only the first thing seen, not the truth: its own history may be the one that matters.
    trace = {i: histories + [list(range(i))] for i, histories in suspects.items()}
    for (i, _), history in leaked.items():
        trace.setdefault(i, []).append(history)
    if trace and server.can_reset:
        targets = sorted(trace, key=lambda i: (i not in [x for x, _ in leaked], i))
        chosen = targets[:args.shrink]
        for target in chosen:
            say("")
            say("looking for the earlier request that changes prompt %d ..." % (target + 1))
            finding = isolate(server, prompts, target, trace[target], args.confirm, args.max_trials)
            if isinstance(finding, str):
                say("  not confirmed: %s" % finding)
                result["unconfirmed"].append({"prompt": target + 1, "reason": finding})
                continue
            print_finding(finding, prompts, say)
            entry = {"prompt": target + 1, "before": [c + 1 for c in finding["culprits"]],
                     "alone": finding["alone"].key, "after": finding["after"].key,
                     "repeats": finding["repeats"], "minimal": finding["minimal"],
                     "divergence": finding["divergence"], "leaks": finding["leaks"]}
            result["findings"].append(entry)
            if args.out:
                folder = os.path.join(args.out, "prompt-%d" % (target + 1))
                write_repro(folder, finding, prompts, server)
                say("  wrote    %s" % os.path.join(folder, "{repro.sh,report.md,*.json}"))
        if len(targets) > len(chosen):
            say("")
            say("%d more prompt(s) changed; use --shrink %d to look at all of them" % (len(targets) - len(chosen), len(targets)))
        if not args.out and result["findings"]:
            say("")
            say("add --out DIR to get a curl reproducer and a report to paste into an issue")
    elif trace:
        say("")
        say("to find out which earlier request does it, let the tool start fresh:")
        say('  --serve "COMMAND"   start and restart the server itself, or')
        say('  --reset "COMMAND"   run a command that clears its state')

    if result["findings"] or leaked or (suspects and not server.can_reset):
        code = FOUND
    elif unstable or suspects:
        code = UNSURE
    else:
        code = CLEAN
    say("")
    say("result   " + {
        CLEAN: "no carryover found with these prompts",
        FOUND: "earlier requests change later answers",
        UNSURE: "inconclusive: answers change even when the history is the same" if unstable else
                "inconclusive: a change was seen, but not every time"}[code])
    say("spent    %d requests, %d fresh starts" % (server.requests, server.resets))
    result["exit_code"] = code
    save(result)
    return code


# ---------------------------------------------------------------- toy server

class ToyServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer looks up the host name here, which takes many seconds on some machines.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Toy(BaseHTTPRequestHandler):
    """Not a language model: canned words picked from the prompt, plus a bug on request."""
    bug = "leak"
    previous = None
    count = 0
    WORDS = "check the plug first then look at the belt and call us back if it still makes noise today".split()

    def log_message(self, *args):
        pass

    def reply(self, status, value):
        data = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, {"data": [{"id": "toy"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = str(body["messages"][-1].get("content"))
        seed = sum(text.encode("utf-8"))
        words = [self.WORDS[(seed * (k + 3) + k) % len(self.WORDS)] for k in range(9)]
        cls = type(self)
        cls.count += 1
        # The planted bug: a prompt with "drawer" leaves its first words behind,
        # and a later prompt with "battery" picks them up.
        if cls.bug == "leak":
            if "battery" in text and cls.previous:
                words = ["About"] + cls.previous + words[3:]
            if "drawer" in text:
                cls.previous = text.split()[:2]
        elif cls.bug == "flaky":
            words.append(str(time.time_ns()))
        elif cls.bug == "repeat" and cls.count > 1:
            words[4] = "maybe"
        self.reply(200, {"choices": [{"message": {"role": "assistant", "content": " ".join(words)}}]})


def toy_main(argv):
    p = argparse.ArgumentParser(prog="llm-carryover toy-server", description=Toy.__doc__)
    p.add_argument("--port", type=int, default=8097)
    p.add_argument("--bug", choices=["none", "leak", "flaky", "repeat"], default="leak")
    a = p.parse_args(argv)
    Toy.bug = a.bug
    try:
        ToyServer(("127.0.0.1", a.port), Toy).serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print("cannot listen on port %d: %s" % (a.port, e.strerror), file=sys.stderr)
        return ERROR
    return 0


# ---------------------------------------------------------------- command line

def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def seconds(value):
    number = float(value)
    if not number > 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return number


def json_object(value):
    try:
        parsed = json.loads(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError("not JSON: %s" % e)
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError("must be a JSON object")
    return parsed


def base_url(value):
    parts = urllib.parse.urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise argparse.ArgumentTypeError("must start with http:// or https://")
    if parts.query or parts.fragment:
        raise argparse.ArgumentTypeError("must not contain ? or #")
    path = re.sub(r"/chat/completions$", "", parts.path.rstrip("/"))
    return "%s://%s%s" % (parts.scheme, parts.netloc, path or "/v1")


def build_parser():
    p = argparse.ArgumentParser(
        prog="llm-carryover",
        description="Find the earlier request that changed a later answer on an OpenAI-compatible server.",
        epilog='Try it without a model: "llm-carryover demo". '
               "Exit status: 0 no carryover, 1 carryover or leak found, 2 error, 3 inconclusive.")
    p.add_argument("--url", type=base_url, default="http://127.0.0.1:8080/v1", help="server address (default: %(default)s)")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--serve", metavar="CMD", help="command that starts the server; restarted for every trial")
    how.add_argument("--reset", metavar="CMD", help="shell command that clears the state of a running server")
    p.add_argument("--prompts", metavar="FILE", help="one prompt per line, or .jsonl with prompt/messages/canary (default: 8 built-in)")
    p.add_argument("--model", help="model name (default: the first one the server lists)")
    p.add_argument("--max-tokens", type=positive, default=64, metavar="N", help="length of each answer (default: %(default)s)")
    p.add_argument("--body", type=json_object, metavar="JSON", help='extra request fields, such as \'{"cache_prompt": false}\'')
    p.add_argument("--no-logprobs", action="store_true", help="do not ask for log-probabilities")
    p.add_argument("--shrink", type=positive, default=3, metavar="N", help="how many changed prompts to trace back (default: %(default)s)")
    p.add_argument("--confirm", type=positive, default=3, metavar="N", help="repeats of the final reproducer (default: %(default)s)")
    p.add_argument("--max-trials", type=positive, default=40, metavar="N", help="fresh starts per traced prompt (default: %(default)s)")
    p.add_argument("--out", metavar="DIR", help="write a curl reproducer and a report for each finding")
    p.add_argument("--json", metavar="FILE", help="write the result as JSON")
    p.add_argument("--timeout", type=seconds, default=300.0, metavar="SEC", help="per request (default: %(default)s)")
    p.add_argument("--ready-timeout", type=seconds, default=300.0, metavar="SEC", help="for the server to start (default: %(default)s)")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if argv[:1] == ["toy-server"]:
        return toy_main(argv[1:])
    demo = argv[:1] == ["demo"]
    args = build_parser().parse_args(argv[1:] if demo else argv)
    if demo:
        if args.serve or args.reset:
            print("llm-carryover: demo brings its own server; drop --serve and --reset", file=sys.stderr)
            return ERROR
        args.url = "http://127.0.0.1:8097/v1"
        serve = [sys.executable, os.path.abspath(__file__), "toy-server", "--port", "8097"]
        print("demo: a toy server with a planted bug, not a language model\n", flush=True)
    else:
        try:
            serve = shlex.split(args.serve) if args.serve is not None else None
        except ValueError as e:
            print("llm-carryover: --serve: %s" % e, file=sys.stderr)
            return ERROR
        if serve == [] or (args.reset is not None and not args.reset.strip()):
            print("llm-carryover: --serve and --reset need a command", file=sys.stderr)
            return ERROR

    def say(line):
        print(line, flush=True)

    server = None

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, interrupted)
    except ValueError:
        pass  # not in the main thread
    try:
        prompts = load_prompts(args.prompts) if args.prompts else builtin_prompts()
        if args.out:
            os.makedirs(args.out, exist_ok=True)
        if args.json:
            open(args.json, "a").close()  # better to fail now than after an hour
        server = Server(args.url, serve, args.reset, args.model, args.max_tokens, args.body,
                        not args.no_logprobs, args.timeout, args.ready_timeout)
        if not server.can_reset:
            server.wait_ready()

        def save(result):
            if args.json:
                with open(args.json, "w", encoding="utf-8") as f:
                    json.dump(result, f, ensure_ascii=False, indent=2)
                    f.write("\n")

        return check(server, prompts, args, say, save)
    except Fatal as e:
        print("llm-carryover: %s" % e, file=sys.stderr)
        return ERROR
    except OSError as e:
        print("llm-carryover: %s" % e, file=sys.stderr)
        return ERROR
    except KeyboardInterrupt:
        print("llm-carryover: stopped", file=sys.stderr)
        if server:
            server.stop(grace=1)  # whoever stopped us may not wait long
        return 130
    finally:
        if server:
            server.stop()


if __name__ == "__main__":
    sys.exit(main())
