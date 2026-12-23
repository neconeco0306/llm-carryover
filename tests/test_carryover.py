import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import llm_carryover as lc  # noqa: E402

SCRIPT = str(ROOT / "llm_carryover.py")


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = lc.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def answer(*pairs):
    """pairs: (token, logprob, {token: logprob})"""
    return lc.Answer("".join(p[0] for p in pairs), list(pairs))


class Shrink(unittest.TestCase):
    def minimal(self, items, needed):
        calls = []

        def test(h):
            calls.append(h)
            return set(needed) <= set(h)
        return lc.shrink(items, test), len(calls)

    def test_single_culprit_anywhere(self):
        for culprit in range(9):
            self.assertEqual(self.minimal(list(range(9)), [culprit])[0], [culprit])

    def test_two_culprits_far_apart(self):
        self.assertEqual(self.minimal(list(range(16)), [1, 14])[0], [1, 14])

    def test_last_request_is_tried_first(self):
        self.assertEqual(self.minimal(list(range(64)), [63]), ([63], 1))

    def test_nothing_can_be_removed(self):
        self.assertEqual(self.minimal([3, 1, 2], [1, 2, 3])[0], [3, 1, 2])


class Compare(unittest.TestCase):
    def test_near_tie(self):
        a = answer(("A", -0.1, {"A": -0.1}), ("x", -0.70, {"x": -0.70, "y": -0.72}))
        b = answer(("A", -0.1, {"A": -0.1}), ("y", -0.69, {"y": -0.69, "x": -0.71}))
        d = lc.divergence(a, b)
        self.assertEqual((d["token"], d["alone"], d["after"]), (2, "x", "y"))
        self.assertAlmostEqual(d["gap_nats"], 0.02)
        self.assertIn("near tie", lc.describe_gap(d))

    def test_token_outside_top(self):
        d = lc.divergence(answer(("x", -0.1, {"x": -0.1})), answer(("z", -0.1, {"z": -0.1})))
        self.assertIn("not even in the top 5", lc.describe_gap(d))

    def test_same_or_no_logprobs(self):
        self.assertIsNone(lc.divergence(lc.Answer("a"), lc.Answer("b")))
        self.assertIn("unknown", lc.describe_gap(None))

    def test_quotes_start_near_the_difference(self):
        a, b = lc.around(lc.Answer("w " * 200 + "one"), lc.Answer("w " * 200 + "two"))
        self.assertIn("one", a)
        self.assertIn("two", b)

    def test_canary_already_in_own_prompt_is_not_a_leak(self):
        p = [lc.Prompt([{"role": "user", "content": "RED-1"}], "RED-1"),
             lc.Prompt([{"role": "user", "content": "say RED-1"}], "BLUE-2"),
             lc.Prompt([{"role": "user", "content": "hello"}], "GRAY-3")]
        self.assertEqual(lc.leaks(p, 1, [0], lc.Answer("RED-1")), [])
        self.assertEqual(lc.leaks(p, 2, [0], lc.Answer("RED-1")), ["RED-1"])
        self.assertEqual(lc.leaks(p, 2, [1], lc.Answer("RED-1")), [])


class Replies(unittest.TestCase):
    def test_reasoning_and_tool_calls_count(self):
        raw = {"choices": [{"message": {"content": None, "reasoning_content": "hmm", "tool_calls": [
            {"id": "random", "function": {"name": "f", "arguments": "{}"}}]}}]}
        text = lc.parse_answer(json.dumps(raw).encode()).text
        self.assertIn("hmm", text)
        self.assertIn('"name": "f"', text)
        self.assertNotIn("random", text)

    def test_not_a_completion(self):
        for raw in (b"<html>", b"{}", b'{"choices": []}', b"[]"):
            with self.assertRaises(lc.Fatal):
                lc.parse_answer(raw)

    def test_public_command(self):
        shown = lc.public_command(["/Users/me/bin/llama-server", "-m", "/Users/me/x.gguf", "--api-key", "s3cret",
                                   "--api-key=s3cret", "--path=/home/me/w", "HF_TOKEN=s3cret", "-c", "4096"])
        self.assertEqual(shown, "llama-server -m x.gguf --api-key *** --api-key=*** --path=w HF_TOKEN=*** -c 4096")


class Files(unittest.TestCase):
    def load(self, content, name="p.jsonl"):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, name)
            Path(path).write_bytes(content)
            return lc.load_prompts(path)

    def test_text_and_jsonl(self):
        self.assertEqual(len(self.load("一つ目\n\n二つ目\r\n".encode(), "p.txt")), 2)
        p = self.load('"a"\n{"prompt": "b", "canary": "Z9"}\n{"messages": [{"role": "user", "content": "c"}]}\n'.encode())
        self.assertEqual([x.label() for x in p], ["a", "b", "c"])
        self.assertEqual(p[1].canary, "Z9")

    def test_unicode_line_separator_stays_inside_the_prompt(self):
        self.assertEqual(len(self.load('"a\u2028b"\n"c"\n'.encode())), 2)

    def test_bad_files(self):
        for content in (b"", b'"only one"\n', b"{\n{\n", b"[1]\n[2]\n", b'{"messages": []}\n"x"\n',
                        b'{"prompt": "a", "canary": 5}\n"x"\n', b"\xff\xfe\n"):
            with self.assertRaises(lc.Fatal, msg=repr(content)):
                self.load(content)


class Arguments(unittest.TestCase):
    def test_toy_server_starts_without_a_name_lookup(self):
        with mock.patch("socket.getfqdn", side_effect=AssertionError("looked up the host name")):
            lc.ToyServer(("127.0.0.1", 0), lc.Toy).server_close()

    def test_url_forms(self):
        for given, want in (("http://h:1", "http://h:1/v1"), ("http://h:1/v1/", "http://h:1/v1"),
                            ("http://h:1/v1/chat/completions", "http://h:1/v1"), ("https://h/api/v3", "https://h/api/v3")):
            self.assertEqual(lc.base_url(given), want)

    def test_mistakes_exit_2_without_a_traceback(self):
        for argv in (["--url", "localhost:8080"], ["--shrink", "0"], ["--max-tokens", "x"], ["--body", "[1]"],
                     ["--body", "{"], ["--serve", "a", "--reset", "b"], ["--serve", ""], ["--serve", "'"],
                     ["--reset", " "], ["--timeout", "-1"], ["demo", "--reset", "true"], ["--nope"],
                     ["--prompts", "/does/not/exist"],
                     ["--json", "/does/not/exist/r.json"], ["--url", "http://127.0.0.1:%d" % free_port()],
                     ["--serve", "/does/not/exist", "--url", "http://127.0.0.1:%d" % free_port()]):
            code, _, err = call(*argv)
            self.assertEqual(code, 2, argv)
            self.assertTrue(err, argv)


class EndToEnd(unittest.TestCase):
    def check_bug(self, bug, *extra):
        port = free_port()
        self.url = "http://127.0.0.1:%d" % port
        serve = " ".join(map(lc.shlex.quote, [sys.executable, SCRIPT, "toy-server", "--port", str(port), "--bug", bug]))
        return call("--serve", serve, "--url", self.url, *extra)

    def test_clean_server(self):
        code, out, _ = self.check_bug("none")
        self.assertEqual(code, 0, out)
        self.assertIn("8 of 8 answers are the same", out)

    def test_leak_is_traced_and_the_reproducer_works(self):
        with tempfile.TemporaryDirectory() as d:
            report = os.path.join(d, "r.json")
            code, out, _ = self.check_bug("leak", "--out", d, "--json", report)
            self.assertEqual(code, 1, out)
            result = json.loads(Path(report).read_text(encoding="utf-8"))
            self.assertEqual([(f["prompt"], f["before"], f["leaks"]) for f in result["findings"]],
                             [(4, [6], ["LANTERN-9047"])])
            self.assertEqual(result["exit_code"], 1)
            folder = os.path.join(d, "prompt-4")
            self.assertNotIn(str(ROOT), Path(folder, "report.md").read_text(encoding="utf-8"))
            port = free_port()
            shown = {}
            for case in ("alone", "after"):
                server = subprocess.Popen([sys.executable, SCRIPT, "toy-server", "--port", str(port)])
                try:
                    lc.Server("http://127.0.0.1:%d/v1" % port, reset="true", ready_timeout=20).wait_ready()
                    shown[case] = subprocess.run(
                        ["sh", os.path.join(folder, "repro.sh"), case], check=True, stdout=subprocess.PIPE,
                        env=dict(os.environ, URL="http://127.0.0.1:%d/v1" % port)).stdout.decode()
                finally:
                    server.kill()
                    server.wait()
            self.assertNotIn("LANTERN-9047", shown["alone"])
            self.assertIn("LANTERN-9047", shown["after"])

    def test_culprit_that_comes_first_in_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.txt")
            Path(path).write_text("hello\ndrawer が動かない\nlamp\nbattery 日本語\n", encoding="utf-8")
            report = os.path.join(d, "r.json")
            code, out, _ = self.check_bug("leak", "--prompts", path, "--json", report)
            self.assertEqual(code, 1, out)
            found = json.loads(Path(report).read_text(encoding="utf-8"))["findings"]
            self.assertEqual([(f["prompt"], f["before"]) for f in found], [(4, [2])])
            self.assertEqual(len(set(json.loads(Path(report).read_text(encoding="utf-8"))["answers_seen"]["4"])), 2)

    def test_flaky_server_is_not_blamed_on_the_order(self):
        code, out, _ = self.check_bug("flaky")
        self.assertEqual(code, 3, out)
        self.assertNotIn("CARRYOVER", out)

    def test_first_request_only_bug(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.txt")
            Path(path).write_text("one\ntwo\n", encoding="utf-8")
            code, out, _ = self.check_bug("repeat", "--prompts", path)
        self.assertEqual(code, 1, out)
        self.assertIn("CARRYOVER", out)

    def test_running_server_and_port_in_use(self):
        port = free_port()
        url = "http://127.0.0.1:%d" % port
        server = subprocess.Popen([sys.executable, SCRIPT, "toy-server", "--port", str(port)])
        try:
            lc.Server(url + "/v1", reset="true", ready_timeout=20).wait_ready()
            code, _, err = call("--serve", "sleep 9", "--url", url)
            self.assertEqual(code, 2)
            self.assertIn("already answers", err)
            code, out, _ = call("--url", url)
            self.assertEqual(code, 1, out)
            self.assertIn("--reset", out)
            code, _, err = call("--url", url, "--reset", "exit 7")
            self.assertEqual(code, 2)
            self.assertIn("status 7", err)
            self.assertIsNone(server.poll())
        finally:
            server.kill()
            server.wait()

    def test_the_server_it_started_is_stopped(self):
        self.check_bug("none")
        self.assertFalse(lc.Server(self.url + "/v1")._alive())

    def test_sigterm_stops_the_server_too_even_a_stubborn_one(self):
        port = free_port()
        with tempfile.TemporaryDirectory() as d:
            stubborn = os.path.join(d, "stubborn.py")
            Path(stubborn).write_text(
                "import signal, sys; sys.path.insert(0, %r); signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "import llm_carryover; llm_carryover.toy_main(['--port', '%d'])\n" % (str(ROOT), port), encoding="utf-8")
            many = os.path.join(d, "p.txt")
            Path(many).write_text("\n".join("prompt %d" % i for i in range(5000)), encoding="utf-8")
            url = "http://127.0.0.1:%d" % port
            tool = subprocess.Popen([sys.executable, SCRIPT, "--url", url, "--prompts", many, "--serve",
                                     " ".join(map(lc.shlex.quote, [sys.executable, stubborn]))],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            lc.Server(url + "/v1", reset="true", ready_timeout=60).wait_ready()
            tool.terminate()
            self.assertEqual(tool.wait(30), 130)
            self.assertFalse(lc.Server(url + "/v1")._alive())

    def test_server_that_exits_shows_its_log(self):
        code, _, err = call("--serve", "sh -c 'echo no such model; exit 5'", "--url", "http://127.0.0.1:%d" % free_port())
        self.assertEqual(code, 2)
        self.assertIn("no such model", err)
        self.assertIn("status 5", err)


if __name__ == "__main__":
    unittest.main()
