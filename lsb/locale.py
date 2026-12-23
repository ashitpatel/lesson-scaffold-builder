# SPDX-License-Identifier: Apache-2.0
"""Locale handling: generalize, keep the source's locale, or relocalize.

The pipeline generalizes locale-specific content by default: places and polities,
subject and strand names, everyday objects that vary by locale, and stories
with cultural or religious weight. The user may instead keep the source's
locale, or generalize, then relocalize: the run logs every removed item, proposes
an equivalent in the user's target locale, and applies only what the user
reviews. Equivalents match by category (a market for a market) or, opt-in, by
role: whatever does the same job in the lesson.
"""

from __future__ import annotations

from typing import Any

from lsb import ask

MODES = ("generalize", "keep", "relocalize")
# How relocalize finds equivalents: the same kind of thing, or whatever does the same job.
METHODS = ("category", "role")
MAX_ROLE_OPTIONS = 3
MAX_SITUATIONS = 2
MAX_SITUATION_EDITS = 12
MIN_QUOTE_CHARS = 4  # shorter quotes match almost any notes by accident

GENERIC_RULE = ("Generic labels: use context-neutral names (e.g. `Community_Governance_Body`, "
                '"the local market", "a nearby clinic"), not names of specific countries, laws, '
                "agencies, programmes or currencies.")
KEEP_RULE = ("Keep the source's locale: keep place and polity names, subject names, everyday "
             "objects and culturally weighted stories as written; do not replace them with generic "
             "labels. All other constraints still apply.")

GENERIC_SCOPE = "Locale scope: `generic`. G09 applies: flag region-specific entities."
KEPT_SCOPE = ("Locale scope: `kept`: the run keeps the source's locale. "
              "Do not file G09 issues for region-specific names; G10 still applies.")


def locale_rule(mode: str) -> str:
    """The {{LOCALE_RULE}} value for prompts/05-decompose.md."""
    return KEEP_RULE if mode == "keep" else GENERIC_RULE


def relocalized_rule(approved: list[str]) -> str:
    """The {{LOCALE_RULE}} for repairing cards whose local wording a user approved."""
    return ("- PREVIOUS_OUTPUT has been relocalized for its class, and the user approved this wording. Keep every "
            "phrase below exactly; don't make it generic and don't bring back the source's own local terms. "
            "Fix the text around it.\n" + "\n".join(f"  - {t.strip(' ,;')}" for t in approved))


def locale_scope(mode: str, approved: tuple[str, ...] | list[str] = ()) -> str:
    """The {{LOCALE_SCOPE}} value for prompts/50-critic.md.

    `approved` lists relocalized terms the user already reviewed: the critic
    must not file G09 issues for exactly those strings.
    """
    if mode == "keep":
        return KEPT_SCOPE
    scope = GENERIC_SCOPE
    terms = [t for t in approved if isinstance(t, str) and t.strip()]
    if terms:
        scope += (" Approved relocalized terms (reviewed already; do not file G09 issues "
                  f"for exactly these): {'; '.join(terms)}.")
    return scope


def check_locale_log(obj: Any) -> list[str]:
    """Shape-check a 55-locale-log reply: a list of original/generic/category entries."""
    if not isinstance(obj, dict) or not isinstance(obj.get("locale_log"), list):
        return ["output has no 'locale_log' list"]
    problems = []
    for i, e in enumerate(obj["locale_log"]):
        if not isinstance(e, dict):
            problems.append(f"locale_log[{i}] is not an object")
            continue
        for key in ("original", "category"):
            if not isinstance(e.get(key), str) or not e[key].strip():
                problems.append(f"locale_log[{i}] has no {key!r}")
        if "generic" in e and e["generic"] is not None and not isinstance(e["generic"], str):
            problems.append(f"locale_log[{i}] 'generic' is not a string")
        if "drop_reason" in e and e["drop_reason"] not in (None, "locale", "withheld"):
            problems.append(f"locale_log[{i}] 'drop_reason' is not null, 'locale' or 'withheld'")
    return problems


def check_proposals(obj: Any, n_log: int) -> list[str]:
    """Shape-check a 56-relocalize reply against its locale log."""
    if not isinstance(obj, dict) or not isinstance(obj.get("proposals"), list):
        return ["output has no 'proposals' list"]
    problems = []
    seen = set()
    for p in obj["proposals"]:
        if not isinstance(p, dict):
            problems.append("a proposal is not an object")
            continue
        i = p.get("id")
        if not isinstance(i, int) or not 0 <= i < n_log or i in seen:
            problems.append(f"proposal id {i!r} is not a fresh locale-log index")
            continue
        seen.add(i)
        if not isinstance(p.get("proposed"), str) or not p["proposed"].strip():
            problems.append(f"proposal {i} has no 'proposed' text")
    return problems


def check_additions(obj: Any) -> list[str]:
    """Shape-check a 57-locale-add reply: unit/step/anchor/addition entries."""
    if not isinstance(obj, dict) or not isinstance(obj.get("additions"), list):
        return ["output has no 'additions' list"]
    problems = []
    for n, a in enumerate(obj["additions"]):
        if not isinstance(a, dict):
            problems.append(f"additions[{n}] is not an object")
            continue
        if not isinstance(a.get("unit"), str) or not a["unit"].strip():
            problems.append(f"additions[{n}] has no 'unit' id")
        if not isinstance(a.get("step"), int):
            problems.append(f"additions[{n}] has no 'step' number")
        for key in ("anchor", "addition"):
            if not isinstance(a.get(key), str) or not a[key].strip():
                problems.append(f"additions[{n}] has no {key!r}")
    return problems


def addition_choices(additions: list[dict]) -> list[ask.Choice]:
    """One approve/skip-or-own-text choice per locale addition, for the ask layer."""
    choices = []
    for n, a in enumerate(additions):
        where = f"{a['unit']} step {a['step']}"
        addition = a["addition"]
        context = (f"After: {a['anchor']}\n"
                   f"Why this fits {a.get('reason', 'your locale')}")
        choices.append(ask.Choice(
            f"locale_add_{n}", f"Add locale detail to {where}?",
            ((addition, f"Add '{addition}'", ""),
             ("", "Skip", "leave as is")),
            addition, free_text=True, context=context))
    return choices


def apply_additions(sequence: dict, additions: list[dict],
                    decisions: dict[int, str]) -> tuple[dict, list[str]]:
    """Insert approved additions after their anchors in task actions.

    Returns (sequence, notes). Only non-empty decisions whose unit, step and
    anchor are all found are applied, after the anchor's first occurrence.
    Anything missing is reported, never guessed at. Inputs are not mutated.
    """
    import copy

    out = copy.deepcopy(sequence)
    notes = []
    units = {u.get("mls_id"): u for u in out.get("mls_units", []) if isinstance(u, dict)}
    for n, a in enumerate(additions):
        want = decisions.get(n, "")
        if not want:
            continue
        unit = units.get(a.get("unit"))
        if unit is None:
            notes.append(f"locale addition {n}: unit {a.get('unit')!r} not found, skipped")
            continue
        task = next((t for t in (unit.get("tasks") or [])
                     if isinstance(t, dict) and t.get("step") == a.get("step")), None)
        if task is None:
            notes.append(f"locale addition {n}: {a.get('unit')} step {a.get('step')} not found, skipped")
            continue
        action = task.get("action") or ""
        anchor = a.get("anchor") or ""
        if not anchor or anchor not in action:
            notes.append(f"locale addition {n}: anchor not found in {a.get('unit')} step {a.get('step')}, skipped")
            continue
        if not anchor[-1].isspace() and (want[0].isalnum() or want[0] == "("):
            want = " " + want
        rest = action.split(anchor, 1)[1]
        if want[-1] in ",;" and rest[:1] in tuple(",;.:?!"):
            want = want[:-1]  # the card already has the punctuation
        task["action"] = action.replace(anchor, anchor + want, 1)
        notes.append(f"locale addition {n}: added to {a.get('unit')} step {a.get('step')}")
    return out, notes


def review_choices(proposals: list[dict], log: list[dict]) -> list[ask.Choice]:
    """One approve/skip-or-own-text choice per proposal, for the ask layer."""
    choices = []
    for p in proposals:
        entry = log[p["id"]]
        original = entry.get("original", "")
        generic = entry.get("generic") or "(dropped)"
        proposed = p["proposed"]
        context = (f"Removed: {original}\nNow reads: {generic}\n"
                   f"Why this fits {p.get('reason', 'your locale')}")
        choices.append(ask.Choice(
            f"locale_{p['id']}", f"Relocalize '{original}'?",
            ((proposed, f"Use '{proposed}'", ""),
             ("", "Skip", "leave the generic wording")),
            proposed, free_text=True, context=context))
    return choices


def check_role_map(obj: Any, n_log: int) -> list[str]:
    """Shape-check a 56b-role-map reply against its locale log.

    `sensitive_topic` must be present: a missing answer can't be read as "not
    sensitive", because that is what decides whether guesses may be offered.
    """
    if not isinstance(obj, dict) or not isinstance(obj.get("mappings"), list):
        return ["output has no 'mappings' list"]
    problems = []
    topic = obj.get("sensitive_topic", "")
    if topic is not None and (not isinstance(topic, str) or not topic.strip()):
        problems.append("'sensitive_topic' is not null or a topic")
    seen = set()
    for m in obj["mappings"]:
        if not isinstance(m, dict):
            problems.append("a mapping is not an object")
            continue
        i = m.get("id")
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < n_log or i in seen:
            problems.append(f"mapping id {i!r} is not a fresh locale-log index")
            continue
        seen.add(i)
        if not isinstance(m.get("function"), str) or not m["function"].strip():
            problems.append(f"mapping {i} has no 'function' text")
        options = m.get("options")
        if not isinstance(options, list) or not 1 <= len(options) <= MAX_ROLE_OPTIONS:
            problems.append(f"mapping {i} does not have 1 to {MAX_ROLE_OPTIONS} options")
            continue
        for o in options:
            if not isinstance(o, dict) or not isinstance(o.get("proposed"), str) or not o["proposed"].strip():
                problems.append(f"mapping {i} has an option with no 'proposed' text")
            elif o.get("basis") not in ("user_notes", "ai_guess"):
                problems.append(f"mapping {i} has an option whose 'basis' is not user_notes or ai_guess")
    return problems


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _situation_problem(o: Any) -> str | None:
    """What is wrong with one situation option, or None."""
    edits = o.get("edits") if isinstance(o, dict) else None
    if not isinstance(edits, list) or not 1 <= len(edits) <= MAX_SITUATION_EDITS or \
            not all(isinstance(e, dict) and isinstance(e.get(k), str) and e[k].strip()
                    for e in edits for k in ("find", "replace")):
        return f"it needs 1 to {MAX_SITUATION_EDITS} find/replace edits"
    if not isinstance(o.get("proposed"), str) or not o["proposed"].strip() or \
            o.get("basis") not in ("user_notes", "ai_guess"):
        return "it needs a 'proposed' label and a valid 'basis'"
    return None


def _invented_contact(texts: list[str], locale_notes: str) -> str | None:
    """A phone number or web address that isn't in the user's notes, else None.

    A model recalls these from memory, and a wrong helpline number does harm.
    """
    import re

    digits = re.sub(r"\D", "", locale_notes)
    for text in texts:
        for m in re.finditer(r"\+?\d(?:[\s().-]*\d){4,}|(?:https?://|www\.)\S+", text):
            number = re.sub(r"\D", "", m.group(0))
            known = number in digits if m.group(0)[0] in "+0123456789" else m.group(0) in locale_notes
            if not known:
                return m.group(0)
    return None


def _article_fits(proposed: str, generic: str) -> str:
    """Drop a leading a/an/the the generic phrase doesn't have: the card already holds one."""
    import re

    article = re.compile(r"^(?:a|an|the)\s+", re.I)
    return proposed if article.match(generic.strip()) else article.sub("", proposed)


def _settle_basis(o: dict, known: str, where: str, notes: list[str]) -> dict:
    """The option with its basis checked: `user_notes` needs a quote found in the notes."""
    quote = _plain(o["quote"]) if isinstance(o.get("quote"), str) else ""
    basis = o["basis"]
    if basis == "user_notes" and (len(quote) < MIN_QUOTE_CHARS or quote not in known):
        basis = "ai_guess"
        notes.append(f"{where}: '{o['proposed']}' relabelled an AI guess; its quote is not in your notes")
    return {**o, "proposed": o["proposed"].strip(), "basis": basis,
            "quote": o.get("quote") if basis == "user_notes" else None}


def settle_situations(role_map: dict, locale_notes: str, sequence: dict,
                      assumptions: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """The situations a reviewer can be offered: (situations, notes).

    The same basis and sensitive-topic rules as `settle_role_map`. A malformed option
    is dropped on its own, so one slip can't cost the rest of the map. So is an option
    if any of its phrases isn't in the sequence: half a swap would leave
    two settings in one story.
    """
    if role_map.get("sensitive_topic") and not locale_notes.strip():
        return [], []  # settle_role_map says why
    known, out, notes = _plain(locale_notes), [], []
    found = role_map.get("situations")
    for n, s in enumerate(found[:MAX_SITUATIONS] if isinstance(found, list) else []):
        if not isinstance(s, dict) or not isinstance(s.get("options"), list) or \
                not all(isinstance(s.get(k), str) and s[k].strip() for k in ("now", "function")):
            notes.append(f"situation {n} dropped; it needs 'now', 'function' and options")
            continue
        options = []
        for o in s["options"][:MAX_ROLE_OPTIONS]:
            problem = _situation_problem(o)
            if problem or o["proposed"] in [x["proposed"] for x in options]:
                notes.append(f"situation {n}: an option dropped; {problem or 'its label is repeated'}")
                continue
            contact = _invented_contact([e["replace"] for e in o["edits"]], locale_notes)
            if contact:
                notes.append(f"situation {n}: '{o['proposed']}' dropped; '{contact}' is not in your notes")
                continue
            applied, _, missing = apply_edits(sequence, o["edits"], assumptions)
            if applied is None:
                notes.append(f"situation {n}: '{o['proposed']}' dropped; not in the cards: '{missing}'")
            else:
                options.append(_settle_basis(o, known, f"situation {n}", notes))
        if options:
            out.append({**s, "id": n, "options": options})
    return out, notes


def texts(sequence: dict, assumptions: list[dict] | None = None):
    """Every text localization may edit, as (holder, key): goals and titles too, so
    a card's goal never names something its steps no longer mention."""
    slots = [(sequence, "macro_objective")]
    for u in sequence.get("mls_units", []):
        slots += [(u, "title"), (u, "macro_alignment")]
        slots += [(t, "action") for t in u.get("tasks") or []]
    for a in assumptions or []:
        slots += [(a, "assumes"), (a, "if_not")]
    return [(d, k) for d, k in slots if isinstance(d, dict) and isinstance(d.get(k), str)]


def unrelated(issue: dict, spots: list, before: dict, after: dict) -> bool:
    """Whether a review issue is about something localization neither changed nor bears on.

    `spots` are the places it points at (optimise.locations); `before` and `after`
    are {"sequence", "environment_assumptions"}. True only if every spot reads the
    same in both and the issue uses no word that localization added or removed.
    """
    import re

    def at(full: dict, spot: tuple):
        try:
            if spot[0] == "assumption":
                return full["environment_assumptions"][spot[1]]
            unit = full["sequence"]["mls_units"][spot[1]]
            return unit if spot[0] == "unit" else unit["tasks"][spot[2]] if spot[0] == "task" else unit[spot[2]]
        except (KeyError, IndexError, TypeError):
            return None

    def words(text: str) -> set[str]:
        return set(re.findall(r"\w{4,}", text.casefold()))

    if not spots or any(at(after, s) is None or at(before, s) != at(after, s) for s in spots):
        return False
    old, new = (words(" ".join(d[k] for d, k in texts(f["sequence"], f["environment_assumptions"])))
                for f in (before, after))
    return not words(str(issue.get("problem"))) & (old ^ new)


def apply_edits(sequence: dict, edits: list[dict], assumptions: list[dict] | None = None
                ) -> tuple[dict | None, list[dict] | None, str]:
    """Apply a set of find/replace edits to steps, goals and fallbacks, all or none.

    Returns (sequence, assumptions, ""), or (None, None, missing phrase) when a
    phrase isn't found. Every phrase is located in the original text, longest
    first, so one edit can't rewrite another's result. Inputs are not mutated.
    """
    import copy
    import re

    out, out_a = copy.deepcopy(sequence), copy.deepcopy(assumptions)
    by_find = {e["find"]: e["replace"] for e in edits}
    pattern = re.compile("|".join(re.escape(f) for f in sorted(by_find, key=len, reverse=True)))
    found = set()

    def swap(text: str) -> str:
        found.update(f for f in by_find if f in text)
        return pattern.sub(lambda m: by_find[m.group(0)], text)

    for holder, key in texts(out, out_a):
        holder[key] = swap(holder[key])
    for f in by_find:
        if f not in found:
            return None, None, f
    return out, out_a, ""


def settle_role_map(role_map: dict, log: list[dict], locale_notes: str) -> tuple[list[dict], list[str]]:
    """Apply the rules code can decide to a checked role map: (mappings, notes).

    - Entries the sequence dropped are never mapped back in.
    - A mapping must repeat the phrase it replaces; if that isn't the entry with
      its id, the ids have slipped and the mapping is dropped.
    - An option counts as `user_notes` only if its quote is in the user's notes;
      otherwise it is relabelled `ai_guess`.
    - On a sensitive topic with no locale notes, nothing is offered.
    Inputs are not mutated.
    """
    topic = role_map.get("sensitive_topic")
    if topic and not locale_notes.strip():
        return [], [f"role mapping withheld: sensitive topic ({topic}) and no locale notes; "
                    "add what you know about the locale and run again"]
    known = _plain(locale_notes)
    out, notes = [], []
    for m in role_map["mappings"]:
        generic = log[m["id"]].get("generic")
        if not generic:
            notes.append(f"locale {m['id']} ({log[m['id']].get('original')}): "
                         "dropped in the sequence, not mapped")
            continue
        if _plain(str(m.get("replaces") or "")) != _plain(generic):
            notes.append(f"locale {m['id']}: mapping dropped; it was written for "
                         f"'{m.get('replaces')}', not '{generic}'")
            continue
        options = []
        for o in m["options"]:
            contact = _invented_contact([o["proposed"]], locale_notes)
            if contact:
                notes.append(f"locale {m['id']}: '{o['proposed']}' dropped; '{contact}' is not in your notes")
                continue
            o = {**o, "proposed": _article_fits(o["proposed"].strip(), generic)}
            if o["proposed"] not in [x["proposed"] for x in options]:
                options.append(_settle_basis(o, known, f"locale {m['id']}", notes))
        if not options:
            continue
        out.append({**m, "options": options})
    return out, notes


def _role_options(options: list[dict]) -> tuple[list[tuple[str, str, str]], str]:
    """(value, label, hint) per option plus Skip, and the default value."""
    out, default = [], ""
    for o in options:
        if o["basis"] == "user_notes":
            source = f"from your notes: \"{o['quote']}\""
            default = default or o["proposed"]
        else:
            source = "AI guess, check it locally"
        reason = o.get("reason")
        out.append((o["proposed"], f"Use '{o['proposed']}'", f"{source}; {reason}" if reason else source))
    return out + [("", "Skip", "leave the wording as it is")], default


def situation_choices(situations: list[dict]) -> list[ask.Choice]:
    """One pick-or-skip choice per situation. No own-text answer: a swap is a set of edits."""
    choices = []
    for s in situations:
        options, default = _role_options(s["options"])
        shown = "\n".join(f"  {o['proposed']}: " + "; ".join(f"'{e['find']}' -> '{e['replace']}'" for e in o["edits"])
                          for o in s["options"])
        choices.append(ask.Choice(
            f"locale_situation_{s['id']}", "Does this situation carry the same weight where you teach?",
            tuple(options), default,
            context=f"Now: {s['now']}\nWhat it does in the lesson: {s['function']}\nEdits:\n{shown}"))
    return choices


def role_choices(mappings: list[dict], log: list[dict]) -> list[ask.Choice]:
    """One pick-an-option, skip or own-text choice per settled mapping.

    The default is the first option the user's own notes support. An AI guess is
    never a default, so an unattended run can't put one on the cards.
    """
    choices = []
    for m in mappings:
        entry = log[m["id"]]
        options, default = _role_options(m["options"])
        choices.append(ask.Choice(
            f"locale_{m['id']}", f"What does the same job as '{entry.get('original', '')}'?",
            tuple(options), default, free_text=True,
            context=(f"Removed: {entry.get('original', '')}\nNow reads: {entry['generic']}\n"
                     f"What it does in the lesson: {m['function']}")))
    return choices


def apply_locale(sequence: dict, log: list[dict], decisions: dict[int, str],
               assumptions: list[dict] | None = None) -> tuple[dict, list[dict] | None, list[str]]:
    """Replace approved generics with the reviewed terms.

    Returns (sequence, assumptions, notes). Only non-empty decisions whose
    generic text is found are applied, in task actions, goals, titles and
    condition/fallback texts. Anything missing is reported, never guessed at. Inputs are not
    mutated.
    """
    import copy

    out = copy.deepcopy(sequence)
    out_a = copy.deepcopy(assumptions) if assumptions is not None else None
    notes = []
    for i, entry in enumerate(log):
        want = decisions.get(i, "")
        if not want:
            continue
        generic = entry.get("generic") or ""
        if not generic:
            notes.append(f"locale {i} ({entry.get('original')}): dropped in the sequence, nothing to replace")
            continue
        hits = 0
        for holder, key in texts(out, out_a):
            if generic in holder[key]:
                holder[key] = holder[key].replace(generic, want)
                hits += 1
        if hits:
            notes.append(f"locale {i}: '{generic}' -> '{want}' ({hits} place(s))")
        else:
            notes.append(f"locale {i} ({entry.get('original')}): '{generic}' not found, left generic")
    return out, out_a, notes


def output_language(value: Any) -> str | None:
    """Normalize an output-language answer; blank or English means no translation."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.lower() in ("en", "english"):
        return None
    return text


def source_language(value: Any) -> str | None:
    """Normalize a source-language answer; blank or English means no intake translation."""
    return output_language(value)


def check_intake(source_text: str, after: Any) -> list[str]:
    """Shape-check a 04-translate-source reply: non-empty text that is not the input."""
    if not isinstance(after, dict):
        return ["output has no JSON object"]
    text = after.get("source_text")
    if not isinstance(text, str) or not text.strip():
        return ["output has no 'source_text' text"]
    if text == source_text:
        return ["translation matches the source; translate it into English"]
    return []


def check_translation(before_seq: dict, before_assump: list,
                      after: Any) -> list[str]:
    """Shape-check a 59-translate reply against the English sequence.

    Only teacher-facing prose may differ (objective, titles, alignments,
    actions, condition/fallback texts). Structure, ids, roles, numbers, and
    anything emptied are problems.
    """
    if not isinstance(after, dict) or not isinstance(after.get("sequence"), dict):
        return ["output has no 'sequence' object"]
    if not isinstance(after.get("assumptions"), list):
        return ["output has no 'assumptions' list"]
    problems = []
    seq = after["sequence"]
    if not isinstance(seq.get("macro_objective"), str) or not seq["macro_objective"].strip():
        problems.append("macro_objective is missing or empty")
    if seq.get("global_context") != (before_seq.get("global_context") or {}):
        problems.append("global_context changed; only prose is translated")
    before_units = before_seq.get("mls_units") or []
    units = seq.get("mls_units")
    if not isinstance(units, list) or [u.get("mls_id") for u in units if isinstance(u, dict)] != \
            [u.get("mls_id") for u in before_units]:
        return problems + ["units changed; translate the same units in the same order"]
    for b, u in zip(before_units, units):
        uid = b.get("mls_id")
        if u.get("dependencies") != b.get("dependencies") or \
                u.get("duration_weeks") != b.get("duration_weeks"):
            problems.append(f"{uid}: dependencies or weeks changed")
        for key in ("title", "macro_alignment"):
            if b.get(key) and (not isinstance(u.get(key), str) or not u[key].strip()):
                problems.append(f"{uid}: {key} emptied")
        before_tasks = b.get("tasks") or []
        tasks = u.get("tasks")
        if not isinstance(tasks, list) or len(tasks) != len(before_tasks):
            problems.append(f"{uid}: tasks changed; translate the same steps in order")
            continue
        for bt, t in zip(before_tasks, tasks):
            if not isinstance(t, dict) or t.get("step") != bt.get("step") or \
                    t.get("role") != bt.get("role"):
                problems.append(f"{uid}: a step number or role changed")
                continue
            if bt.get("action") and (not isinstance(t.get("action"), str) or not t["action"].strip()):
                problems.append(f"{uid} step {bt.get('step')}: action emptied")
    before_assump = before_assump or []
    assumptions = after["assumptions"]
    if [a.get("mls_id") for a in assumptions if isinstance(a, dict)] != \
            [a.get("mls_id") for a in before_assump]:
        problems.append("assumptions changed; translate the same entries in the same order")
    else:
        for b, a in zip(before_assump, assumptions):
            for key in ("assumes", "if_not"):
                if b.get(key) and (not isinstance(a.get(key), str) or not a[key].strip()):
                    problems.append(f"{b.get('mls_id')}: {key} emptied")
    note = after.get("stuck_note")
    if note is not None:  # absent means the English note is kept; present must be usable
        if not isinstance(note, dict) or not isinstance(note.get("heading"), str) or not note["heading"].strip():
            problems.append("stuck_note has no 'heading' text")
        elif not isinstance(note.get("lines"), list) or not note["lines"] or \
                not all(isinstance(line, str) and line.strip() for line in note["lines"]):
            problems.append("stuck_note has no 'lines' list of texts")
    return problems
