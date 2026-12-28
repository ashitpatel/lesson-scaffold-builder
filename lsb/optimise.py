"""Deterministic half of the optimisation stages: check a per-unit edit, merge it back.

An optimisation stage (prompts/25-evidence-based.md, 30-connected-learning.md, 31-participatory-budgeting.md) returns one edited unit
plus a change log. Code, not the model, decides whether the edit kept within its
limits: the unit's identity and placement in the DAG are unchanged, no step was
removed or reordered, at most one step was added, and every step that differs
from the original is logged against a card. `merge` puts accepted units back into
the sequence, and `unit_trace` rebuilds the source trace so every step still
points at the source section or card it comes from.
"""

from __future__ import annotations

import copy
import itertools
import re
from typing import Any

CL_CARDS = ("CL-01", "CL-02", "CL-03", "CL-04", "CL-05")
PB_CARDS = ("PB-01", "PB-02", "PB-03", "PB-04", "PB-05")
EB_CARDS = ("EB-01", "EB-02", "EB-03", "EB-04", "EB-05", "EB-06", "EB-07", "EB-08", "EB-09")
# Method routines a change entry may name (docs/methodologies.md): token -> family and host card.
ROUTINE_FAMILIES = {"nssa-tutoring": "tutoring", "uptake-moves": "uptake",
                    "civic-mapping": "mapping", "udl-choice": "udl"}
ROUTINE_HOSTS = {"nssa-tutoring": "CL-02", "uptake-moves": "EB-04",
                 "civic-mapping": "CL-03", "udl-choice": "EB-05"}
# Routines needing explicit opt-in; the rest apply by content fit alone.
ROUTINE_OPT_IN = frozenset({"nssa-tutoring"})
ST_CARDS = ("ST-01", "ST-02")
# Tech-conditional cards and the method family each needs.
ST_FAMILIES = {"ST-01": "roar", "ST-02": "ai"}
ST_GRADES = {"roar": "Primary", "ai": "High"}
NEEDS_MARKER = "(needs:"


def stanford_blockers(family: str, methods: dict | None) -> list[str]:
    """Inventory factors blocking this tech-conditional family; [] means it passes.

    Grade band comes from the run's declared band (None when the flag was not
    passed); an unverifiable factor blocks, it never passes silently.
    """
    if not isinstance(methods, dict):
        return ["methodology answers unavailable"]
    opt_in = methods.get("method_opt_in") or []
    devices = methods.get("classroom_devices", "none")
    internet = methods.get("classroom_internet", False) is True
    grade = methods.get("grade_band")
    blockers = []
    if family not in opt_in:
        blockers.append("method_opt_in does not include %r" % family)
    if family == "roar":
        if devices != "one-per-student":
            blockers.append("needs one browser device per student")
        if not internet:
            blockers.append("needs classroom internet")
    elif family == "ai":
        if devices not in ("shared", "one-per-student"):
            blockers.append("needs shared or 1:1 student devices")
        if not internet:
            blockers.append("needs classroom internet")
    else:
        blockers.append("unknown family %r" % family)
        return blockers
    if grade != ST_GRADES[family]:
        blockers.append(f"needs {ST_GRADES[family]} grade band")
    return blockers


def routine_blockers(routine: str, methods: dict | None) -> list[str]:
    """Inventory factors blocking this routine; [] means the code gates pass.

    Only opt-in routines have countable gates; the rest apply by content
    fit, which stays model-judged (the card states it). Without methodology
    answers a gated routine is unverifiable, so it is blocked.
    """
    if routine not in ROUTINE_OPT_IN:
        return []
    if not isinstance(methods, dict):
        return ["methodology answers unavailable"]
    opt_in = methods.get("method_opt_in") or []
    blockers = []
    if ROUTINE_FAMILIES.get(routine) not in opt_in:
        blockers.append("method_opt_in does not include %r" % ROUTINE_FAMILIES.get(routine))
    if routine == "nssa-tutoring":
        sessions = methods.get("sessions_per_week", 1)
        sessions = sessions if isinstance(sessions, int) and sessions >= 1 else 1
        if sessions < 3:
            blockers.append("sessions_per_week is %d, needs 3+" % sessions)
        if methods.get("tutor_staff") is not True:
            blockers.append("no consistent tutor available")
    return blockers
FIXED_FIELDS = ("mls_id", "title", "dependencies", "macro_alignment", "duration_weeks")
DECISIONS = ("APPLY", "ABSTAIN")
MAX_ADDED_STEPS = 1
MAX_CARDS = 2


def _key(task: Any) -> tuple | None:
    if isinstance(task, dict) and isinstance(task.get("action"), str):
        return task.get("role"), task["action"]
    return None


def match_steps(before: dict, after: dict) -> list[int | None]:
    """For each step of `after`, the 0-based index of the identical original step, or None.

    Originals are matched in order, each at most once.
    """
    originals = [_key(t) for t in before.get("tasks", [])]
    used: set[int] = set()
    out: list[int | None] = []
    for task in after.get("tasks", []):
        k = _key(task)
        hit = next((i for i, o in enumerate(originals) if i not in used and k is not None and o == k), None)
        if hit is not None:
            used.add(hit)
        out.append(hit)
    return out


def check_unit_edit(before: dict, result: Any, cards: tuple[str, ...] = CL_CARDS,
                    max_cards: int = MAX_CARDS, max_added: int = MAX_ADDED_STEPS,
                    methods: dict | None = None) -> list[str]:
    """Problems with an optimisation stage's output for one unit; [] means accepted.

    `cards` is the allowlist (a user's subset of the stage's cards); `max_cards`
    and `max_added` tighten the per-unit limits below the code defaults.
    `methods` carries the methodology answers so named routines can be
    threshold-gated; without it every routine is blocked.
    """
    if not isinstance(result, dict):
        return ["output is not a JSON object"]
    problems: list[str] = []
    uid = before.get("mls_id")
    if result.get("mls_id") != uid:
        problems.append(f"mls_id is {result.get('mls_id')!r}; expected {uid!r}")
    decision = result.get("decision")
    if decision not in DECISIONS:
        problems.append(f"decision {decision!r} is not one of {', '.join(DECISIONS)}")
    after = result.get("unit")
    changes = result.get("changes")
    if not isinstance(after, dict):
        return problems + ["'unit' is not an object"]
    if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
        return problems + ["'changes' is not a list of objects"]

    for f in FIXED_FIELDS:
        if after.get(f) != before.get(f):
            problems.append(f"unit.{f} changed; it must stay {before.get(f)!r}")

    tasks = after.get("tasks")
    if not isinstance(tasks, list) or not all(_key(t) for t in tasks):
        return problems + ["unit.tasks is not a list of steps with a role and an action"]

    if decision == "ABSTAIN":
        if after.get("tasks") != before.get("tasks"):
            problems.append("decision is ABSTAIN but the steps changed")
        if changes:
            problems.append("decision is ABSTAIN but 'changes' is not empty")
        return problems

    n_before = len(before.get("tasks", []))
    added = len(tasks) - n_before
    if added < 0:
        problems.append(f"{-added} step(s) removed; optimisation never removes a step")
    elif added > max_added:
        problems.append(f"{added} steps added; at most {max_added} may be added")

    used_cards = {c.get("card") for c in changes}
    unknown = sorted(str(c) for c in used_cards if c not in cards)
    if unknown:
        problems.append(f"unknown card(s) {', '.join(unknown)}; use one of {', '.join(cards)}")
    if len(used_cards) > max_cards:
        problems.append(f"{len(used_cards)} cards applied; at most {max_cards}")
    if decision == "APPLY" and not changes:
        problems.append("decision is APPLY but 'changes' is empty")

    for c in changes:
        routine = c.get("routine")
        if routine is None:
            continue
        if routine not in ROUTINE_FAMILIES:
            problems.append(f"unknown routine {routine!r}; use one of "
                            f"{', '.join(sorted(ROUTINE_FAMILIES))} or omit it")
        elif c.get("card") != ROUTINE_HOSTS[routine]:
            problems.append(f"routine {routine!r} belongs on {ROUTINE_HOSTS[routine]}, "
                            f"not {c.get('card')!r}")
        else:
            for blocker in routine_blockers(routine, methods):
                problems.append(f"routine {routine!r} below threshold: {blocker}")

    for c in changes:
        family = ST_FAMILIES.get(c.get("card") or "")
        if family is None:
            continue
        step = c.get("step")
        action = tasks[step - 1].get("action", "") if isinstance(step, int) and 1 <= step <= len(tasks) else ""
        if NEEDS_MARKER not in action:
            problems.append(f"{c.get('card')} step {step} needs a '{NEEDS_MARKER} ...)' tech marker")
        for blocker in stanford_blockers(family, methods):
            problems.append(f"{family} below threshold: {blocker}")

    matched = match_steps(before, after)
    logged: dict[int, dict] = {}
    for c in changes:
        step = c.get("step")
        if not isinstance(step, int) or not 1 <= step <= len(tasks):
            problems.append(f"change entry for step {step!r}, which is not a step of the unit")
        elif step in logged:
            problems.append(f"step {step} has more than one change entry")
        else:
            logged[step] = c

    origin: list[int] = []  # original index each step stands for, to check order
    replaced: set[int] = set()
    n_added = 0
    for pos, hit in enumerate(matched, start=1):
        entry = logged.get(pos)
        if hit is not None:
            if entry is not None:
                problems.append(f"step {pos} is an exact copy of original step {hit + 1} but has a change entry")
            origin.append(hit)
            continue
        if entry is None:
            problems.append(f"step {pos} differs from every original step but has no change entry")
            continue
        kind = entry.get("change")
        if kind == "added":
            n_added += 1
        elif kind == "modified":
            r = entry.get("replaces_step")
            if not isinstance(r, int) or not 1 <= r <= n_before:
                problems.append(f"step {pos} is modified but replaces_step {r!r} is not an original step")
            elif r - 1 in matched or r - 1 in replaced:
                problems.append(f"step {pos} says it replaces original step {r}, which is kept or already replaced")
            else:
                replaced.add(r - 1)
                origin.append(r - 1)
        else:
            problems.append(f"step {pos}: change {kind!r} is not 'added' or 'modified'")

    if n_added > max_added:
        problems.append(f"{n_added} steps logged as added; at most {max_added}")
    kept = {i for i in matched if i is not None} | replaced
    for i in range(n_before):
        if i not in kept and added >= 0:
            problems.append(f"original step {i + 1} is neither kept nor replaced")
    if origin != sorted(origin):
        problems.append("original steps were reordered; keep their order and insert any new step between them")
    for pos, task in enumerate(tasks, start=1):
        if task.get("step") != pos:
            problems.append(f"steps must be numbered 1..{len(tasks)} in order; position {pos} is {task.get('step')!r}")
            break
    return problems


# An added step sharing at least this much wording with a step the stage rewrote was
# split off it. In 168 added steps from saved runs, splits shared 0.41 or more and
# steps that were really new 0.12 or less.
SPLIT_SHARE = 0.25


def _phrases(text: str) -> set[tuple[str, ...]]:
    """The three-word phrases of a text."""
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}


def split_from(before: dict, result: dict, pos: int) -> int | None:
    """The original step (1-based) that added step `pos` was split off, or None.

    Only a step the stage rewrote can have been split: one kept as it was still has
    all its content.
    """
    phrases = _phrases(result["unit"]["tasks"][pos - 1]["action"])
    rewritten = [c.get("replaces_step") for c in result.get("changes", [])
                 if isinstance(c, dict) and c.get("change") == "modified"]
    shares = [(len(phrases & _phrases(before["tasks"][r - 1]["action"])) / len(phrases), r)
              for r in rewritten if isinstance(r, int) and 1 <= r <= len(before.get("tasks", []))] if phrases else []
    share, step = max(shares, default=(0, None))
    return step if share >= SPLIT_SHARE else None


def unit_trace(before: dict, result: dict, trace: list[dict]) -> list[dict]:
    """The source trace for an accepted unit, renumbered, with card ids on changed steps.

    A step split off a rewritten one keeps that step's source, and its change is "split".
    """
    uid = before.get("mls_id")
    by_step: dict[Any, list[dict]] = {}
    for e in trace:
        if isinstance(e, dict) and e.get("mls_id") == uid:
            by_step.setdefault(e.get("step"), []).append(e)
    after = result["unit"]
    logged = {c.get("step"): c for c in result.get("changes", []) if isinstance(c, dict)}
    out: list[dict] = []
    for pos, hit in enumerate(match_steps(before, after), start=1):
        entry = logged.get(pos, {})
        change = entry.get("change")
        orig = hit + 1 if hit is not None else entry.get("replaces_step")
        if hit is None and change == "added":
            orig = split_from(before, result, pos)
            change = "added" if orig is None else "split"
        for e in by_step.get(orig, []) if orig is not None else []:
            out.append({**e, "step": pos})
        if hit is None:
            made = {"mls_id": uid, "step": pos, "card": entry.get("card"), "change": change}
            if entry.get("routine"):
                made["routine"] = entry["routine"]
            out.append(made)
    return out


def merge(sequence: dict, units: dict[str, dict]) -> dict:
    """A copy of `sequence` with each unit whose mls_id is in `units` replaced."""
    out = copy.deepcopy(sequence)
    out["mls_units"] = [copy.deepcopy(units.get(u.get("mls_id"), u)) for u in out.get("mls_units", [])]
    return out


def merge_trace(trace: list[dict], unit_traces: dict[str, list[dict]]) -> list[dict]:
    """`trace` with the entries of each re-traced unit replaced."""
    kept = [e for e in trace if not (isinstance(e, dict) and e.get("mls_id") in unit_traces)]
    return kept + [e for entries in unit_traces.values() for e in entries]


# ---------------------------------------------------------------- issue locations and repairs

LOCATION = re.compile(r"mls_units\[(\d+)\](?:\s*\([^)]*\))?(?:\.tasks\[(\d+)\]|\.([a-z_]+))?|environment_assumptions\[(\d+)\]")


def locations(where: Any) -> list[tuple]:
    """Places an issue's `where` points at: ("task", u, t), ("field", u, name), ("unit", u) or ("assumption", i)."""
    out: list[tuple] = []
    for m in LOCATION.finditer(str(where or "")):
        if m.group(4) is not None:
            out.append(("assumption", int(m.group(4))))
        elif m.group(2) is not None:
            out.append(("task", int(m.group(1)), int(m.group(2))))
        elif m.group(3) is not None and m.group(3) != "tasks":
            out.append(("field", int(m.group(1)), m.group(3)))
        else:
            out.append(("unit", int(m.group(1))))
    return out


# Checks whose issue on a step can mean it holds too much for one step.
SPLIT_CHECKS = ("G02", "D11")
STEP_REF = re.compile(r"(?i)\bsteps?\s+\d+(?:\s*(?:,\s*and|,|and|or|to|[-\u2013])\s*\d+)*")


def splittable(sequence: dict, issues: list[dict], max_steps: int) -> dict[int, set[int]]:
    """{unit index: step indexes} a repair may split in two: steps flagged as overloaded, in a unit with room."""
    units = sequence.get("mls_units", [])
    out: dict[int, set[int]] = {}
    for issue in issues:
        if issue.get("check") not in SPLIT_CHECKS:
            continue
        for loc in locations(issue.get("where")):
            if loc[0] == "task" and loc[1] < len(units) and loc[2] < len(units[loc[1]].get("tasks") or []) < max_steps:
                out.setdefault(loc[1], set()).add(loc[2])
    return out


# What follows a step reference when the fix says to leave that step alone.
KEPT = re.compile(r"(?i)^(?:(?!\bsteps?\b|mls_units)[^.;:]){0,40}\b(?:unchanged|as (?:it is|they are)|can stay|stays?|already)\b")
FIX_STEPS = re.compile(rf"(?:(MLS-[A-Z0-9-]+)(?:'s)?\s+)?({STEP_REF.pattern[4:]})", re.I)


def fix_locations(issue: dict, sequence: dict) -> set[tuple]:
    """Steps and unit fields an issue's `fix` names, besides those in its `where`.

    A reviewer often points at one step and asks for a matching change in another
    ("replace it in step 6 too"). "Step N" means the unit named just before it, or
    the unit the issue is in. A step the fix says to keep isn't included, nor is a
    unit named as a whole.
    """
    fix = str(issue.get("fix") or "")
    units = sequence.get("mls_units", [])
    ids = {u.get("mls_id"): i for i, u in enumerate(units) if isinstance(u, dict)}
    here = {loc[1] for loc in locations(issue.get("where")) if loc[0] in ("task", "field", "unit")}
    out: set[tuple] = set()
    for m in LOCATION.finditer(fix):
        if not KEPT.match(fix[m.end():]):
            out |= {loc for loc in locations(m[0]) if loc[0] in ("task", "field")}
    for m in FIX_STEPS.finditer(fix):
        if KEPT.match(fix[m.end():]):
            continue
        steps = {int(n) for n in re.findall(r"\d+", m[2])}
        for a, b in re.findall(r"(\d+)\s*(?:to|[-\u2013])\s*(\d+)", m[2]):
            steps |= set(range(int(a), min(int(b), 20) + 1))
        in_units = here if m[1] is None else {ids[m[1]]} if m[1] in ids else set()
        out |= {("task", i, n - 1) for i in in_units for n in steps if n > 0}
    return out


def _action(task: Any) -> str:
    return str(task.get("action") or "") if isinstance(task, dict) else ""


def renumber(text: str, origins: list[int]) -> str:
    """`text` with its "step N" references moved to where those steps are after a split.

    A reference to the split step itself keeps its number, which is now the first half.
    """
    def moved(m: re.Match) -> str:
        return re.sub(r"\d+", lambda d: str(origins.index(int(d[0]) - 1) + 1)
                      if int(d[0]) - 1 in origins else d[0], m[0])
    return STEP_REF.sub(moved, text)


def _same_step(x: Any, y: Any, origins: list[int]) -> bool:
    """Whether step `y` is step `x` moved by a split, with or without its references renumbered."""
    if not isinstance(x, dict) or not isinstance(y, dict):
        return False
    rest = [{k: val for k, val in t.items() if k not in ("step", "action")} for t in (x, y)]
    return rest[0] == rest[1] and _action(y) in (_action(x), renumber(_action(x), origins))


def split_origins(before: dict, after: dict, issues: list[dict], max_steps: int) -> dict[int, list[int]]:
    """{unit index: [original step index of each new step]} for each unit where a repair split steps it may split.

    When several steps could have been split, the reading that leaves the other steps
    unchanged wins, then the one whose halves share most wording with their original.
    """
    out: dict[int, list[int]] = {}
    for i, can in splittable(before, issues, max_steps).items():
        units = after.get("mls_units", [])
        bt = before["mls_units"][i]["tasks"]
        at = units[i].get("tasks") or [] if i < len(units) and isinstance(units[i], dict) else []
        extra = len(at) - len(bt)
        if not 0 < extra <= len(can) or len(at) > max_steps:
            continue

        def fit(origins: list[int]) -> tuple:
            same = sum(_same_step(bt[o], y, origins) for o, y in zip(origins, at))
            shared = sum(len(_phrases(_action(bt[o])) & _phrases(_action(y))) for o, y in zip(origins, at))
            return same, shared
        out[i] = max(([j for j in range(len(bt)) for _ in range(2 if j in chosen else 1)]
                      for chosen in itertools.combinations(sorted(can), extra)), key=fit)
    return out


def apply_splits(before: dict, after: dict, issues: list[dict],
                 splits: dict[int, list[int]]) -> tuple[dict, list[dict]]:
    """An accepted repair with the rest of each split unit moved to match, and `issues` pointing at the moved steps.

    Code renumbers the steps, the references to them and the source trace. Both halves
    of a split step keep all its trace entries.
    """
    out = copy.deepcopy(after)
    trace = before.get("source_trace") or []
    for i, origins in splits.items():
        unit = out["sequence"]["mls_units"][i]
        uid, old = unit.get("mls_id"), before["sequence"]["mls_units"][i]["tasks"]
        for pos, (o, task) in enumerate(zip(origins, unit["tasks"]), start=1):
            task["step"] = pos
            if _action(task) == _action(old[o]):
                task["action"] = renumber(_action(task), origins)
        for x, y in zip(before.get("environment_assumptions") or [], out.get("environment_assumptions") or []):
            if x == y and y.get("mls_id") == uid:
                y.update({k: renumber(y[k], origins) for k in ("assumes", "if_not") if isinstance(y.get(k), str)})
        trace = [moved for e in trace for moved in (
            [{**e, "step": pos} for pos, o in enumerate(origins, start=1) if o + 1 == e.get("step")]
            if isinstance(e, dict) and e.get("mls_id") == uid and isinstance(e.get("step"), int) else [e])]
    out["source_trace"] = trace

    def moved_where(m: re.Match) -> str:
        if m[2] is None or int(m[2]) not in splits.get(int(m[1]), []):
            return m[0]
        return m[0].replace(f".tasks[{m[2]}]", f".tasks[{splits[int(m[1])].index(int(m[2]))}]")
    return out, [{**i, "where": LOCATION.sub(moved_where, str(i.get("where") or ""))} for i in issues]


def check_repair(before: dict, after: Any, issues: list[dict], max_steps: int = 0) -> list[str]:
    """Problems with a repair of `before` (a full decompose output) aimed at `issues`; [] means accepted.

    A repair may change only what an issue points at: a flagged step, a flagged
    unit field, a flagged fallback, or anything in a unit flagged as a whole. The
    steps and fields an issue's `fix` names count too (`fix_locations`). A
    repaired unit's fallbacks may also be updated to match the fix. Adding a
    dependency obliges the G15 "Recall from" opener on that unit's first step,
    so a flagged dependencies field also allows editing tasks[0]. A flagged
    macro_alignment (G13: the steps don't deliver what the unit claims) can be
    fixed from either side, so it also allows editing that unit's steps. It
    never adds, removes or reorders units, steps or fallbacks, so the source trace
    and every optimisation edit elsewhere stay valid. The one exception: with
    `max_steps` set, a step flagged as holding too much may become two consecutive
    steps if its unit has room (`splittable`); `apply_splits` then moves the rest.
    """
    if not isinstance(after, dict) or not isinstance(after.get("sequence"), dict):
        return ["output has no 'sequence' object"]
    flagged = [loc for i in issues for loc in locations(i.get("where"))]
    flagged += [loc for i in issues for loc in fix_locations(i, before["sequence"])]
    tasks_ok = {(loc[1], loc[2]) for loc in flagged if loc[0] == "task"}
    fields_ok = {(loc[1], loc[2]) for loc in flagged if loc[0] == "field"}
    for i, key in fields_ok:
        if key == "dependencies":
            tasks_ok.add((i, 0))
        elif key == "macro_alignment" and i < len(before["sequence"].get("mls_units", [])):
            tasks_ok |= {(i, j) for j in range(len(before["sequence"]["mls_units"][i].get("tasks") or []))}
    units_ok = {loc[1] for loc in flagged if loc[0] == "unit"}
    assumptions_ok = {loc[1] for loc in flagged if loc[0] == "assumption"}
    problems: list[str] = []

    b_seq, a_seq = before["sequence"], after["sequence"]
    for key in ("macro_objective", "global_context"):
        if a_seq.get(key) != b_seq.get(key):
            problems.append(f"{key} changed; a repair changes only what the issues point at")
    b_units, a_units = b_seq.get("mls_units", []), a_seq.get("mls_units", [])
    if [u.get("mls_id") for u in a_units if isinstance(u, dict)] != [u.get("mls_id") for u in b_units]:
        return problems + ["units were added, removed, renamed or reordered; a repair keeps the same units"]
    splits = split_origins(b_seq, a_seq, issues, max_steps)
    for i, (bu, au) in enumerate(zip(b_units, a_units)):
        for key in set(bu) | set(au):
            if key in ("tasks", "mls_id") or bu.get(key) == au.get(key):
                continue
            if i not in units_ok and (i, key) not in fields_ok:
                problems.append(f"mls_units[{i}].{key} changed but no issue points at it")
        bt, at = bu.get("tasks") or [], au.get("tasks") or []
        if i in splits:
            for j, (o, y) in enumerate(zip(splits[i], at)):
                if i not in units_ok and (i, o) not in tasks_ok and not _same_step(bt[o], y, splits[i]):
                    problems.append(f"mls_units[{i}].tasks[{j}] changed but no issue points at it")
            continue
        if len(bt) != len(at):
            problems.append(f"mls_units[{i}] has {len(at)} steps, was {len(bt)}; a repair edits steps in place")
            continue
        for j, (x, y) in enumerate(zip(bt, at)):
            if x != y and i not in units_ok and (i, j) not in tasks_ok:
                problems.append(f"mls_units[{i}].tasks[{j}] changed but no issue points at it")
    # A unit's fallbacks describe its steps, so a repair to a unit may update them too;
    # otherwise a fixed step leaves a fallback that still describes the old one.
    repaired_units = {b_units[i].get("mls_id") for i in
                      units_ok | {i for i, _ in tasks_ok} | {i for i, _ in fields_ok} if i < len(b_units)}
    b_as, a_as = before.get("environment_assumptions") or [], after.get("environment_assumptions") or []
    if len(b_as) != len(a_as):
        problems.append("fallbacks were added or removed; a repair edits them in place")
    else:
        for k, (x, y) in enumerate(zip(b_as, a_as)):
            same_unit = isinstance(x, dict) and isinstance(y, dict) and x.get("mls_id") == y.get("mls_id")
            if x != y and k not in assumptions_ok and not (same_unit and x.get("mls_id") in repaired_units):
                problems.append(f"environment_assumptions[{k}] changed but no issue points at it or at its unit")
    return problems
