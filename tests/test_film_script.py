"""lsb.film: a cartoon's viewer must be able to tell who is speaking."""
import contextlib
import copy
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from lsb import film, run

ROOT = Path(__file__).resolve().parents[1]
RENDERER = (ROOT / "scripts/film/render_film.swift").read_text(encoding="utf-8")
PROMPT = (ROOT / "prompts/70-film-script.md").read_text(encoding="utf-8")
QUESTION = "Why did she leave?"


def script(*lines, **over):
    """A one-scene film with a mother and a son on screen."""
    look = {"skin": "#8d5a3b", "hair": "#1c1817", "style": "short", "top": "#d9822b", "legs": "#34495e"}
    made_up = "This is a made-up story."
    return {"title": "T", "title_en": "T", "badge": "Animated", "intro": made_up, "intro_en": made_up, "outro": "O", "outro_en": "O",
            "voices": {"n": "V", "m": "V", "k": "V"}, "pitch": {"m": 0.9, "k": 0.7},
            "cast": {"m": {**look, "name": "Amma", "name_en": "Mother"}, "k": {**look, "name": "Ravi", "name_en": "Ravi"}},
            "scenes": [{"bg": {"kind": "room"}, "props": [], "lines": [dict(zip(("t", "v"), ln)) for ln in lines],
                        "actors": [{"who": "k", "x": [400], "pose": "sit"}, {"who": "m", "x": [700], "pose": "stand"}]}], **over}


def reply(*could, questions=("held",), problems=()):
    return {"lines": [{"id": f"0.{j}", "speaker": c[0], "could_be": list(c)} for j, c in enumerate(could)], "problems": list(problems),
            "open_questions": [{"id": n, "status": s, "problem": "p", "fix": "f"} for n, s in enumerate(questions, 1)]}


class Fake:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def complete(self, system, user):
        self.asked.append((system[0]["text"], user))
        return json.dumps(self.replies.pop(0)), {}


class CodeChecks(unittest.TestCase):
    GOOD = script(("It rained.",), ("I waited all night.", "m"))

    def test_a_good_script_passes(self):
        self.assertEqual(film.problems(self.GOOD, ["V"]), [])

    def test_each_fault_is_found(self):
        def broken(edit):
            f = copy.deepcopy(self.GOOD)
            edit(f)
            return " | ".join(film.problems(f, ["V"]))
        for want, edit in (
                ("'m' and 'n' sound the same", lambda f: f["pitch"].pop("m")),
                ("speaks but is not on screen", lambda f: f["scenes"][0]["actors"].pop()),
                ("no name and name_en", lambda f: f["cast"]["m"].pop("name")),
                ("'n' is the narrator", lambda f: f["scenes"][0]["lines"][1].update(v="n")),
                ("has no voice", lambda f: f["voices"].pop("m")),
                ("is not one of: V", lambda f: f["voices"].update(k="Other")),
                ("made-up story", lambda f: f.update(intro_en="Hello")),
                ("unknown type: dragon", lambda f: f["scenes"][0]["props"].append({"type": "dragon", "x": 1})),
                ("unknown pose", lambda f: f["scenes"][0]["actors"][0].update(pose="fly")),
                ("on top of each other", lambda f: f["scenes"][0]["actors"][0].update(x=[690])),
                ("must be a number", lambda f: f["pitch"].update(m=0)),
                ("longer than", lambda f: f["scenes"][0]["lines"][0].update(t="x" * 200))):
            with self.subTest(want=want):
                self.assertIn(want, broken(edit))

    def test_nonsense_is_a_problem_not_a_crash(self):
        for bad in (None, [], {}, {"scenes": [None], "cast": {"a": None}, "voices": {"n": "V"}},
                    {**self.GOOD, "scenes": [{"bg": None, "props": None, "actors": [None], "lines": [None]}]}):
            self.assertTrue(film.problems(bad))


class BlindReview(unittest.TestCase):
    RUN_ON = script(("He promised to stop, and he meant it.",), ("I said, not my son.", "m"))

    def test_the_reviewer_is_not_told_who_speaks(self):
        seen = film.blind(self.RUN_ON)
        self.assertEqual(seen[0]["lines"][1], {"id": "0.1", "text": "I said, not my son."})
        self.assertEqual({p["name"] for p in seen[0]["on_screen"]}, {"Mother", "Ravi"})

    def test_a_narrator_running_into_a_character_is_caught(self):
        issues = film.settle(self.RUN_ON, reply(("narrator", "m"), ("m",)), [])
        self.assertEqual([i["line"] for i in issues], ["0.1"])
        self.assertIn("the narrator says line 0.0 and Mother says this one", issues[0]["problem"])

    def test_clear_turns_pass(self):
        self.assertEqual(film.settle(self.RUN_ON, reply(("narrator",), ("m",)), []), [])

    def test_one_speaker_for_the_whole_moment_passes(self):
        whole = script(("He promised to stop, and he meant it.", "m"), ("I said, not my son.", "m"))
        self.assertEqual(film.settle(whole, reply(("narrator", "m"), ("m",)), []), [])

    def test_a_line_its_speaker_could_not_say_is_caught(self):
        self.assertIn("would take it as Ravi", film.settle(self.RUN_ON, reply(("narrator",), ("k",)), [])[0]["problem"])

    def test_safety_problems_and_open_questions_count(self):
        clear = (("narrator",), ("m",))
        self.assertEqual(len(film.settle(self.RUN_ON, reply(*clear, problems=[{"line": "0.0", "problem": "a price", "fix": ""}]), [])), 1)
        self.assertEqual(film.settle(self.RUN_ON, reply(*clear), [QUESTION]), [])
        self.assertIn("is hinted", film.settle(self.RUN_ON, reply(*clear, questions=("hinted",)), [QUESTION])[0]["problem"])

    def test_a_review_that_skips_something_is_asked_again_then_refused(self):
        short, full = reply(("narrator",)), reply(("narrator",), ("m",))
        self.assertEqual(film.review(Fake(short, full), self.RUN_ON, []), [])
        with self.assertRaises(run.StageError):
            film.review(Fake(short, short), self.RUN_ON, [])
        with self.assertRaises(run.StageError):
            film.settle(self.RUN_ON, {**full, "open_questions": []}, [QUESTION])


class Command(unittest.TestCase):
    CLEAR = reply(("narrator",), ("m",))
    BLUR = reply(("narrator", "m"), ("m",))

    def go(self, model):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as said:
            d = Path(tmp)
            (d / "sequence.json").write_text('{"mls_units": []}')
            (d / "source.md").write_text(f"Lesson.\n[Leave open: {QUESTION}]\n")
            code = film.main(["write", str(d / "source.md"), str(d), "--place", "P", "--voice", "V"], model=model)
            return code, sorted(p.name for p in (d / "film").glob("film*.json") if "issues" not in p.name), said.getvalue()

    def test_a_blurred_script_goes_back_with_the_reason(self):
        model = Fake(BlindReview.RUN_ON, self.BLUR, CodeChecks.GOOD, self.CLEAR)
        code, files, _ = self.go(model)
        self.assertEqual((code, files), (0, ["film.json"]))
        self.assertIn("could be saying both", model.asked[2][1])
        self.assertIn(QUESTION, model.asked[0][1])

    def test_a_script_that_never_gets_clear_is_only_a_draft(self):
        code, files, said = self.go(Fake(*[BlindReview.RUN_ON, self.BLUR] * film.ATTEMPTS))
        self.assertEqual((code, files), (1, ["film-draft.json"]))
        self.assertIn("still wrong", said)

    def test_code_faults_go_back_without_a_review(self):
        silent = script(("It rained.",), ("I waited.", "m"), pitch={})
        self.assertEqual(self.go(Fake(silent, CodeChecks.GOOD, self.CLEAR))[0], 0)

    def test_an_english_script_needs_no_english_copies(self):
        bare = copy.deepcopy(CodeChecks.GOOD)
        for part, key in ((bare, "title_en"), (bare, "intro_en"), (bare, "outro_en"), (bare["cast"]["m"], "name_en")):
            del part[key]
        self.assertEqual(self.go(Fake(bare, self.CLEAR))[0], 0)

    def test_check_reads_anyones_script(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            f = Path(tmp) / "f.json"
            f.write_text(json.dumps(BlindReview.RUN_ON))
            self.assertEqual(film.main(["check", str(f)], model=Fake(self.BLUR)), 1)
            self.assertEqual(film.main(["check", str(f)], model=Fake(self.CLEAR)), 0)


class PromptMatchesTheProgram(unittest.TestCase):
    def test_props_are_the_ones_the_renderer_draws(self):
        cases = re.findall(r'^    case ((?:"[a-z]+"(?:, )?)+):', RENDERER.split("func prop(")[1].split("// ---")[0], re.M)
        self.assertEqual(set(film.PROPS), set(re.findall(r'"([a-z]+)"', " ".join(cases))))

    def test_the_prompt_lists_everything_the_code_accepts(self):
        for names in (film.BACKDROPS, film.PROPS, film.POSES, film.FACES, film.STYLES):
            for name in names:
                with self.subTest(name=name):
                    self.assertIn(f"`{name}`", PROMPT)
        for name in {*film.POSES, *film.BACKDROPS, *film.STYLES} - {"stand", "sit", "houses", "short", "hold", "slump"}:
            with self.subTest(drawn=name):
                self.assertIn(f'"{name}"', RENDERER)

    def test_the_pitch_step_is_the_same_in_both(self):
        self.assertIn(f"let minPitchStep = {film.MIN_PITCH_STEP}", RENDERER)

    def test_the_prompts_example_has_the_shape_the_code_wants(self):
        example = json.loads(re.findall(r"```json\n(.*?)```", PROMPT, re.S)[-1])
        self.assertEqual([p for p in film.problems(example) if "'b'" not in p and "actor" not in p], [])


if __name__ == "__main__":
    unittest.main()
