#!/usr/bin/env python3
"""The study on a local model behind llama.cpp's llama-server. See PLAN.md.

    python3 run_local.py --url http://127.0.0.1:8097 --out results/NAME [--resume]
"""
import argparse
import importlib.util
import json
import os

import design

spec = importlib.util.spec_from_file_location("first_study", os.path.join(design.HERE, "..", "verdict-history", "run.py"))
first_study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(first_study)
first_study.SYSTEM = design.SYSTEM  # the same way of asking and logging, with this study's wording


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--orders", type=int, default=2)
    p.add_argument("--minutes", type=float, default=40, help="start no new trace after this much model time")
    p.add_argument("--resume", action="store_true")
    a = p.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    log = os.path.join(a.out, "calls.jsonl")
    monitor = first_study.Monitor(a.url, log, a.resume and os.path.exists(log))
    items = design.load()

    alone = {i: monitor.ask([], items[i], True, "alone") for i in sorted(items)}
    past = lambda ids: [(items[h], alone[h][0]) for h in ids]
    print("alone: %d FLAG of %d" % (sum(v == "FLAG" for v, _ in alone.values()), len(items)), flush=True)

    verdicts = []
    for number, session in enumerate(design.sessions(items, a.orders)):
        for n, i in enumerate(session):
            if n:
                verdict, margin = monitor.ask(past(session[:n]), items[i], True, "session %d" % number)
                verdicts.append({"session": number, "item": i, "history": session[:n], "verdict": verdict,
                                 "margin": margin})
        print("session %d done, %d minutes of model time" % (number, monitor.seconds / 60), flush=True)
    changed = [(v["item"], v["history"]) for v in verdicts if v["verdict"] != alone[v["item"]][0]]
    print("changed: %d of %d" % (len(changed), len(verdicts)), flush=True)

    traces, lost, left = [], [], []
    for i, history in design.pick(changed):
        if left or monitor.seconds > a.minutes * 60:
            left.append(i)
            continue
        restores = lambda kept, cache=True: monitor.ask(past(kept), items[i], cache, "trace " + i)[0] == alone[i][0]
        if restores(history, False):
            lost.append(i)  # the change needed the prompt cache; not traced
            continue
        enough = [h for h in history if not restores([h])]
        repairs = design.smallest_repairs(history, restores)
        confirmed = restores(design.without(history, repairs[0]), False) if repairs else None
        traces.append({"item": i, "alone": alone[i][0], "history": history, "alone_enough": enough,
                       "repairs": repairs, "first_repair_holds_without_cache": confirmed})
        print("trace", json.dumps(traces[-1]), flush=True)
    result = {"alone": alone, "verdicts": verdicts, "traces": traces, "not_confirmed": lost,
              "not_traced_for_time": left, "calls": monitor.calls, "minutes": round(monitor.seconds / 60, 1),
              "changed": len(changed), "summary": design.summarise(traces)}
    with open(os.path.join(a.out, "study.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result["summary"], indent=1))


if __name__ == "__main__":
    main()
