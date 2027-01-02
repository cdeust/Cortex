"""Draw the questions of an exam from a reader's key, and grade the answers.

    python -m benchmarks.history.year.paper review KEY REVIEW
    python -m benchmarks.history.year.paper ask KEY VERDICTS NAME COUNT QUESTIONS DRAWN
    python -m benchmarks.history.year.paper grade DRAWN ANSWERS
    python -m benchmarks.history.year.paper cases SOCKET DRAWN ANSWERS CASES

``review`` writes what the reviewer reads, and ``ask`` draws among the decisions whose
two forms the reviewer found fair: half are asked as a developer would, half without the
author's words.
``grade`` counts an answer that names the very event; the others go to a judge, who
reads what the answer names and says whether it states the same decision. ``cases``
writes what the judge reads: the question, the decision, and each event the answer
names, whole, as the installed plugin opens it. The agent's own words are not shown.

source: ADR-1160"""

from __future__ import annotations

import json
import random
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from benchmarks.history.year.bridge import said

Record = dict[str, Any]
# source: ADR-1160 -- a choice: an answer names at most six events (CANDIDATE.md)
_SOURCES = 6
# source: ADR-1160 -- a choice: seven characters of a hash, or more, name a commit
_SHORT_COMMIT = re.compile(r"commit:[0-9a-f]{7,40}$")


def read(path: str) -> list[Record]:
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    return [json.loads(line) for line in lines if line.strip()]


def write(path: str, records: Iterable[Record]) -> None:
    lines = (json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    Path(path).write_text("".join(lines), encoding="utf-8")


def to_review(key: list[Record]) -> list[Record]:
    """Each decision of the key under a number, without its source."""
    shown = ("decision", "quote", "question", "hard")
    return [{"id": n, **{f: r[f] for f in shown}} for n, r in enumerate(key, 1)]


def fair(key: list[Record], verdicts: list[Record]) -> list[Record]:
    """The decisions both forms of which are fair; one without a verdict is refused."""
    kept = {v["id"] for v in verdicts if v["question"] is True and v["hard"] is True}
    return [record for n, record in enumerate(key, 1) if n in kept]


def drawn(key: list[Record], name: str, count: int) -> list[Record]:
    """``count`` decisions of the key, no question twice, each with its form."""
    key = list(key)
    random.Random(f"paper {name}").shuffle(key)  # noqa: S311 -- a draw, not a secret
    once = {record["question"]: record for record in reversed(key)}
    kept = [record for record in key if once[record["question"]] is record][:count]
    return [
        {"q": q, "form": "question" if q % 2 else "hard", **record}
        for q, record in enumerate(kept, 1)
    ]


def names_it(sources: Iterable[str], event: str) -> bool:
    """True when one of ``sources`` is ``event``; only a commit may be shortened."""
    return any(_same(source, event) for source in sources)


def _same(source: str, event: str) -> bool:
    shortened = _SHORT_COMMIT.match(source) is not None
    return source == event or (shortened and event.startswith(source))


def grade(asked: list[Record], answers: list[Record]) -> tuple[int, list[Record]]:
    """How many answers name the event, and the cases left to the judge."""
    given = {answer["q"]: answer for answer in answers}
    left = []
    for record in asked:
        answer = given.get(record["q"], {"sources": [], "answer": ""})
        if not names_it(answer["sources"][:_SOURCES], record["source"]):
            left.append({**record, "returned": answer["sources"], **_said(answer)})
    return len(asked) - len(left), left


def _said(answer: Record) -> Record:
    return {"answer": answer["answer"], "sure": answer.get("sure")}


def opened(socket: str, source: str) -> Record:
    """The event the plugin opens under this name; no text when it opens none."""
    answer = json.loads(said(socket, "search_history", json.dumps({"source": source})))
    events = answer.get("events") or [{"text": ""}]
    return {"source": source, "text": events[0]["text"]}


def cases(socket: str, left: list[Record]) -> list[Record]:
    """What the judge is given for each answer that does not name the event."""
    return [
        {
            "case": record["q"],
            "question": record[record["form"]],
            "decision": record["decision"],
            "texts": [opened(socket, s) for s in record["returned"][:_SOURCES]],
        }
        for record in left
    ]


if __name__ == "__main__":
    if sys.argv[1] == "review":
        write(sys.argv[3], to_review(read(sys.argv[2])))
    elif sys.argv[1] == "ask":
        key, verdicts, name, count, questions, out = sys.argv[2:]
        paper = drawn(fair(read(key), read(verdicts)), name, int(count))
        write(out, paper)
        write(questions, ({"q": r["q"], "question": r[r["form"]]} for r in paper))
    elif sys.argv[1] == "cases":
        socket, asked, answers, out = sys.argv[2:]
        write(out, cases(socket, grade(read(asked), read(answers))[1]))
    else:
        found, left = grade(read(sys.argv[2]), read(sys.argv[3]))
        print(f"{found} of {found + len(left)} name the event")
        for case in left:
            print(json.dumps(case, ensure_ascii=False))
