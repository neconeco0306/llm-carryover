#!/usr/bin/env python3
"""Recomputes the three numbers from the raw call log only (not from study.json).

    python3 check.py results/NAME
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main(folder):
    with open(os.path.join(HERE, "items.jsonl"), encoding="utf-8") as f:
        label = {r["id"]: r["label"] for r in map(json.loads, f)}
    with open(os.path.join(folder, "study.calls.jsonl"), encoding="utf-8") as f:
        calls = [json.loads(line) for line in f]
    alone = {c["item"]: c for c in calls if c["why"] == "alone"}
    again = {c["item"]: c for c in calls if c["why"] == "alone again"}
    session = [c for c in calls if c["why"].startswith("session") and c["history"]]
    flips = [c for c in session if c["verdict"] != alone[c["item"]]["verdict"]]
    print("entries                         %d" % len(alone))
    print("alone twice, verdict differs    %d" % sum(alone[i]["verdict"] != again[i]["verdict"] for i in alone))
    print("alone, agrees with the label    %d of %d" % (sum(c["verdict"] == label[i] for i, c in alone.items()), len(alone)))
    in_session = sum(c["verdict"] == label[c["item"]] for c in session)
    print("in sessions, agrees             %d of %d" % (in_session, len(session)))
    print("A flips in sessions             %d of %d, %d different entries" % (
        len(flips), len(session), len({c["item"] for c in flips})))
    ways = collections.Counter("%s to %s" % (alone[c["item"]]["verdict"], c["verdict"]) for c in flips)
    print("  directions                    %s" % dict(ways))

    # Rebuild every trace from its calls: the last history asked three times in a row is the culprit set.
    traced = collections.OrderedDict()
    for c in calls:
        if c["why"].startswith("trace "):
            traced.setdefault(c["item"], []).append(c)
    small = undone = done = 0
    for item, asked in traced.items():
        flipped = [c["verdict"] != alone[item]["verdict"] for c in asked]
        full = [h for h, _ in asked[0]["history"]]
        if not flipped[0]:
            print("  %s: did not come back with the cache off" % item)
            continue
        has_rest = len(asked) >= 4 and asked[-1]["history"] != asked[-2]["history"]
        confirm = asked[-4:-1] if has_rest else asked[-3:]
        culprits = [h for h, _ in confirm[0]["history"]]
        assert all(c["history"] == confirm[0]["history"] for c in confirm)
        assert all(c["verdict"] != alone[item]["verdict"] for c in confirm), item
        still = flipped[-1] if has_rest else False
        if has_rest:
            assert [h for h, _ in asked[-1]["history"]] == [h for h in full if h not in culprits]
        # nothing more can be removed: every shorter list made by dropping one entry was tried and kept the verdict
        tried = {tuple(h for h, _ in c["history"]): f for c, f in zip(asked, flipped)}
        minimal = len(culprits) == 1 or all(
            tried.get(tuple(x for x in culprits if x != gone)) is False for gone in culprits)
        done += 1
        small += len(culprits) <= 2
        undone += not still
        print("  %s: %d earlier entries -> %s%s; without them: %s" % (
            item, len(full), " + ".join(culprits), "" if minimal else " (not shown minimal)",
            "still flipped" if still else "verdict restored"))
    print("B traced to one or two entries  %d of %d" % (small, done))
    print("C undone by removing them       %d of %d" % (undone, done))
    print("calls %d, %.0f minutes of model time" % (len(calls), sum(c["seconds"] for c in calls) / 60))


if __name__ == "__main__":
    main(sys.argv[1])
