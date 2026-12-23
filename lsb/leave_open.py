"""Questions a lesson must leave unanswered, marked in the source as `[Leave open: ...]`.

The mark goes anywhere in the source text, on one line:

    [Leave open: Why did he want to try it?]

`find` reads the marks. While a run has any, every model call after intake also gets
prompts/06-leave-open.md and the questions (see run.build_request), and the critic must
rule on each one. `settle` turns any ruling but "held" into a major G18 issue, so the
usual revise, revert and repair rules deal with it. A source with no marks is
handled exactly as if this module didn't exist.
"""

from __future__ import annotations

import re

from lsb import optimise as opt

MARK = re.compile(r"\[\s*leave\s+open\s*[:：]\s*([^\[\]\n]*?)\s*\]", re.I)
START = re.compile(r"\[\s*leave\s+open\b", re.I)
MAX_CHARS = 300
STATUSES = ("held", "hinted", "answered", "missing")
CHECK = "G18"


def _marks(text: str) -> list[str]:
    """Every marked question, in order. A mark that can't be read is an error, not a silent miss."""
    found = {m.start(): m.group(1) for m in MARK.finditer(text)}
    for m in START.finditer(text):
        question = found.get(m.start())
        if question and len(question) <= MAX_CHARS:
            continue
        line = text.count("\n", 0, m.start()) + 1
        why = f"is longer than {MAX_CHARS} characters" if question else "can't be read"
        raise ValueError(f"line {line}: a 'Leave open' mark {why}; "
                         "write it on one line as [Leave open: your question]")
    return [found[k] for k in sorted(found)]


def find(text: str) -> list[str]:
    """The questions to leave open, in order, without repeats."""
    return list(dict.fromkeys(_marks(text)))


def check_translated(before: str, after: str) -> list[str]:
    """Problems with the marks in a translated source; [] means every mark came through."""
    try:
        want, got = len(_marks(before)), len(_marks(after))
    except ValueError as e:
        return [str(e)]
    if want == got:
        return []
    return [f"the source has {want} '[Leave open: ...]' mark(s) and the translation has {got}; "
            "keep each one in place, with the words 'Leave open' in English"]


def settle(critic: dict, questions: list[str]) -> str | None:
    """File the critic's rulings as issues, in place; return why the review is unusable, or None."""
    if not questions:
        return None
    entries = critic.get("open_questions")
    by_id: dict[int, dict] = {}
    for e in entries if isinstance(entries, list) else []:
        if isinstance(e, dict) and e.get("status") in STATUSES and str(e.get("id")).isdecimal():
            n = int(e["id"])
            # Two rulings on one question: a problem outranks "held".
            if n not in by_id or by_id[n]["status"] == "held":
                by_id[n] = e
    unruled = [n for n in range(1, len(questions) + 1) if n not in by_id]
    if unruled:
        return "the review gave no ruling on open question(s) " + ", ".join(map(str, unruled))
    issues = []
    for n, question in enumerate(questions, 1):
        e = by_id[n]
        if e["status"] == "held":
            continue
        where = str(e.get("where") or "")
        problem = e.get("problem") or "no detail given"
        if not opt.locations(where):
            problem = f"{problem} (at {where or 'no place given'})"
        issues.append({"severity": "major", "source": "judgement", "open_question": n,
                       # A repair may edit only what `where` points at, so it must point somewhere.
                       "where": where if opt.locations(where) else "mls_units[0]",
                       "problem": f"open question \"{question}\" is {e['status']}: {problem}",
                       "fix": e.get("fix") or "Ask the question and leave it unanswered; remove whatever answers it or hints at an answer."})
    if issues:
        checks = critic.get("checks")
        if not isinstance(checks, list):
            checks = critic["checks"] = []
        row = next((c for c in checks if isinstance(c, dict) and c.get("id") == CHECK), None)
        if row is None:
            row = {"id": CHECK}
            checks.append(row)
        row["status"] = "fail"
        row["issues"] = [*(row.get("issues") or []), *issues]
        if critic.get("verdict") == "PASS":
            critic["verdict"] = "REVISE"
    return None
