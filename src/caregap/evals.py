"""Score the AI against simple keywords on questions with known answers.

A plan counts as right only if every field matches.
"""

import json
import sys
import time
from pathlib import Path
from statistics import median

from caregap.ask import MODEL, ask_keywords, ask_model
from caregap.plan import Plan

FILE = Path("evals/questions.jsonl")


def score(cases: list[dict], method) -> dict:
    right = {"answerable": 0, "refuse": 0}
    total, wrong, seconds = {"answerable": 0, "refuse": 0}, [], []
    for case in cases:
        want = Plan(**case["plan"])
        kind = "refuse" if want.action == "refuse" else "answerable"
        started = time.time()
        got = method(case["q"])
        seconds.append(time.time() - started)
        total[kind] += 1
        if got == want:
            right[kind] += 1
        else:
            wrong.append({"q": case["q"], "got": got.model_dump(exclude_none=True)})
    return {
        "right": sum(right.values()),
        "questions": len(cases),
        "answerable_right": f"{right['answerable']} of {total['answerable']}",
        "refused_when_it_should": f"{right['refuse']} of {total['refuse']}",
        "median_seconds": round(median(seconds), 2),
        "wrong": wrong,
    }


def main(split: str) -> None:
    cases = [json.loads(line) for line in FILE.read_text().splitlines()]
    cases = [c for c in cases if c["split"] == split]
    ask_model("warm up")
    result = {
        "split": split,
        "model": MODEL,
        "ai": score(cases, ask_model),
        "keywords": score(cases, ask_keywords),
    }
    Path(f"results/ask_{split}.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
