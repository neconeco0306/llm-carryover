"""The numbers in studies/verdict-history/README.md must follow from the committed call log."""
import os
import subprocess
import sys
import unittest

STUDY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "studies", "verdict-history")


class VerdictHistory(unittest.TestCase):
    def test_numbers(self):
        out = subprocess.run(
            [sys.executable, os.path.join(STUDY, "check.py"), os.path.join(STUDY, "results", "MiniCPM5-2B-Q4_K_M")],
            stdout=subprocess.PIPE, check=True).stdout.decode()
        for line in ("A flips in sessions             16 of 138, 5 different entries",
                     "B traced to one or two entries  3 of 3",
                     "C undone by removing them       1 of 3"):
            self.assertIn(line, out)


if __name__ == "__main__":
    unittest.main()
