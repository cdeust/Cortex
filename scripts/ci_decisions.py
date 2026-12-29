"""Read a decision of the CI from the table that its proved program printed.

`decisions/NAME.tsv` beside this file is the output of rattle/NAME of ai-architect-mcp-codebase, byte for byte: its
ADR-0064 says why, and its scripts/ci_rattle.sh proves it. A section of the table begins with its header,
`section<TAB>fact...<TAB>answer`, and has one line for each combination of its yes/no facts. What a caller does with an
answer is the caller's; which answer it gets is said nowhere else. Cortex has a copy of this file and of the tables that
it reads.

A fact is True, False, or a function that says so when it is asked: one that costs a request to GitHub. The facts are
asked in the order of the header, and only until every line that agrees with them has one answer.

Standard library only: the jobs that read a decision install nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

TABLES = Path(__file__).resolve().parent / "decisions"
CELLS = {"0": False, "1": True}

Fact = bool | Callable[[], bool]


class Undecided(LookupError):
    """The table has no answer to the question: it and its caller are not of the same version."""


class Section(NamedTuple):
    facts: tuple[str, ...]
    lines: list[tuple[tuple[bool, ...], str]]


@lru_cache(maxsize=None)
def section_of(program: str, name: str) -> Section:
    text = (TABLES / f"{program}.tsv").read_text(encoding="utf-8")
    found = [line.split("\t")[1:] for line in text.splitlines() if line.startswith(f"{name}\t")]
    if not found:
        raise Undecided(f"{program}: no section {name}")
    header, *rows = found
    return Section(tuple(header[:-1]), [(tuple(CELLS[cell] for cell in row[:-1]), row[-1]) for row in rows])


def decide(program: str, name: str, **facts: Fact) -> str:
    """The answer of the table for these facts, or an error: never a default."""
    section = section_of(program, name)
    if set(facts) != set(section.facts):
        raise Undecided(f"{program} {name} asks for {', '.join(section.facts)}, not for {', '.join(facts)}")
    lines = section.lines
    for place, fact in enumerate(section.facts):
        if len({answer for _, answer in lines}) == 1:
            break
        said = facts[fact]
        said = said() if callable(said) else said
        if type(said) is not bool:
            raise Undecided(f"{program} {name}: {fact} is {type(said).__name__}, not yes or no")
        lines = [line for line in lines if line[0][place] is said]
    if not lines:
        raise Undecided(f"{program} {name}: no line for these facts")
    return lines[0][1]
