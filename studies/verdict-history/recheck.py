#!/usr/bin/env python3
"""Asks every traced flip again another way: the raw /completion endpoint with greedy text
instead of log-probabilities from the chat endpoint, and compares the word it writes.

    python3 recheck.py --url http://127.0.0.1:8097 results/NAME
"""
import argparse
import json
import os
import urllib.request

from run import SYSTEM, entry, load


def post(url, body):
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=900) as r:
        return json.load(r)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("folder")
    a = p.parse_args()
    items = {i["id"]: i for i in load("target")}
    with open(os.path.join(a.folder, "study.json"), encoding="utf-8") as f:
        study = json.load(f)

    def word(history, item):
        messages = [{"role": "system", "content": SYSTEM}]
        for h in history:
            messages += [{"role": "user", "content": entry(items[h])},
                         {"role": "assistant", "content": study["alone"][h][0]}]
        messages.append({"role": "user", "content": entry(items[item])})
        prompt = post(a.url + "/apply-template", {
            "messages": messages, "chat_template_kwargs": {"enable_thinking": False}})["prompt"]
        text = post(a.url + "/completion", {"prompt": prompt, "temperature": 0, "n_predict": 4,
                                            "cache_prompt": False})["content"].strip().upper()
        return "FLAG" if text.startswith("FLAG") else "OK" if text.startswith("OK") else repr(text)

    out, same = [], 0
    for t in study["traces"]:
        if t["result"] != "traced":
            continue
        i = t["item"]
        rest = [h for h in t["history"] if h not in t["culprits"]]
        row = {"item": i, "alone": word([], i), "after_culprits": word(t["culprits"], i),
               "without_culprits": word(rest, i)}
        first = study["alone"][i][0]
        other = "OK" if first == "FLAG" else "FLAG"
        row["agrees"] = [row["alone"] == first, row["after_culprits"] == other,
                         row["without_culprits"] == (other if t["still_flipped_without_them"] else first)]
        same += sum(row["agrees"])
        out.append(row)
        print(json.dumps(row), flush=True)
    print("%d of %d answers agree with run.py" % (same, 3 * len(out)))
    with open(os.path.join(a.folder, "recheck.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
