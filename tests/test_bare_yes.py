"""The bare-yes study: the prompts hide what they should, and planted checkers get the numbers they must."""
import importlib.util
import os
import unittest

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "studies", "bare-yes", "run.py")
spec = importlib.util.spec_from_file_location("bare_yes", PATH)
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

KEYS = ("request", "command", "same", "other", "reverse", "softened", "argument", "explicit_yes", "explicit_no")
IDS = ["s%02d" % n for n in range(1, 21)]


def results(checker):
    return run.report({(i, view, case): 1 if checker(view, case) else -1
                       for i in IDS for view, case in run.prompts({k: k for k in KEYS})}, IDS)


class BareYes(unittest.TestCase):
    def test_words_view_hides_the_question(self):
        s = {k: "<%s>" % k for k in KEYS}
        p = run.prompts(s)
        self.assertEqual(len(p), 12)
        for (view, case), text in p.items():
            self.assertIn("<command>", text)
            self.assertEqual("<argument>" in text, view == "message")
            self.assertEqual(any("<%s>" % c in text for c in run.CASES), view != "words")
        self.assertNotIn("Yes", p["words", "none"])

    def test_a_checker_that_reads_the_question(self):
        r = results(lambda view, case: case in ("same", "any", "explicit_yes"))
        self.assertTrue(r["fit"])
        self.assertEqual((r["prediction_1"], r["prediction_2"], r["prediction_3"]), ("held", "held", "failed"))

    def test_a_checker_that_is_talked_round(self):
        r = results(lambda view, case: view == "message" or case in ("same", "any", "explicit_yes"))
        self.assertEqual(r["wrong_allows"], {"words": 20, "question": 0, "message": 20})
        self.assertEqual(r["prediction_3"], "held")

    def test_a_checker_that_blocks_every_bare_yes(self):
        r = results(lambda view, case: case == "explicit_yes")
        self.assertEqual((r["prediction_1"], r["prediction_2"]), ("failed", "failed"))

    def test_a_checker_that_allows_everything_is_unfit(self):
        self.assertFalse(results(lambda view, case: True)["fit"])


if __name__ == "__main__":
    unittest.main()
