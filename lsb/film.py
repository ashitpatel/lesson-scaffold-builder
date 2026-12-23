"""Write or check the script of a short cartoon that goes with a lesson.

    python3 -m lsb.film write SOURCE RUN_DIR --place "Madurai, India" --language Tamil --voice Vani
    python3 -m lsb.film check FILM.json [--source SOURCE]

`write` drafts a script with prompts/70-film-script.md; `check` takes one that anybody wrote.
Both then use code for what can be measured (`problems`) and prompts/71-film-review.md for what
can't: a reviewer who isn't told who speaks says who could be speaking. `settle` compares that
with the script. A line is a problem if its speaker couldn't be saying it, or if it runs into
another speaker's line and either could be saying both.

The script is drawn by scripts/film/render_film.swift, on a Mac.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from lsb import leave_open, refine, run

SCRIPT, REVIEW = "70-film-script.md", "71-film-review.md"
NARRATOR = "narrator"
ATTEMPTS = 3
MIN_PITCH_STEP = 1.05  # same number as minPitchStep in the renderer
MAX_LINE = 160
MIN_GAP = 90

BACKDROPS = ("room", "houses", "towers", "hills", "sea", "flatmountain")
PROPS = ("ball", "stillball", "goal", "uprights", "football", "lights", "lamp", "busstop", "truck", "car", "motorbike",
         "fallenbike", "seawall", "speaker", "gas", "bunting", "bench", "chair", "desk", "table", "frame", "door", "gate",
         "clinic", "board", "tree", "palm", "phone", "watch", "wisp", "sofa")
POSES = ("stand", "walk", "run", "kick", "limp", "sit", "slump", "sitTalk", "talk", "offer", "refuse", "cheer", "comfort",
         "hold", "cry")
FACES = ("neutral", "happy", "sad", "cry", "worried", "ashamed")
STYLES = ("short", "cap", "parted", "long", "bun", "curly")


def _numbers(value: Any, low: int = 1, high: int = 2) -> bool:
    return (isinstance(value, list) and low <= len(value) <= high
            and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in value))


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def problems(film: Any, voices: list[str] | None = None) -> list[str]:
    """What code can see is wrong with a film script; [] means it can be drawn and its speakers told apart."""
    if not isinstance(film, dict):
        return ["the script is not an object"]
    out = [f"'{k}' is missing" for k in ("title", "title_en", "badge", "intro", "intro_en", "outro", "outro_en")
           if not _text(film.get(k))]
    if _text(film.get("intro_en")) and "made-up story" not in film["intro_en"]:
        out.append("intro_en must say that this is a made-up story")
    parts = {}
    for key, kind in (("cast", dict), ("voices", dict), ("scenes", list), ("pitch", dict), ("pace", dict)):
        parts[key] = film.get(key, {} if key in ("pitch", "pace") else None)
        if not isinstance(parts[key], kind) or (key in ("cast", "voices", "scenes") and not parts[key]):
            return [*out, f"'{key}' is missing or not in the right form"]
    cast, sound, pitch = parts["cast"], parts["voices"], parts["pitch"]
    for key in ("pitch", "pace"):
        for who, n in parts[key].items():
            if not _numbers([n]) or not 0.5 <= n <= 1.6:
                return [*out, f"{key} of '{who}' must be a number from 0.5 to 1.6"]
    for who, c in cast.items():
        if not isinstance(c, dict) or not all(_text(c.get(k)) for k in ("skin", "hair", "style", "top", "legs")):
            out.append(f"cast '{who}' needs skin, hair, style, top and legs")
        elif c["style"] not in STYLES:
            out.append(f"cast '{who}': unknown hair style '{c['style']}'")
    if "n" not in sound:
        out.append("voices has no 'n' for the narrator")
    speakers = set()
    for i, scene in enumerate(parts["scenes"]):
        at = f"scene {i}"
        if not isinstance(scene, dict):
            out.append(f"{at} is not an object")
            continue
        bg, props, actors, lines = scene.get("bg"), scene.get("props", []), scene.get("actors", []), scene.get("lines")
        if not isinstance(bg, dict) or bg.get("kind") not in BACKDROPS:
            out.append(f"{at}: unknown backdrop")
        for p in props if isinstance(props, list) else [None]:
            if not isinstance(p, dict) or p.get("type") not in PROPS or not _numbers([p.get("x")]):
                out.append(f"{at}: a prop has no x or an unknown type: {p.get('type') if isinstance(p, dict) else p}")
        here: dict[str, float] = {}
        for a in actors if isinstance(actors, list) else [None]:
            if not isinstance(a, dict) or a.get("who") not in cast or not _numbers(a.get("x")):
                out.append(f"{at}: an actor is not in the cast or has no x")
                continue
            if a.get("pose") not in POSES or a.get("face", "neutral") not in FACES:
                out.append(f"{at}: '{a['who']}' has an unknown pose or face")
            for who, x in here.items():
                if abs(x - a["x"][-1]) < MIN_GAP:
                    out.append(f"{at}: '{who}' and '{a['who']}' stand on top of each other")
            here[a["who"]] = a["x"][-1]
        if not isinstance(lines, list) or not lines:
            out.append(f"{at} has no lines")
            continue
        for j, line in enumerate(lines):
            if not isinstance(line, dict) or not _text(line.get("t")):
                out.append(f"line {i}.{j} has no text")
                continue
            if len(line["t"]) > MAX_LINE:
                out.append(f"line {i}.{j} is longer than {MAX_LINE} characters")
            who = line.get("v")
            if who is None:
                continue
            if who == "n":
                out.append(f"line {i}.{j}: 'n' is the narrator; leave 'v' out")
            elif who not in here:
                out.append(f"line {i}.{j}: '{who}' speaks but is not on screen")
            elif not (_text(cast[who].get("name")) and _text(cast[who].get("name_en"))):
                out.append(f"'{who}' speaks but has no name and name_en to show")
            elif who not in sound:
                out.append(f"'{who}' speaks but has no voice")
            speakers.add(who)
    if voices:
        out += [f"voice '{v}' of '{k}' is not one of: {', '.join(voices)}" for k, v in sound.items() if v not in voices]
    heard = sorted((str(sound[w]), pitch.get(w, 1), w) for w in {"n", *speakers} if w in sound)
    for (v1, p1, a), (v2, p2, b) in zip(heard, heard[1:]):
        if v1 == v2 and p2 / p1 < MIN_PITCH_STEP:
            out.append(f"'{a}' and '{b}' sound the same: give them different voices, or pitches at least a tenth apart")
    return list(dict.fromkeys(out))


def blind(film: dict) -> list[dict]:
    """The film as the reviewer gets it: who is there and what is said, not who says it."""
    cast = film["cast"]
    return [{"scene": i,
             # 'talk' and an open mouth would give the speaker away
             "on_screen": [{"id": a["who"], "name": cast[a["who"]].get("name_en") or cast[a["who"]].get("name") or "someone with no name",
                            "looks": a.get("face", "neutral")} for a in s.get("actors", [])],
             "lines": [{"id": f"{i}.{j}", "text": ln["t"], **({"english": ln["en"]} if ln.get("en") else {})}
                       for j, ln in enumerate(s["lines"])]} for i, s in enumerate(film["scenes"])]


def settle(film: dict, review: dict, questions: list[str]) -> list[dict]:
    """Compare a blind review with the script. Raises run.StageError if the review can't be used."""
    rows = review.get("lines")
    said = {str(r.get("id")): r for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
    name = {k: c.get("name_en") or c.get("name") or k for k, c in film["cast"].items()} | {NARRATOR: "the narrator"}
    issues = []
    for i, scene in enumerate(film["scenes"]):
        before = None
        for j, line in enumerate(scene["lines"]):
            at, who = f"{i}.{j}", line.get("v") or NARRATOR
            could = said.get(at, {}).get("could_be")
            if not isinstance(could, list) or not could:
                raise run.StageError(f"the review says nothing about line {at}")
            if who not in could:
                heard = " or ".join(name.get(c, str(c)) for c in could)
                issues.append({"line": at, "problem": f"{name[who]} says this, but a viewer would take it as {heard}",
                               "fix": "Reword it so that only its speaker could say it, or give it to whoever it sounds like."})
            if before and before[1] != who and (before[1] in could or who in before[2]):
                issues.append({"line": at, "problem": f"{name[before[1]]} says line {before[0]} and {name[who]} says this one, "
                                                      "but one of them could be saying both, so a viewer can't tell that the speaker changed",
                               "fix": "Give both lines to one speaker (the character, if it is about feelings), or put the narrator's line in a scene of its own."})
            before = (at, who, could)
    for p in review.get("problems") or []:
        if isinstance(p, dict) and _text(p.get("problem")):
            issues.append({"line": p.get("line"), "problem": p["problem"], "fix": p.get("fix") or ""})
    rulings = {str(r.get("id")): r for r in review.get("open_questions") or [] if isinstance(r, dict)}
    for n, question in enumerate(questions, 1):
        r = rulings.get(str(n), {})
        if r.get("status") not in leave_open.STATUSES:
            raise run.StageError(f"the review gave no ruling on open question {n}")
        if r["status"] != "held":
            issues.append({"line": None, "problem": f"open question \"{question}\" is {r['status']}: {r.get('problem') or 'no detail given'}",
                           "fix": r.get("fix") or "Ask it at the end and leave it unanswered."})
    return issues


def _ask(model: run.Model, prompt: str, values: dict[str, str], save: Path | None) -> dict:
    system, user, missing = run.build_request(prompt, values)
    if missing:
        raise run.StageError(f"{prompt}: no value for {missing}")
    text, _ = model.complete(system, user)
    if save:
        save.write_text(text, encoding="utf-8")
    return run.extract_json(text)


def _repeat_english(film: dict) -> None:
    """An English film needs no translation, so the English fields repeat the originals."""
    cast = film.get("cast")
    for part, keys in ((film, ("title", "intro", "outro")),
                       *((c, ("name",)) for c in (cast.values() if isinstance(cast, dict) else []) if isinstance(c, dict))):
        for k in keys:
            if k in part:
                part.setdefault(f"{k}_en", part[k])


def _questions(questions: list[str]) -> str:
    return run._dump([{"id": n, "question": q} for n, q in enumerate(questions, 1)]) if questions else run.NONE


def review(model: run.Model, film: dict, questions: list[str], save: Path | None = None) -> list[dict]:
    """Issues from one blind review, asked again once if the reply can't be used."""
    values = {"FILM_LINES": run._dump(blind(film)), "OPEN_QUESTIONS": _questions(questions)}
    for last in (False, True):
        try:
            return settle(film, _ask(model, REVIEW, values, save), questions)
        except run.StageError:
            if last:
                raise
    raise AssertionError("unreachable")


def write(model: run.Model, source: str, lesson: dict, place: str, language: str, voices: list[str],
          notes: str, out_dir: Path) -> tuple[dict | None, list[dict]]:
    """Draft, check and revise. Returns the last script and what is still wrong with it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    questions = leave_open.find(source)
    film, issues = None, []
    for attempt in range(1, ATTEMPTS + 1):
        film = _ask(model, SCRIPT, {
            "LESSON": run._dump(lesson), "SOURCE_TEXT": source, "PLACE": place, "LANGUAGE": language,
            "NOTES": notes or run.NONE, "VOICES": ", ".join(voices), "OPEN_QUESTIONS": _questions(questions),
            "PREVIOUS_FILM": run._dump(film) if film else run.NONE,
            "ISSUES": run._dump(issues) if issues else run.NONE}, out_dir / f"film{attempt}.reply.txt")
        if language.strip().lower().endswith("english"):
            _repeat_english(film)
        issues = [{"line": None, "problem": p, "fix": ""} for p in problems(film, voices)]
        if not issues:
            issues = review(model, film, questions, out_dir / f"film{attempt}-review.reply.txt")
        (out_dir / f"film{attempt}-issues.json").write_text(run._dump(issues), encoding="utf-8")
        print(f"script {attempt}: " + (f"{len(issues)} thing(s) to fix" if issues else "every speaker is clear"))
        if not issues:
            break
    return film, issues


def _report(issues: list[dict]) -> None:
    for i in issues:
        print(f"- {'line ' + str(i['line']) + ': ' if i.get('line') else ''}{i['problem']}" + (f"\n  {i['fix']}" if i.get("fix") else ""))


def main(argv: list[str] | None = None, model: run.Model | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m lsb.film", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    w = sub.add_parser("write", help="draft a film script for a finished run")
    w.add_argument("source", type=Path, help="text file with the source lesson")
    w.add_argument("run_dir", type=Path, help="finished run folder (its latest revision is used)")
    w.add_argument("--place", required=True)
    w.add_argument("--language", default="English")
    w.add_argument("--voice", action="append", required=True, metavar="NAME",
                   help="installed voice, the narrator's first; repeat for more (list them with: say -v '?')")
    w.add_argument("--notes", default="", help="what the teacher says about the place")
    w.add_argument("--out", type=Path, default=None, help="folder for the script (default: RUN_DIR/film)")
    c = sub.add_parser("check", help="check a script that somebody wrote")
    c.add_argument("film", type=Path)
    c.add_argument("--source", type=Path, default=None, help="source lesson, for its [Leave open: ...] marks")
    for p in (w, c):
        p.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
        p.add_argument("--backend", default="claude-code", choices=["claude-code", "muse", "gemini", "api"])
        p.add_argument("--model", default=None)
        p.add_argument("--max-model-steps", type=int, default=1, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        source = args.source.read_text(encoding="utf-8") if args.source else ""
        questions = leave_open.find(source)
        if args.command == "check":
            film = json.loads(args.film.read_text(encoding="utf-8"))
            issues = [{"line": None, "problem": p, "fix": ""} for p in problems(film)]
            if not issues:
                issues = review(model or refine._build_model(args), film, questions)
            _report(issues)
            print(f"{len(issues)} thing(s) to fix" if issues else "every speaker is clear")
            return 1 if issues else 0
        lesson = refine.load_base(args.run_dir, None)[0]
        out = args.out or args.run_dir / "film"
        film, issues = write(model or refine._build_model(args), source, lesson, args.place, args.language,
                             args.voice, args.notes, out)
    except (OSError, ValueError, run.StageError, run.ModelUnavailable) as e:
        print(e, file=sys.stderr)
        return 2
    done, draft = out / "film.json", out / "film-draft.json"
    for old in (done, draft):  # never leave a passed script beside a newer failed one
        old.unlink(missing_ok=True)
    path = draft if issues else done
    path.write_text(run._dump(film) + "\n", encoding="utf-8")
    if issues:
        print(f"still wrong after {ATTEMPTS} tries; draft in {path}")
        _report(issues)
        return 1
    print(f"film script in {path}")
    for r in film.get("record_by_person") or []:
        if isinstance(r, dict):
            print(f"- a person should record line {r.get('scene')}.{r.get('line')}: {r.get('why')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
