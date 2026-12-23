"""Questions marked [Leave open: ...]: reading the marks, telling the stages, holding the critic to a ruling."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from lsb import ask, leave_open, refine, run
from tests.test_run import SOURCE, VALID, FakeModel, critic, decomposed

Q = "Why did the river change course?"
MARKED = replace(SOURCE, text=SOURCE.text + f"\n\n[Leave open: {Q}]\n")
OFF = {"frameworks_excluded": ["evidence_based", "connected_learning", "participatory_budgeting", "stanford_methods"]}


def ruling(status, where="mls_units[0].tasks[0]", verdict="PASS", n=1):
    """A clean review that rules `status` on one open question."""
    held = status == "held"
    return json.dumps({**json.loads(critic(verdict)), "open_questions": [
        {"id": n, "status": status, "where": where, "problem": "" if held else "says 'the flood moved it'",
         "fix": "" if held else "ask it and stop"}]})


class Marks(unittest.TestCase):
    def test_reads_marks_in_order_without_repeats(self):
        text = "a [Leave open: One?] b\n[ leave OPEN :  Two? ]\n[Leave open： Three?]\n[Leave open: One?]"
        self.assertEqual(leave_open.find(text), ["One?", "Two?", "Three?"])

    def test_ordinary_prose_is_not_a_mark(self):
        self.assertEqual(leave_open.find("Leave open the window. [Left open: x] [leave opening: y]"), [])

    def test_unreadable_marks_are_errors(self):
        for bad in ("[Leave open]", "[Leave open: ]", "[Leave open: no end", "[Leave open: two\nlines]",
                    "[Leave open: " + "x" * 301 + "]"):
            with self.subTest(bad=bad[:30]), self.assertRaisesRegex(ValueError, "line 2"):
                leave_open.find("first\n" + bad)

    def test_command_line_stops_on_an_unreadable_mark(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "s.md"
            p.write_text("[Leave open]")
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(run.main([str(p), "--ref", "x", "--dry-run"]), 2)
            self.assertIn("line 1", err.getvalue())

    def test_dry_run_lists_the_questions(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(run.dry_run(MARKED), 0)
        self.assertIn(f"leave open: {Q}", out.getvalue())

    def test_translation_must_keep_every_mark(self):
        self.assertEqual(leave_open.check_translated("[Leave open: ¿Por qué?]", "[Leave open: Why?]"), [])
        self.assertEqual(leave_open.check_translated("x", "y"), [])
        for after in ("Leave this open: why?", "[Leave open: a] [Leave open: b]", "[Leave open"):
            self.assertTrue(leave_open.check_translated("[Leave open: ¿Por qué?]", after), after)


class Requests(unittest.TestCase):
    def test_request_without_questions_is_unchanged(self):
        vals, defs = run.decompose_values(SOURCE), {"MAX_WORDS_PER_STEP": "100"}
        system, user, _ = run.build_request(run.DECOMPOSE, vals, defs)
        self.assertEqual(len(system), 1)
        self.assertNotIn("OPEN_QUESTIONS", user + system[0]["text"])

    def test_questions_bring_the_rules(self):
        system, user, missing = run.build_request(run.DECOMPOSE, run.decompose_values(MARKED),
                                                  {"MAX_WORDS_PER_STEP": "100"}, [Q])
        self.assertEqual(missing, [])
        self.assertTrue(system[1]["text"].startswith("# 06 "))
        self.assertIn(Q, user.split("<OPEN_QUESTIONS>")[1])

    def test_prompt_and_code_agree_on_the_statuses(self):
        text = (run.PROMPTS / run.LEAVE_OPEN).read_text(encoding="utf-8")
        self.assertIn(" | ".join(leave_open.STATUSES), text)
        self.assertIn(leave_open.CHECK, text)


class Settle(unittest.TestCase):
    def settle(self, reply, questions=(Q,)):
        c = json.loads(reply)
        return leave_open.settle(c, list(questions)), c

    def test_held_changes_nothing(self):
        why, c = self.settle(ruling("held"))
        self.assertIsNone(why)
        self.assertEqual(c, json.loads(ruling("held")))

    def test_anything_else_is_a_major_issue_and_blocks_a_pass(self):
        for status in ("hinted", "answered", "missing"):
            with self.subTest(status=status):
                why, c = self.settle(ruling(status))
                self.assertIsNone(why)
                self.assertEqual(c["verdict"], "REVISE")
                [i] = run._issues(c)
                self.assertEqual((i["check"], i["severity"], i["where"]), ("G18", "major", "mls_units[0].tasks[0]"))
                self.assertIn("the flood moved it", i["problem"])

    def test_reject_stays_reject(self):
        self.assertEqual(self.settle(ruling("hinted", verdict="REJECT"))[1]["verdict"], "REJECT")

    def test_a_place_no_repair_could_find_points_at_the_first_unit(self):
        [i] = run._issues(self.settle(ruling("hinted", where="macro_objective"))[1])
        self.assertEqual(i["where"], "mls_units[0]")
        self.assertIn("macro_objective", i["problem"])

    def test_a_skipped_question_makes_the_review_unusable(self):
        for reply in (critic("PASS"), ruling("fine"), ruling("held", n=2)):
            self.assertIn("1", self.settle(reply)[0])
        self.assertIn("2", self.settle(ruling("held"), (Q, "Another?"))[0])


class Runs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "run"

    def go(self, model, src=MARKED, answers=None, **kw):
        path = Path(self.tmp.name) / "answers.json"
        path.write_text(json.dumps({**OFF, **(answers or {})}))
        return run.run_pipeline(src, model, self.out, prompter=ask.FilePrompter(path), **kw)

    def summary(self):
        return json.loads((self.out / "summary.json").read_text())

    def test_held_passes_and_is_recorded(self):
        m = FakeModel([decomposed(VALID)], [ruling("held")])
        self.assertEqual(self.go(m).status, "pass")
        self.assertEqual(self.summary()["open_questions"], [Q])
        self.assertTrue(all("<OPEN_QUESTIONS>" in user for _, user in m.calls))

    def test_a_hint_goes_back_to_decompose_even_when_the_critic_says_pass(self):
        m = FakeModel([decomposed(VALID)] * 2, [ruling("hinted"), ruling("held")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 2))
        self.assertIn("the flood moved it", m.calls[2][1].split("<CRITIC_FEEDBACK>")[1])

    def test_a_hint_that_stays_never_passes(self):
        m = FakeModel([decomposed(VALID)] * 3, [ruling("hinted")] * 3)
        self.assertEqual(self.go(m).status, "revise_exhausted")
        self.assertFalse((self.out / "cards.txt").exists())

    def test_a_review_without_a_ruling_is_asked_again_once(self):
        r = self.go(FakeModel([decomposed(VALID)], [critic("PASS"), ruling("held")]))
        self.assertEqual((r.status, len(r.usage)), ("pass", 3))
        r = self.go(FakeModel([decomposed(VALID)], [critic("PASS")] * 2))
        self.assertEqual(r.status, "error")

    def test_a_translated_source_must_carry_the_mark(self):
        m = FakeModel([decomposed(VALID)], [ruling("held")],
                      intake=[json.dumps({"source_text": "English, no mark"}),
                              json.dumps({"source_text": f"English\n[Leave open: {Q}]"})])
        r = self.go(m, source_language="Spanish")
        self.assertEqual((r.status, r.open_questions), ("pass", [Q]))
        self.assertNotIn("<OPEN_QUESTIONS>", m.calls[0][1])

    def localize(self, src, critics):
        """A like-for-like relocalize run that swaps one phrase."""
        old, new = "measuring local rainfall", "measuring the flood that moved the river"
        replies = {"# 55 ": {"locale_log": [{"original": "a gauge", "generic": old, "category": "object"}]},
                   "# 56 ": {"proposals": [{"id": 0, "proposed": new, "reason": "r"}]}}

        class Model(FakeModel):
            def complete(self, system, user):
                for head, reply in replies.items():
                    if system[0]["text"].startswith(head):
                        return json.dumps(reply), {"model": "fake"}
                return super().complete(system, user)

        m = Model([decomposed(VALID), run.ModelUnavailable("offline")], critics)
        r = self.go(m, src, {"locale_mode": "relocalize", "locale_0": new}, locale="Kerala")
        return r, m, new

    def test_like_for_like_wording_is_reviewed_when_a_question_is_open(self):
        r, _, new = self.localize(MARKED, [ruling("held"), ruling("hinted")])
        self.assertEqual((r.status, r.sequence), ("pass", VALID))
        self.assertNotIn(new, (self.out / "sequence.json").read_text())
        r, _, new = self.localize(MARKED, [ruling("held"), ruling("held")])
        self.assertIn(new, (self.out / "sequence.json").read_text())

    def test_like_for_like_wording_is_not_reviewed_otherwise(self):
        r, m, new = self.localize(SOURCE, [critic("PASS")])
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic"])
        self.assertIn(new, (self.out / "sequence.json").read_text())


class Refine(unittest.TestCase):
    def test_an_open_question_stays_in_scope_on_steps_the_edit_did_not_touch(self):
        c = json.loads(ruling("missing", where="mls_units[0]"))
        leave_open.settle(c, [Q])
        kept, aside = refine.scope_issues(run._issues(c), VALID, [], [], [])
        self.assertEqual((len(kept), aside), (1, []))


if __name__ == "__main__":
    unittest.main()
