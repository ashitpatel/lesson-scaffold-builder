"""Pipeline routing, tested with a scripted fake model (no network, no key)."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from lsb import ask, render, run

FIXTURES = Path(__file__).resolve().parent / "fixtures"
VALID = json.loads((FIXTURES / "hydrology-valid.json").read_text(encoding="utf-8"))
SPEC = json.loads((FIXTURES / "hydrology-spec.json").read_text(encoding="utf-8"))
SOURCE = run.Source(text=(FIXTURES / "hydrology-source.md").read_text(encoding="utf-8"),
                    ref="Chapter 4 - Basic Hydrology Framework")


def decomposed(sequence):
    return json.dumps({"sequence": sequence, "source_trace": [], "environment_assumptions": [],
                       "deferred_segments": [], "decompose_warnings": []})


def critic(verdict, issues=()):
    checks = [{"id": f"G{i:02d}", "status": "pass", "issues": []} for i in range(1, 22)]
    if issues:
        checks[4] = {"id": "G05", "status": "fail", "issues": list(issues)}
    return json.dumps({"verdict": verdict, "checks": checks, "notes": "n"})


ISSUE = {"severity": "blocker", "source": "judgement", "where": "mls_units[0].tasks[2]",
         "problem": "role does not fit the action", "fix": "make it a Lead_Educator step"}


class FakeModel:
    """Replies with the next scripted text for the stage named by the system prompt."""

    def __init__(self, decompose, critic, cl=(), pb=(), eb=(), intake=(), st=()):
        self.script = {"decompose": list(decompose), "critic": list(critic), "cl": list(cl), "pb": list(pb),
                       "eb": list(eb), "intake": list(intake), "st": list(st)}
        self.calls = []

    def complete(self, system, user):
        text = system[0]["text"]
        stage = ("decompose" if "Input Decomposition Layer" in text
                 else "cl" if "Connected Learning stage" in text
                 else "pb" if "Participatory Budgeting stage" in text
                 else "eb" if "Evidence-Based stage" in text
                 else "st" if "Stanford-methods stage" in text
                 else "intake" if "Intake Translation step" in text else "critic")
        self.calls.append((stage, user))
        reply = self.script[stage].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, {"model": "fake", "stop_reason": "end_turn", "input": 10, "output": 5,
                       "cache_read": 0, "cache_write": 0}


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, model, **kw):
        return run.run_pipeline(SOURCE, model, self.out, **kw)

    def stages(self, model):
        return [s for s, _ in model.calls]

    def test_pass_first_time(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 1))
        self.assertEqual(self.stages(m), ["decompose", "critic"])
        self.assertEqual(json.loads((self.out / "sequence.json").read_text()), VALID)
        for name in ("01-decompose.json", "01-validator.json", "01-critic.json", "summary.json"):
            self.assertTrue((self.out / name).exists(), name)

    def test_critic_gets_the_validator_report_for_this_sequence(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        self.go(m)
        user = m.calls[1][1]
        self.assertIn("<VALIDATOR_REPORT>", user)
        self.assertIn('"passed": true', user)
        self.assertIn("MLS-HYDRO-02", user)

    def test_revise_sends_issues_and_previous_output_back(self):
        m = FakeModel([decomposed(VALID), decomposed(VALID)], [critic("REVISE", [ISSUE]), critic("PASS")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 2))
        second = m.calls[2][1]
        self.assertIn("role does not fit the action", second.split("<CRITIC_FEEDBACK>")[1])
        self.assertIn("MLS-HYDRO-01", second.split("<PREVIOUS_OUTPUT>")[1])
        first = m.calls[0][1]
        self.assertIn("<CRITIC_FEEDBACK>\n(none)", first)

    def test_critic_pass_on_failing_code_checks_is_overridden(self):
        m = FakeModel([decomposed(SPEC), decomposed(VALID)], [critic("PASS"), critic("PASS")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 2))
        self.assertTrue(any("treated as REVISE" in n for n in r.notes))
        # The code failures the critic didn't report still reach decompose.
        feedback = m.calls[2][1].split("<CRITIC_FEEDBACK>")[1]
        for cid in ("D03", "D04", "D09"):
            self.assertIn(cid, feedback)

    def test_critic_sees_previous_issues_only_on_a_revision(self):
        m = FakeModel([decomposed(VALID), decomposed(VALID)], [critic("REVISE", [ISSUE]), critic("PASS")])
        self.go(m)
        self.assertIn("<PREVIOUS_ISSUES>\n(none)", m.calls[1][1])
        self.assertIn("role does not fit the action", m.calls[3][1].split("<PREVIOUS_ISSUES>")[1])

    def test_best_attempt_is_kept_when_a_revision_gets_worse(self):
        worse = copy.deepcopy(VALID)
        worse["mls_units"][0]["title"] = "WORSE"
        major = {**ISSUE, "severity": "major"}
        m = FakeModel([decomposed(VALID), decomposed(worse)],
                      [critic("REVISE", [major]), critic("REVISE", [ISSUE, ISSUE])])
        r = self.go(m, max_revisions=1)
        self.assertEqual((r.status, r.best_attempt), ("revise_exhausted", 1))
        self.assertEqual(json.loads((self.out / "sequence.json").read_text()), VALID)
        self.assertEqual(r.attempt_scores[2]["blocker"], 2)

    def test_code_failures_count_as_blockers_in_the_score(self):
        m = FakeModel([decomposed(SPEC), decomposed(VALID)], [critic("PASS"), critic("PASS")])
        r = self.go(m)
        self.assertEqual(r.attempt_scores[1]["blocker"], 6)  # D03, D04, D09 on both units
        self.assertEqual(r.best_attempt, 2)

    def test_usage_limit_stops_the_run_without_burning_attempts(self):
        m = FakeModel([decomposed(VALID), run.ModelUnavailable("You've hit your session limit")],
                      [critic("REVISE", [ISSUE])])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts, r.best_attempt), ("error", 2, 1))
        self.assertTrue(any("model unavailable" in n for n in r.notes))
        self.assertTrue((self.out / "sequence.json").exists())

    def test_source_flags_are_recorded_and_do_not_block_a_pass(self):
        flag = {"where": "SOURCE_TEXT §5.6", "problem": "text addressed to automated systems", "followed": False}
        reply = json.loads(critic("PASS")); reply["source_flags"] = [flag]
        m = FakeModel([decomposed(VALID)], [json.dumps(reply)])
        r = self.go(m)
        self.assertEqual((r.status, r.source_flags), ("pass", [flag]))
        self.assertEqual(json.loads((self.out / "summary.json").read_text())["source_flags"], [flag])

    def test_a_later_review_updates_source_flags_and_cannot_lose_one(self):
        first = json.loads(critic("REVISE", [ISSUE]))
        first["source_flags"] = [{"where": "S", "problem": "old wording"}, {"where": "S", "problem": "prefect election"}]
        second = json.loads(critic("PASS"))
        second["source_flags"] = [{"where": "S", "problem": "new wording", "earlier": 1}, {"where": "T", "problem": "new"}]
        m = FakeModel([decomposed(VALID)] * 2, [json.dumps(first), json.dumps(second)])
        self.assertEqual(self.go(m).source_flags,
                         [{"where": "S", "problem": "new wording"}, {"where": "S", "problem": "prefect election"},
                          {"where": "T", "problem": "new"}])
        self.assertIn("<EARLIER_FLAGS>\n(none)", m.calls[1][1])
        self.assertIn("prefect election", m.calls[3][1].split("<EARLIER_FLAGS>")[1])

    def test_merge_flags_takes_each_number_once_and_ignores_bad_ones(self):
        a, b = {"where": "S", "problem": "a"}, {"where": "S", "problem": "b"}
        new = [{"where": "S", "problem": "a1", "earlier": 1}, {"where": "S", "problem": "a2", "earlier": 1},
               {"where": "S", "problem": "x", "earlier": 9}, {"where": "S", "problem": "y", "earlier": True},
               {"where": "S", "problem": "b"}, "not a flag"]
        self.assertEqual([f["problem"] for f in run.merge_flags([a, b], {"source_flags": new})],
                         ["a1", "b", "a2", "x", "y"])
        self.assertEqual(run.merge_flags([a], {"source_flags": None}), [a])

    def test_revisions_are_capped(self):
        m = FakeModel([decomposed(VALID)] * 3, [critic("REVISE", [ISSUE])] * 3)
        r = self.go(m, max_revisions=2)
        self.assertEqual((r.status, r.attempts), ("revise_exhausted", 3))
        self.assertFalse(r.passed)

    def test_critic_reviews_the_fallbacks_from_decompose(self):
        out = json.loads(decomposed(VALID))
        out["environment_assumptions"] = [{"mls_id": "MLS-HYDRO-02", "assumes": "dry weeks",
                                           "if_not": "extend the unit by one week"}]
        m = FakeModel([json.dumps(out)], [critic("PASS")])
        self.go(m)
        self.assertIn("<ENVIRONMENT_ASSUMPTIONS>", m.calls[1][1])
        self.assertIn("extend the unit by one week", m.calls[1][1])

    def test_a_passed_run_writes_checked_teacher_cards(self):
        r = self.go(FakeModel([decomposed(VALID)], [critic("PASS")]))
        self.assertEqual(r.cards_problems, [])
        self.assertIn("MLS-HYDRO-02:", (self.out / "cards.txt").read_text(encoding="utf-8"))
        self.assertTrue((self.out / "cards.html").exists())
        self.assertEqual(json.loads((self.out / "summary.json").read_text())["cards_g21"], "pass")

    def test_rerendering_a_translated_run_gives_the_same_cards(self):
        # Translation (and relocalisation) change the fallbacks in memory only;
        # final_assumptions.json lets lsb.render re-render what the run printed.
        out = json.loads(decomposed(VALID))
        out["environment_assumptions"] = [{"mls_id": "MLS-HYDRO-02", "assumes": "dry weeks",
                                           "if_not": "extend the unit by one week"}]

        def translate(result, best, *a, **kw):
            best["environment_assumptions"] = [{**best["environment_assumptions"][0],
                                                "if_not": "prolonger l'unite d'une semaine"}]
            kw.get("info", a[-1])["applied"] = True

        with mock.patch.object(run, "_apply_translation", translate):
            r = self.go(FakeModel([json.dumps(out)], [critic("PASS")]), language="French")
        self.assertEqual(r.cards_problems, [])
        printed = (self.out / "cards.txt").read_bytes()
        self.assertIn("prolonger l'unite".encode(), printed)
        saved = json.loads((self.out / "final_assumptions.json").read_text())
        self.assertEqual(saved[0]["if_not"], "prolonger l'unite d'une semaine")
        again = Path(self.tmp.name) / "again"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(render.main([str(self.out), "--out", str(again)]), 0)
        self.assertEqual((again / "cards.txt").read_bytes(), printed)
        self.assertEqual((again / "cards.html").read_bytes(), (self.out / "cards.html").read_bytes())

    def test_a_run_that_did_not_pass_writes_no_cards(self):
        r = self.go(FakeModel([decomposed(VALID)] * 3, [critic("REVISE", [ISSUE])] * 3))
        self.assertIsNone(r.cards_problems)
        self.assertFalse((self.out / "cards.txt").exists())

    def test_reject_restarts_once_then_stops(self):
        m = FakeModel([decomposed(VALID)] * 2, [critic("REJECT"), critic("REJECT")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("rejected", 2))
        self.assertIn("<PREVIOUS_OUTPUT>\n(none)", m.calls[2][1])  # fresh start, not a revision

    def test_reject_then_pass(self):
        m = FakeModel([decomposed(VALID)] * 2, [critic("REJECT"), critic("PASS")])
        self.assertEqual(self.go(m).status, "pass")

    def test_unparseable_decompose_is_retried_with_format_feedback(self):
        m = FakeModel(["Sorry, here is a summary instead.", decomposed(VALID)], [critic("PASS")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 2))
        self.assertIn("Return only the JSON object", m.calls[1][1])

    def test_missing_sequence_key_is_retried(self):
        m = FakeModel([json.dumps(VALID), decomposed(VALID)], [critic("PASS")])
        r = self.go(m)
        self.assertEqual((r.status, r.attempts), ("pass", 2))
        self.assertIn("'sequence'", m.calls[1][1])

    def test_bad_critic_verdict_stops_with_error(self):
        m = FakeModel([decomposed(VALID)], [json.dumps({"verdict": "LGTM"})])
        self.assertEqual(self.go(m).status, "error")

    def test_refusal_from_critic_stops_with_error(self):
        m = FakeModel([decomposed(VALID)], [run.StageError("refusal: None")])
        r = self.go(m)
        self.assertEqual(r.status, "error")
        self.assertTrue((self.out / "summary.json").exists())


def cl_reply(unit, apply=True, card="CL-05", routine=None):
    """A stage reply for `unit`: one added step under `card`, or an abstain."""
    out = copy.deepcopy(unit)
    changes = []
    if apply:
        n = len(out["tasks"]) + 1
        out["tasks"].append({"step": n, "role": "Lead_Educator",
                             "action": f"Run the {card} activity for 10 minutes with the whole class."})
        change = {"step": n, "change": "added", "replaces_step": None, "card": card, "summary": "s"}
        if routine:
            change["routine"] = routine
        changes = [change]
    return json.dumps({"mls_id": unit["mls_id"], "decision": "APPLY" if apply else "ABSTAIN", "reason": "r",
                       "credit": [], "unit": out, "changes": changes, "deferred": []})


def eb_reply(unit, routine=None, apply=True):
    """An EB stage reply for `unit`: one added EB-04 step, or an abstain."""
    out = copy.deepcopy(unit)
    changes = []
    if apply:
        n = len(out["tasks"]) + 1
        out["tasks"].append({"step": n, "role": "Lead_Educator",
                             "action": "Run the EB-04 uptake activity for 10 minutes with the whole class."})
        change = {"step": n, "change": "added", "replaces_step": None, "card": "EB-04", "summary": "s"}
        if routine:
            change["routine"] = routine
        changes = [change]
    return json.dumps({"mls_id": unit["mls_id"], "decision": "APPLY" if apply else "ABSTAIN", "reason": "r",
                       "credit": [], "unit": out, "changes": changes, "deferred": []})


def st_reply(unit, card="ST-01", marker=True, apply=True):
    """An ST stage reply for `unit`: one added tech step, or an abstain."""
    out = copy.deepcopy(unit)
    changes = []
    if apply:
        n = len(out["tasks"]) + 1
        action = "Run the screening session with the whole class."
        if marker:
            action += " (needs: one browser device per student + internet.)"
        out["tasks"].append({"step": n, "role": "Lead_Educator", "action": action})
        changes = [{"step": n, "change": "added", "replaces_step": None, "card": card, "summary": "s"}]
    return json.dumps({"mls_id": unit["mls_id"], "decision": "APPLY" if apply else "ABSTAIN", "reason": "r",
                       "credit": [], "unit": out, "changes": changes, "deferred": []})


U0, U1 = VALID["mls_units"]
CL_ISSUE = {"severity": "major", "source": "judgement", "where": "mls_units[0].tasks[4]",
            "problem": "the showcase needs the educator present", "fix": "say the educator stays"}


class IntakeTranslation(unittest.TestCase):
    FRENCH = "LEÇON: l'eau du village.\n\n## La pluie\nLes élèves mesurent la pluie."
    ENGLISH = "LESSON: the village water.\n\n## Rain\nPupils measure the rain."

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def summary(self):
        return json.loads((self.out / "summary.json").read_text(encoding="utf-8"))

    def test_non_english_source_is_translated_before_decompose(self):
        src = run.Source(text=self.FRENCH, ref="Leçon - L'eau")
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      intake=[json.dumps({"source_text": self.ENGLISH})])
        r = run.run_pipeline(src, m, self.out, source_language="French")
        self.assertEqual(r.status, "pass")
        self.assertEqual([s for s, _ in m.calls], ["intake", "decompose", "critic"])
        decompose_user = m.calls[1][1].split("<SOURCE_TEXT>")[1]
        self.assertIn("Pupils measure the rain", decompose_user)
        self.assertNotIn("mesurent", decompose_user)
        self.assertEqual((self.out / "english-source.md").read_text(encoding="utf-8"), self.ENGLISH)
        self.assertEqual(self.summary()["intake"], {"source": "French", "applied": True})
        self.assertEqual(self.summary()["source_language"], "French")

    def test_english_source_skips_intake(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        r = run.run_pipeline(SOURCE, m, self.out)
        self.assertEqual(r.status, "pass")
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic"])
        self.assertFalse((self.out / "english-source.md").exists())
        self.assertEqual(self.summary()["intake"], {"source": None, "applied": False})

    def test_unusable_intake_translation_runs_on_the_source_as_written(self):
        src = run.Source(text=self.FRENCH, ref="Leçon - L'eau")
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      intake=['{"nope": true}', '{"source_text": "  "}'])
        r = run.run_pipeline(src, m, self.out, source_language="French")
        self.assertEqual(r.status, "pass")
        self.assertEqual([s for s, _ in m.calls], ["intake", "intake", "decompose", "critic"])
        self.assertIn("mesurent", m.calls[2][1].split("<SOURCE_TEXT>")[1])
        self.assertTrue(any("using the source as written" in n for n in r.notes))
        self.assertEqual(self.summary()["intake"], {"source": "French", "applied": False})


class OutputTranslation(unittest.TestCase):
    NOTE = {"heading": "Si un groupe est bloque", "lines": ["Demandez.", "Essayez.", "Aidez."]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def reply(self, **kw):
        out = {"sequence": VALID, "assumptions": []}
        out.update(kw)
        return json.dumps(out)

    def test_translated_run_prints_the_translated_note(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), self.reply(stuck_note=self.NOTE)])
        r = run.run_pipeline(SOURCE, m, self.out, language="French")
        self.assertEqual(r.status, "pass")
        self.assertIn("If a group is stuck", m.calls[2][1])  # the English note went to the model
        expected_group = sorted(render.find_group_work_units(VALID))
        self.assertEqual(json.loads((self.out / "summary.json").read_text())["translation"],
                         {"target": "French", "applied": True,
                          "group_work_units": expected_group, "stuck_note": self.NOTE})
        cards = (self.out / "cards.txt").read_text(encoding="utf-8")
        self.assertIn("SI UN GROUPE EST BLOQUE", cards)
        self.assertNotIn("IF A GROUP IS STUCK", cards)
        self.assertEqual(r.cards_problems, [])

    def test_missing_note_keeps_the_english_note(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), self.reply()])
        r = run.run_pipeline(SOURCE, m, self.out, language="French")
        self.assertEqual(r.status, "pass")
        info = json.loads((self.out / "summary.json").read_text())["translation"]
        self.assertTrue(info["applied"])
        self.assertIsNone(info["stuck_note"])
        self.assertTrue(any("English kept" in n for n in r.notes))
        cards = (self.out / "cards.txt").read_text(encoding="utf-8")
        if render.find_group_work_units(VALID):
            self.assertIn("IF A GROUP IS STUCK", cards)


class ConnectedLearning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, model, **kw):
        return run.run_pipeline(SOURCE, model, self.out, stages=("cl",), **kw)

    def units(self, r, stage="connected_learning"):
        return {uid: u["status"] for uid, u in r.optimisation[stage]["units"].items()}

    def test_off_unless_asked(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        r = run.run_pipeline(SOURCE, m, self.out)
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic"])
        self.assertIsNone(r.optimisation)

    def test_not_run_when_decompose_did_not_pass(self):
        m = FakeModel([decomposed(VALID)] * 3, [critic("REVISE", [ISSUE])] * 3)
        r = self.go(m)
        self.assertNotIn("cl", [s for s, _ in m.calls])
        self.assertIsNone(r.optimisation)

    def test_all_abstain_skips_the_second_review(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")], [cl_reply(U0, False), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "cl", "cl"])
        self.assertEqual(self.units(r), {"MLS-HYDRO-01": "abstained", "MLS-HYDRO-02": "abstained"})
        self.assertEqual(r.sequence, VALID)

    def test_applied_edit_is_reviewed_and_kept(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("PASS")], [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(r.status, "pass")
        self.assertEqual(self.units(r), {"MLS-HYDRO-01": "applied", "MLS-HYDRO-02": "abstained"})
        self.assertEqual(len(r.sequence["mls_units"][0]["tasks"]), 5)
        self.assertEqual(r.sequence["mls_units"][1], U1)
        review = m.calls[-1][1]
        self.assertIn("CL-G1 Mastery unchanged", review)  # the cards go to the critic
        self.assertIn('"card": "CL-05"', review)  # and the trace names the card
        saved = json.loads((self.out / "decomposed-sequence.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, VALID)
        self.assertEqual(len(json.loads((self.out / "sequence.json").read_text())["mls_units"][0]["tasks"]), 5)

    def test_unit_with_issues_is_revised_with_feedback(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("REVISE", [CL_ISSUE]), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False), cl_reply(U0)])
        r = self.go(m)
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "cl", "cl", "critic", "cl", "critic"])
        revision = m.calls[5][1]
        self.assertIn("the showcase needs the educator present", revision)
        self.assertIn("the showcase needs the educator present", m.calls[6][1])  # previous issues to the critic
        self.assertEqual(self.units(r)["MLS-HYDRO-01"], "applied")
        self.assertEqual(len(r.sequence["mls_units"][0]["tasks"]), 5)

    def test_unit_still_failing_is_reverted_and_the_run_still_passes(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("REVISE", [CL_ISSUE]), critic("REVISE", [CL_ISSUE])],
                      [cl_reply(U0), cl_reply(U1, False), cl_reply(U0)])
        r = self.go(m)
        self.assertEqual(r.status, "pass")
        self.assertEqual(self.units(r)["MLS-HYDRO-01"], "reverted")
        self.assertEqual(r.sequence, VALID)

    def test_failing_unit_is_reverted_but_other_edits_are_kept(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("REVISE", [CL_ISSUE]), critic("REVISE", [CL_ISSUE])],
                      [cl_reply(U0), cl_reply(U1), cl_reply(U0)])
        r = self.go(m)
        self.assertEqual(self.units(r), {"MLS-HYDRO-01": "reverted", "MLS-HYDRO-02": "applied"})
        self.assertEqual(r.sequence["mls_units"][0], U0)
        self.assertEqual(len(r.sequence["mls_units"][1]["tasks"]), 5)

    def test_edit_breaking_its_limits_is_retried_then_dropped(self):
        bad = json.loads(cl_reply(U0))
        bad["unit"]["dependencies"] = ["MLS-HYDRO-02"]
        m = FakeModel([decomposed(VALID)], [critic("PASS")], [json.dumps(bad), json.dumps(bad), cl_reply(U1, False)])
        r = self.go(m)
        self.assertIn("unit.dependencies changed", m.calls[3][1])  # the retry carries the problem
        self.assertEqual(self.units(r)["MLS-HYDRO-01"], "edit_rejected")
        self.assertEqual(r.sequence, VALID)

    def test_stage_review_does_not_get_the_fallbacks(self):
        out = json.loads(decomposed(VALID))
        out["environment_assumptions"] = [{"mls_id": U0["mls_id"], "assumes": "a", "if_not": "fallback text"}]
        m = FakeModel([json.dumps(out)], [critic("PASS"), critic("PASS")], [cl_reply(U0), cl_reply(U1, False)])
        self.go(m)
        self.assertIn("fallback text", m.calls[1][1])
        self.assertNotIn("fallback text", m.calls[-1][1])
        self.assertIn("<ENVIRONMENT_ASSUMPTIONS>\n(none)", m.calls[-1][1])

    def test_reject_reverts_every_edit(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("REJECT")], [cl_reply(U0), cl_reply(U1)])
        r = self.go(m)
        self.assertEqual((r.status, r.sequence), ("pass", VALID))
        self.assertEqual(set(self.units(r).values()), {"reverted"})

    def repaired(self, unit_index, step_index, text):
        seq = copy.deepcopy(VALID)
        seq["mls_units"][0] = json.loads(cl_reply(U0))["unit"]  # the kept CL edit
        seq["mls_units"][unit_index]["tasks"][step_index]["action"] = text
        return decomposed(seq)

    def test_issue_outside_the_edited_units_keeps_the_edit_and_is_repaired(self):
        other = {**CL_ISSUE, "where": "mls_units[1].tasks[0]"}
        m = FakeModel([decomposed(VALID), self.repaired(1, 0, "Fixed step.")],
                      [critic("PASS"), critic("REVISE", [other]), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "cl", "cl", "critic", "decompose", "critic"])
        self.assertEqual(r.status, "pass")
        self.assertEqual(self.units(r)["MLS-HYDRO-01"], "applied")  # not blamed on CL
        self.assertEqual(len(r.sequence["mls_units"][0]["tasks"]), 5)
        self.assertEqual(r.sequence["mls_units"][1]["tasks"][0]["action"], "Fixed step.")
        self.assertEqual(r.late_issues[0]["where"], "mls_units[1].tasks[0]")
        self.assertIn("the showcase needs the educator present", m.calls[5][1])  # the repair gets the issue
        self.assertTrue((self.out / "cards.txt").exists())

    def test_issue_on_an_unchanged_step_of_an_edited_unit_is_not_the_stages(self):
        unchanged = {**CL_ISSUE, "where": "mls_units[0].tasks[1]"}
        m = FakeModel([decomposed(VALID), self.repaired(0, 1, "Fixed step.")],
                      [critic("PASS"), critic("REVISE", [unchanged]), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(self.units(r)["MLS-HYDRO-01"], "applied")
        self.assertEqual(r.sequence["mls_units"][0]["tasks"][1]["action"], "Fixed step.")
        self.assertEqual(r.status, "pass")

    def test_a_later_review_without_source_flags_keeps_the_earlier_ones(self):
        first = json.loads(critic("PASS"))
        first["source_flags"] = [{"where": "§1", "problem": "unsafe trip"}]
        later = json.loads(critic("PASS"))
        later["source_flags"] = []  # the live failure: an empty list, not a missing key
        m = FakeModel([decomposed(VALID)], [json.dumps(first), json.dumps(later)], [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(r.source_flags, [{"where": "§1", "problem": "unsafe trip"}])

    def test_unrepairable_late_issue_means_the_run_does_not_pass(self):
        other = {**CL_ISSUE, "where": "mls_units[1].tasks[0]"}
        m = FakeModel([decomposed(VALID), self.repaired(1, 0, "Try 1."), self.repaired(1, 0, "Try 2.")],
                      [critic("PASS"), critic("REVISE", [other]), critic("REVISE", [other]), critic("REVISE", [other])],
                      [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(r.status, "issues_open")
        self.assertFalse((self.out / "cards.txt").exists())
        self.assertTrue((self.out / "late-issues.json").exists())
        self.assertEqual([x["verdict"] for x in r.repair["rounds"]], ["REVISE", "REVISE"])

    def test_a_repair_may_split_an_overloaded_step(self):
        other = {**CL_ISSUE, "where": "mls_units[1].tasks[0]"}
        late = json.loads(critic("REVISE", [other]))
        late["checks"] = [{"id": "G02", "status": "fail", "issues": [other]}]
        fixed = json.loads(self.repaired(1, 0, "First half."))
        tasks = fixed["sequence"]["mls_units"][1]["tasks"]
        tasks.insert(1, {**tasks[0], "action": "Second half."})
        m = FakeModel([decomposed(VALID), json.dumps(fixed)], [critic("PASS"), json.dumps(late), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(r.status, "pass")
        self.assertIn("mls_units[1] (tasks[0]; room for", m.calls[5][1])
        self.assertEqual([t["step"] for t in r.sequence["mls_units"][1]["tasks"]], list(range(1, len(U1["tasks"]) + 2)))
        self.assertEqual(r.repair["rounds"][0]["split"], [f"{U1['mls_id']} step 1"])
        self.assertIn("Second half.", (self.out / "cards.txt").read_text())

    def test_repair_that_changes_unflagged_steps_is_rejected(self):
        other = {**CL_ISSUE, "where": "mls_units[1].tasks[0]"}
        bad = json.loads(self.repaired(1, 0, "Fixed step."))
        bad["sequence"]["mls_units"][1]["tasks"][2]["action"] = "Sneaky change."
        m = FakeModel([decomposed(VALID), json.dumps(bad), json.dumps(bad)],
                      [critic("PASS"), critic("REVISE", [other])], [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(r.status, "issues_open")
        self.assertIn("mls_units[1].tasks[2] changed but no issue points at it", m.calls[6][1])

    def test_usage_limit_keeps_the_decomposed_sequence(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")], [run.ModelUnavailable("You've hit your session limit")])
        r = self.go(m)
        self.assertEqual((r.status, r.sequence), ("pass", VALID))
        self.assertIn("session limit", json.loads((self.out / "summary.json").read_text())["interrupted"])

    def test_edits_dropped_when_the_limit_hits_their_review_are_not_on_the_cards(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), run.ModelUnavailable("You've hit your 5-hour limit")],
                      [cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual((r.status, r.sequence), ("pass", VALID))
        units = r.optimisation["connected_learning"]["units"]
        self.assertNotIn("applied", [u["status"] for u in units.values()])

    def test_a_complete_run_is_not_interrupted(self):
        self.go(FakeModel([decomposed(VALID)], [critic("PASS")], [cl_reply(U0, False), cl_reply(U1, False)]))
        self.assertIsNone(json.loads((self.out / "summary.json").read_text())["interrupted"])


class StagesInOrder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, model):
        return run.run_pipeline(SOURCE, model, self.out, stages=("cl", "pb"))

    def test_pb_works_on_the_cl_output_and_the_critic_sees_both_card_sets(self):
        cl0 = json.loads(cl_reply(U0))["unit"]
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("PASS"), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False)], [cl_reply(cl0, True, "PB-04"), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "cl", "cl", "critic", "pb", "pb", "critic"])
        self.assertIn("Run the CL-05 activity", m.calls[5][1])  # PB got the CL-edited unit
        last_review = m.calls[-1][1]
        self.assertIn("CL-G1 Mastery unchanged", last_review)
        self.assertIn("PB-G1 Numbers only", last_review)
        self.assertEqual([t["action"][:16] for t in r.sequence["mls_units"][0]["tasks"][-2:]],
                         ["Run the CL-05 ac", "Run the PB-04 ac"])
        self.assertEqual(r.optimisation["participatory_budgeting"]["units"]["MLS-HYDRO-01"]["status"], "applied")
        trace = json.loads((self.out / "source_trace.json").read_text(encoding="utf-8"))
        self.assertEqual({e.get("card") for e in trace if e.get("card")}, {"CL-05", "PB-04"})

    def test_pb_may_not_use_cl_cards(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")], [cl_reply(U0, False), cl_reply(U1, False)],
                      [cl_reply(U0), cl_reply(U0), cl_reply(U1, False)])
        r = self.go(m)
        self.assertIn("unknown card(s) CL-05", m.calls[5][1])
        self.assertEqual(r.optimisation["participatory_budgeting"]["units"]["MLS-HYDRO-01"]["status"], "edit_rejected")
        self.assertEqual(r.sequence, VALID)

    def test_pb_abstaining_everywhere_keeps_the_cl_result(self):
        cl0 = json.loads(cl_reply(U0))["unit"]
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("PASS")],
                      [cl_reply(U0), cl_reply(U1, False)], [cl_reply(cl0, False), cl_reply(U1, False)])
        r = self.go(m)
        self.assertEqual(len(r.sequence["mls_units"][0]["tasks"]), 5)
        self.assertEqual(set(self.units_pb(r).values()), {"abstained"})

    def units_pb(self, r):
        return {u: x["status"] for u, x in r.optimisation["participatory_budgeting"]["units"].items()}


class AllStages(unittest.TestCase):
    def test_eb_runs_first_then_cl_then_pb(self):
        with tempfile.TemporaryDirectory() as tmp:
            eb0 = json.loads(cl_reply(U0, True, "EB-01"))["unit"]
            m = FakeModel([decomposed(VALID)], [critic("PASS")] * 3,
                          cl=[cl_reply(eb0, False), cl_reply(U1, False)],
                          pb=[cl_reply(eb0, False), cl_reply(U1, False)],
                          eb=[cl_reply(U0, True, "EB-01"), cl_reply(U1, False)])
            r = run.run_pipeline(SOURCE, m, Path(tmp) / "run", stages=run.STAGE_ORDER)
            self.assertEqual([s for s, _ in m.calls],
                             ["decompose", "critic", "eb", "eb", "critic", "cl", "cl", "pb", "pb"])
            self.assertEqual(list(r.optimisation), ["evidence_based", "connected_learning", "participatory_budgeting"])
            self.assertIn("Run the EB-01 activity", r.sequence["mls_units"][0]["tasks"][-1]["action"])
            self.assertIn("Evidence-Based, EB-01 Retrieval Practice", (Path(tmp) / "run/cards.txt").read_text())


class Choices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def file_prompter(self, answers):
        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps(answers), encoding="utf-8")
        return run.ask.FilePrompter(f)

    def test_max_units_forces_a_revise(self):
        three = copy.deepcopy(VALID)
        extra = copy.deepcopy(VALID["mls_units"][1])
        extra["mls_id"] = "MLS-HYDRO-03"
        three["mls_units"].append(extra)
        m = FakeModel([decomposed(three)] * 3, [critic("PASS")] * 3)
        r = run.run_pipeline(SOURCE, m, self.out, prompter=self.file_prompter({"max_units": 2}))
        self.assertEqual(r.status, "revise_exhausted")
        self.assertTrue(any("maximum of 2" in n for n in r.notes), r.notes)
        saved = json.loads((self.out / "choices.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["max_units"], 2)
        self.assertEqual(saved["focus"], "auto")

    def test_excluded_framework_is_never_called_or_asked(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("cl",),
                             prompter=self.file_prompter({"frameworks_excluded": ["connected_learning"]}))
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic"])
        self.assertEqual(r.status, "pass")
        saved = json.loads((self.out / "choices.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["frameworks_excluded"], ["connected_learning"])
        self.assertNotIn("connected_learning_cards", saved)

    def test_unknown_exclusion_falls_back_to_none(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")], [cl_reply(U0, False), cl_reply(U1, False)])
        run.run_pipeline(SOURCE, m, self.out, stages=("cl",),
                         prompter=self.file_prompter({"frameworks_excluded": ["nonsense"]}))
        self.assertIn("cl", [s for s, _ in m.calls])
        saved = json.loads((self.out / "choices.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["frameworks_excluded"], [])

    def test_single_module_passes_a_full_span_unit(self):
        one = copy.deepcopy(VALID)
        one["mls_units"] = one["mls_units"][:1]
        one["mls_units"][0]["duration_weeks"] = 6
        m = FakeModel([decomposed(one)], [critic("PASS")])
        r = run.run_pipeline(SOURCE, m, self.out, prompter=self.file_prompter({"single_module": True}))
        self.assertEqual(r.status, "pass")
        saved = json.loads((self.out / "choices.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["single_module"], True)
        self.assertEqual(saved["max_units"], 1)
        self.assertIsNone(saved["max_weeks"])

    def test_max_weeks_forces_a_revise(self):
        m = FakeModel([decomposed(VALID)] * 3, [critic("PASS")] * 3)
        r = run.run_pipeline(SOURCE, m, self.out, prompter=self.file_prompter({"max_weeks": 2}))
        self.assertEqual(r.status, "revise_exhausted")
        self.assertTrue(any("maximum of 2 weeks" in n for n in r.notes), r.notes)

    def test_focus_reaches_decompose_values(self):
        self.assertEqual(run.decompose_values(SOURCE)["USER_FOCUS"], "auto")
        self.assertEqual(run.decompose_values(SOURCE, focus="by skill")["USER_FOCUS"], "by skill")

    def test_stage_allowlist_drops_a_disallowed_card(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      [cl_reply(U0), cl_reply(U0), cl_reply(U1, False)])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("cl",),
                             prompter=self.file_prompter({"connected_learning_cards": ["CL-02"]}))
        self.assertIn("unknown card", m.calls[3][1])  # the retry carries the problem
        self.assertEqual(r.optimisation["connected_learning"]["units"]["MLS-HYDRO-01"]["status"], "edit_rejected")
        self.assertEqual(r.sequence, VALID)
        saved = json.loads((self.out / "choices.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["connected_learning_cards"], ["CL-02"])


class MethodologyChoices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, model, **kw):
        return run.run_pipeline(SOURCE, model, self.out, **kw)

    def answers(self, obj):
        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps(obj), encoding="utf-8")
        return ask.FilePrompter(f)

    def test_defaults_preserve_current_behavior(self):
        self.go(FakeModel([decomposed(VALID)], [critic("PASS")]))
        saved = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(saved["notes"], [n for n in saved["notes"] if not n.startswith("methodology ")])
        choices = json.loads((self.out / "choices.json").read_text())
        self.assertEqual(choices["method_opt_in"], [])
        self.assertEqual(choices["method_goals"], [])
        self.assertEqual(choices["sessions_per_week"], 1)
        self.assertEqual(choices["tutor_staff"], False)
        self.assertEqual(choices["classroom_devices"], "none")
        self.assertEqual(choices["classroom_internet"], False)
        self.assertEqual(choices["home_access"], "few")

    def test_answers_file_honored_and_invalid_falls_back(self):
        p = self.answers({"method_opt_in": ["tutoring", "roar", "xx"],
                          "sessions_per_week": 3, "tutor_staff": True,
                          "classroom_devices": "shared", "classroom_internet": "yes",
                          "home_access": "most"})
        self.go(FakeModel([decomposed(VALID)], [critic("PASS")]), prompter=p)
        choices = json.loads((self.out / "choices.json").read_text())
        self.assertEqual(choices["method_opt_in"], ["tutoring", "roar"])
        self.assertEqual(choices["sessions_per_week"], 3)
        self.assertTrue(choices["tutor_staff"])
        self.assertEqual(choices["classroom_devices"], "shared")
        self.assertFalse(choices["classroom_internet"])  # "yes" is not a boolean option
        self.assertEqual(choices["home_access"], "most")

    def test_gated_family_below_threshold_names_missing_factors(self):
        p = self.answers({"method_opt_in": ["roar"], "home_access": "most"})
        r = self.go(FakeModel([decomposed(VALID)], [critic("PASS")]), prompter=p)
        notes = [n for n in r.notes if n.startswith("methodology roar")]
        self.assertEqual(len(notes), 1)
        self.assertIn("one browser device per student", notes[0])
        self.assertIn("classroom internet", notes[0])
        self.assertIn("Primary grade band", notes[0])
        self.assertIn("ROAR also runs at home", notes[0])

    def test_passing_inventory_leaves_no_note_stage_decides(self):
        p = self.answers({"method_opt_in": ["roar", "ai"],
                          "classroom_devices": "one-per-student", "classroom_internet": True})
        src = run.Source(text=SOURCE.text, ref=SOURCE.ref, grade_band="Primary")
        r = run.run_pipeline(src, FakeModel([decomposed(VALID)], [critic("PASS")]),
                             self.out, prompter=p)
        notes = [n for n in r.notes if n.startswith("methodology ")]
        self.assertEqual(len(notes), 1)  # roar passes silently; the stage records per-unit outcomes
        self.assertIn("High grade band", notes[0])  # Primary band fails the ai gate


    def test_goals_land_in_choices(self):
        p = self.answers({"method_goals": ["gaps", "talk", "xx"]})
        self.go(FakeModel([decomposed(VALID)], [critic("PASS")]), prompter=p)
        choices = json.loads((self.out / "choices.json").read_text())
        self.assertEqual(choices["method_goals"], ["gaps", "talk"])

    def test_proposal_suggests_numbers_and_grade_caveats(self):
        c = run._method_opt_in_choice(["gaps"], None)
        self.assertIn("1, 2", c.context)
        self.assertIn("--grade-band", c.context)
        c = run._method_opt_in_choice(["gaps"], "Middle")
        self.assertNotIn("1, 2", c.context)
        self.assertIn("left out", c.context)
        c = run._method_opt_in_choice([], None)
        self.assertIn("No goals picked", c.context)
        c = run._method_opt_in_choice(["talk", "world"], None)
        self.assertIn("Suggested opt-ins: none.", c.context)
        self.assertIn("Already automatic where content fits", c.context)
        self.assertIn("talk uptake moves", c.context)

    def test_preview_lists_pass_and_fail(self):
        choices = {"method_opt_in": ["tutoring", "roar"], "sessions_per_week": 3,
                   "tutor_staff": True, "classroom_devices": "none",
                   "classroom_internet": False, "home_access": "few"}
        text = run.eligibility_preview(choices, "Primary")
        self.assertIn("Peer tutoring protocol: will be considered", text)
        self.assertIn("ROAR screening: not offered", text)
        self.assertIn("one browser device per student", text)
        self.assertIsNone(run.eligibility_preview({"method_opt_in": []}, None))

    def test_preview_shown_to_interactive_reader(self):
        shown = []

        class Shown(ask.FilePrompter):
            def show(self, text):
                shown.append(text)

        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps({"method_opt_in": ["tutoring"], "sessions_per_week": 3,
                                 "tutor_staff": True}), encoding="utf-8")
        run.run_pipeline(SOURCE, FakeModel([decomposed(VALID)], [critic("PASS")]),
                         self.out, prompter=Shown(f))
        self.assertEqual(len(shown), 1)
        self.assertIn("Peer tutoring protocol", shown[0])
        self.assertIn("will be considered", shown[0])


class MethodRoutines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def answers(self, obj):
        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps(obj), encoding="utf-8")
        return ask.FilePrompter(f)

    def test_routine_applies_without_opt_in(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("PASS")],
                      eb=[eb_reply(U0, "uptake-moves"), eb_reply(U1, apply=False)])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("eb",))
        self.assertEqual(r.status, "pass")
        unit = r.optimisation["evidence_based"]["units"]["MLS-HYDRO-01"]
        self.assertEqual(unit["status"], "applied")
        self.assertEqual(unit["changes"][0]["routine"], "uptake-moves")
        request = m.calls[2][1]
        self.assertIn("<METHOD_OPT_IN>\n(none)\n</METHOD_OPT_IN>", request)
        self.assertIn("classroom_devices: none", request)
        for _, text in m.calls:  # the tutoring default isn't the class timetable
            self.assertNotIn("sessions_per_week", text)

    def test_tutoring_answers_are_sent_only_when_opted_in(self):
        for families, sent in ((["tutoring"], True), (["uptake"], False), ([], False)):
            with self.subTest(families=families):
                text = run.method_context_summary({"method_opt_in": families, "sessions_per_week": 3, "tutor_staff": True})
                self.assertEqual("sessions_per_week: 3 (how often tutoring can run" in text, sent)
                self.assertEqual("tutor_staff" in text, sent)
                self.assertIn("classroom_devices: none", text)

    def test_gated_out_routine_is_rejected(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      cl=[cl_reply(U0, card="CL-02", routine="nssa-tutoring"),
                          cl_reply(U0, card="CL-02", routine="nssa-tutoring"),
                          cl_reply(U1, apply=False)])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("cl",))
        units = r.optimisation["connected_learning"]["units"]
        self.assertEqual(units["MLS-HYDRO-01"]["status"], "edit_rejected")
        self.assertEqual(units["MLS-HYDRO-02"]["status"], "abstained")
        self.assertTrue(any("below threshold" in n for n in r.notes), r.notes)
        self.assertEqual(r.sequence, VALID)


class StanfordMethods(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def answers(self, obj):
        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps(obj), encoding="utf-8")
        return ask.FilePrompter(f)

    def passing(self):
        return self.answers({"method_opt_in": ["roar"], "classroom_devices": "one-per-student",
                             "classroom_internet": True})

    def primary(self):
        return run.Source(text=SOURCE.text, ref=SOURCE.ref, grade_band="Primary")

    def test_stage_skipped_without_opt_in(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("st",))
        self.assertNotIn("st", [s for s, _ in m.calls])
        self.assertNotIn("stanford_methods", r.optimisation or {})
        self.assertTrue(any("skipped; none of roar, ai opted in" in n for n in r.notes))

    def test_applied_with_passing_inventory(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS"), critic("PASS")],
                      st=[st_reply(U0), st_reply(U1, apply=False)])
        r = run.run_pipeline(self.primary(), m, self.out, stages=("st",), prompter=self.passing())
        self.assertEqual(r.status, "pass")
        unit = r.optimisation["stanford_methods"]["units"]["MLS-HYDRO-01"]
        self.assertEqual(unit["status"], "applied")
        page = (self.out / "cards.html").read_text(encoding="utf-8")
        self.assertIn("(needs: one browser device per student + internet.)", page)
        self.assertEqual(r.cards_problems, [])
        review = m.calls[-1][1]
        self.assertIn("roar", review)  # METHOD_CONTEXT reaches the review

    def test_below_threshold_rejected(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      st=[st_reply(U0), st_reply(U0), st_reply(U1, apply=False)])
        r = run.run_pipeline(SOURCE, m, self.out, stages=("st",),
                             prompter=self.answers({"method_opt_in": ["roar"]}))
        units = r.optimisation["stanford_methods"]["units"]
        self.assertEqual(units["MLS-HYDRO-01"]["status"], "edit_rejected")
        self.assertTrue(any("below threshold" in n for n in r.notes), r.notes)

    def test_unmarked_tech_step_rejected(self):
        m = FakeModel([decomposed(VALID)], [critic("PASS")],
                      st=[st_reply(U0, marker=False), st_reply(U0, marker=False),
                          st_reply(U1, apply=False)])
        r = run.run_pipeline(self.primary(), m, self.out, stages=("st",), prompter=self.passing())
        units = r.optimisation["stanford_methods"]["units"]
        self.assertEqual(units["MLS-HYDRO-01"]["status"], "edit_rejected")
        self.assertTrue(any("(needs:" in n for n in r.notes), r.notes)


class FlagSeverity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts_grade_and_tolerate_junk(self):
        flags = [{"severity": "blocker"}, {"severity": "major"}, {"severity": "minor"},
                 {"problem": "old shape"}, {"severity": "critical"}, "junk"]
        self.assertEqual(run.flag_severity_counts(flags),
                         {"blocker": 1, "major": 1, "minor": 1, "ungraded": 3})
        self.assertEqual(run.flag_severity_counts(None),
                         {"blocker": 0, "major": 0, "minor": 0, "ungraded": 0})

    def test_blockers_shout_on_cli(self):
        self.assertIn("BLOCKER", run.format_flag({"where": "w", "problem": "p", "severity": "blocker"}))
        self.assertNotIn("BLOCKER", run.format_flag({"where": "w", "problem": "p", "severity": "minor"}))
        self.assertNotIn("BLOCKER", run.format_flag({"where": "w", "problem": "p"}))

    def test_severity_counts_land_in_summary(self):
        c = json.loads(critic("PASS"))
        c["source_flags"] = [
            {"where": "§1", "problem": "pupils pour boiling water", "severity": "blocker",
             "category": "safety", "handled": "educator demo only"},
            {"where": "§2", "problem": "wall chart with names", "severity": "major",
             "category": "privacy", "handled": "removed; class totals only"},
            {"where": "§3", "problem": "old shape"},
        ]
        m = FakeModel([decomposed(VALID)], [json.dumps(c)])
        r = run.run_pipeline(SOURCE, m, self.out)
        self.assertEqual(r.status, "pass")
        saved = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(saved["source_flags_severity"],
                         {"blocker": 1, "major": 1, "minor": 0, "ungraded": 1})


class PrompterChoice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def args(self, **over):
        from argparse import Namespace
        kw = {"answers": None, "ask": False, "yes": False}
        kw.update(over)
        return Namespace(**kw)

    def test_file_wins_then_flags_then_terminal(self):
        f = Path(self.tmp.name) / "answers.json"
        f.write_text(json.dumps({}), encoding="utf-8")
        self.assertIsInstance(run._choose_prompter(self.args(answers=str(f)), False), ask.FilePrompter)
        self.assertIsInstance(run._choose_prompter(self.args(ask=True), False), ask.InteractivePrompter)
        self.assertIsInstance(run._choose_prompter(self.args(yes=True), True), ask.DefaultPrompter)
        self.assertIsInstance(run._choose_prompter(self.args(), True), ask.InteractivePrompter)
        self.assertIsInstance(run._choose_prompter(self.args(), False), ask.DefaultPrompter)

    def test_main_rejects_ask_with_yes(self):
        import io
        from contextlib import redirect_stderr
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run.main([str(FIXTURES / "hydrology-source.md"), "--ref", "x", "--ask", "--yes"])


class Requests(unittest.TestCase):
    def test_every_placeholder_is_supplied(self):
        values = {
            run.DECOMPOSE: run.decompose_values(SOURCE),
            run.CRITIC: run.critic_values(SOURCE, {"sequence": VALID}, run.v.validate(VALID)),
            **{st.prompt: run.stage_values(st, SOURCE, {"sequence": VALID}, "MLS-HYDRO-01")
               for st in run.STAGES.values()},
        }
        for prompt, vals in values.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(
                    run.build_request(prompt, vals, {"MAX_WORDS_PER_STEP": "100"})[2], [])
                self.assertEqual(sorted(vals), run.prompt_placeholders(prompt))

    def test_build_request_substitutes_defs_into_prose(self):
        system, _, missing = run.build_request(
            run.DECOMPOSE, run.decompose_values(SOURCE), {"MAX_WORDS_PER_STEP": "120"})
        self.assertEqual(missing, [])
        self.assertIn("120 words", system[0]["text"])
        self.assertNotIn("[[MAX_WORDS_PER_STEP]]", system[0]["text"])

    def test_build_request_reports_missing_defs(self):
        _, _, missing = run.build_request(run.DECOMPOSE, run.decompose_values(SOURCE))
        self.assertIn("[[MAX_WORDS_PER_STEP]]", missing)

    def test_extract_json_tolerates_fences_and_prose(self):
        self.assertEqual(run.extract_json('Here:\n```json\n{"a": {"b": 1}}\n```'), {"a": {"b": 1}})
        with self.assertRaises(run.StageError):
            run.extract_json("no json here")

    def test_dry_run_passes(self):
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            code = run.main([str(FIXTURES / "hydrology-source.md"), "--ref", "x", "--dry-run"])
        self.assertEqual(code, 0)


class ClaudeCodeBackend(unittest.TestCase):
    """ClaudeCodeModel with a fake subprocess runner: no CLI call is made."""

    def model(self, stdout, returncode=0, stderr=""):
        import subprocess
        self.seen = {}

        def fake_run(cmd, **kw):
            self.seen = {"cmd": cmd, **kw}
            self.seen["system"] = Path(cmd[cmd.index("--system-prompt-file") + 1]).read_text()
            return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)
        return run.ClaudeCodeModel(effort="high", runner=fake_run)

    def ok(self, result='{"a": 1}', **over):
        d = {"type": "result", "subtype": "success", "is_error": False, "result": result,
             "stop_reason": "end_turn",
             "usage": {"input_tokens": 3, "output_tokens": 4, "cache_read_input_tokens": 5,
                       "cache_creation_input_tokens": 6},
             "modelUsage": {"claude-opus-5-5": {}}}
        d.update(over)
        return json.dumps(d)

    def test_success_returns_text_and_usage(self):
        m = self.model(self.ok())
        text, usage = m.complete([{"type": "text", "text": "SYSTEM"}], "USER")
        self.assertEqual(text, '{"a": 1}')
        self.assertEqual((usage["input"], usage["output"], usage["cache_read"], usage["cache_write"]), (3, 4, 5, 6))
        self.assertEqual(usage["model"], "claude-opus-5-5")
        cmd = self.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertEqual(cmd[cmd.index("--model") + 1], "claude-opus-5-5")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
        self.assertEqual(self.seen["input"], "USER")
        self.assertEqual(self.seen["system"], "SYSTEM")

    def test_error_result_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model(self.ok(is_error=True, subtype="error_during_execution")).complete([{"text": "s"}], "u")

    def test_usage_limit_is_model_unavailable(self):
        for limit in ("limit", "session limit", "weekly limit", "5-hour limit", "Opus weekly limit"):
            with self.subTest(limit=limit), self.assertRaises(run.ModelUnavailable):
                out = self.ok(is_error=True, subtype="success", result=f"You've hit your {limit} · resets 5:50pm")
                self.model(out).complete([{"text": "s"}], "u")

    def test_max_tokens_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model(self.ok(stop_reason="max_tokens")).complete([{"text": "s"}], "u")

    def test_unreadable_output_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model("boom", returncode=1).complete([{"text": "s"}], "u")

    def test_not_signed_in_exits(self):
        with self.assertRaises(SystemExit):
            self.model("", returncode=1, stderr="Please run /login to log in").complete([{"text": "s"}], "u")


class MuseBackend(unittest.TestCase):
    """MuseModel with a fake subprocess runner: no CLI call is made."""

    def model(self, stdout, returncode=0, stderr="", **kw):
        import subprocess
        self.seen = {}

        def fake_run(cmd, **call_kw):
            self.seen = {"cmd": cmd, **call_kw}
            self.seen["prompt"] = Path(cmd[cmd.index("--prompt-file") + 1]).read_text()
            return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)
        return run.MuseModel(effort="high", runner=fake_run, **kw)

    def ev(self, payload_type, payload):
        return json.dumps({"payload_type": payload_type, "payload": payload})

    def ok(self, *texts):
        lines = [self.ev("run.model.configured", {"model_id": "muse-spark-1.3"})]
        lines += [self.ev("run.output.delta", {"text": t}) for t in texts or ['{"a": 1}']]
        lines.append(self.ev("run.usage", {"models": [{"model": "muse-spark-1.3", "input_tokens": 30,
                                                       "output_tokens": 4, "cached_tokens": 5}]}))
        return "\n".join(lines) + "\n"

    def test_success_joins_deltas_and_reports_usage(self):
        m = self.model(self.ok('{"a": ', "1}"))
        text, usage = m.complete([{"type": "text", "text": "SYSTEM"}], "USER")
        self.assertEqual(text, '{"a": 1}')
        self.assertEqual((usage["input"], usage["output"], usage["cache_read"]), (30, 4, 5))
        self.assertEqual(usage["model"], "muse-spark-1.3")
        self.assertNotIn("cost_usd_list_price", usage)
        cmd = self.seen["cmd"]
        self.assertNotIn("--model", cmd)
        self.assertEqual(cmd[cmd.index("--reasoning-effort") + 1], "high")
        self.assertEqual(cmd[cmd.index("--max-model-steps") + 1], "1")
        self.assertEqual(self.seen["prompt"], "SYSTEM\n\nUSER")

    def test_model_flag_is_passed_through(self):
        self.model(self.ok(), model="muse-spark-1.3").complete([{"text": "s"}], "u")
        cmd = self.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--model") + 1], "muse-spark-1.3")

    def test_max_steps_flag_is_passed_through(self):
        self.model(self.ok(), max_steps=3).complete([{"text": "s"}], "u")
        cmd = self.seen["cmd"]
        self.assertEqual(cmd[cmd.index("--max-model-steps") + 1], "3")

    def test_terminal_state_error_hints_at_flag(self):
        with self.assertRaises(run.StageError) as ctx:
            self.model("", returncode=1,
                       stderr="run ended with Failed: model did not reach a terminal state within 1 step(s)").complete(
                [{"text": "s"}], "u")
        self.assertIn("--max-model-steps 2 or higher", str(ctx.exception))

    def test_main_rejects_zero_steps(self):
        import io
        from contextlib import redirect_stderr
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run.main([str(FIXTURES / "hydrology-source.md"), "--ref", "x", "--max-model-steps", "0"])

    def test_non_json_lines_are_ignored(self):
        m = self.model("muse: workspace root: /tmp/x\n" + self.ok())
        text, _ = m.complete([{"text": "s"}], "u")
        self.assertEqual(text, '{"a": 1}')

    def test_empty_reply_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model(self.ev("run.usage", {"models": []}) + "\n").complete([{"text": "s"}], "u")

    def test_error_exit_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model("", returncode=1, stderr="boom").complete([{"text": "s"}], "u")

    def test_usage_limit_is_model_unavailable(self):
        with self.assertRaises(run.ModelUnavailable):
            self.model("", returncode=1, stderr="rate limit exceeded").complete([{"text": "s"}], "u")

    def test_not_signed_in_exits(self):
        with self.assertRaises(SystemExit):
            self.model("", returncode=1, stderr="not logged in: run `muse login` first").complete(
                [{"text": "s"}], "u")

    def test_timeout_is_a_stage_error(self):
        import subprocess

        def slow(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1200)
        with self.assertRaises(run.StageError):
            run.MuseModel(runner=slow).complete([{"text": "s"}], "u")


class GeminiBackend(unittest.TestCase):
    """GeminiModel with a fake HTTPS opener: no network call is made."""

    def model(self, payload=None, error=None, **kw):
        import urllib.request
        self.seen = {}

        class FakeResponse:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps(self.body).encode("utf-8")

        def fake_opener(req, timeout=None):
            assert isinstance(req, urllib.request.Request)
            self.seen = {"url": req.full_url, "timeout": timeout,
                         "key": req.get_header("X-goog-api-key"),
                         "body": json.loads(req.data.decode("utf-8"))}
            if error is not None:
                raise error
            return FakeResponse(payload)

        kw.setdefault("api_key", "TESTKEY")
        kw.setdefault("effort", "high")
        return run.GeminiModel(opener=fake_opener, **kw)

    def ok(self, *texts, finish="STOP", usage=None):
        return {"candidates": [{"content": {"parts": [{"text": t} for t in texts or ['{"a": 1}']]},
                                "finishReason": finish}],
                "usageMetadata": usage or {"promptTokenCount": 30, "candidatesTokenCount": 4}}

    def test_success_joins_parts_and_reports_usage(self):
        m = self.model(self.ok('{"a": ', "1}"))
        text, usage = m.complete([{"type": "text", "text": "SYSTEM"}], "USER")
        self.assertEqual(text, '{"a": 1}')
        self.assertEqual((usage["input"], usage["output"], usage["cache_read"]), (30, 4, 0))
        self.assertEqual(usage["model"], "gemini-2.5-flash")
        self.assertNotIn("cost_usd_list_price", usage)
        body = self.seen["body"]
        self.assertEqual(body["system_instruction"]["parts"], [{"text": "SYSTEM"}])
        self.assertEqual(body["contents"][0]["parts"], [{"text": "USER"}])
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["generationConfig"]["thinkingConfig"], {"thinkingBudget": 8192})
        self.assertIn("models/gemini-2.5-flash:generateContent", self.seen["url"])
        self.assertEqual(self.seen["key"], "TESTKEY")

    def test_effort_maps_to_thinking_budget(self):
        self.model(self.ok(), effort="low").complete([{"text": "s"}], "u")
        self.assertEqual(self.seen["body"]["generationConfig"]["thinkingConfig"],
                         {"thinkingBudget": 0})

    def test_model_flag_changes_url(self):
        self.model(self.ok(), model="gemini-2.5-pro").complete([{"text": "s"}], "u")
        self.assertIn("models/gemini-2.5-pro:generateContent", self.seen["url"])

    def test_missing_key_exits(self):
        import os
        saved = {k: os.environ.pop(k) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY") if k in os.environ}
        try:
            with self.assertRaises(SystemExit):
                run.GeminiModel(opener=lambda req, timeout=None: None).complete([{"text": "s"}], "u")
        finally:
            os.environ.update(saved)

    def http_error(self, code, message):
        import io
        import urllib.error
        return urllib.error.HTTPError("http://x", code, message, {},
                                      io.BytesIO(json.dumps({"error": {"message": message}}).encode()))

    def test_auth_error_exits(self):
        with self.assertRaises(SystemExit):
            self.model(error=self.http_error(400, "API key not valid")).complete([{"text": "s"}], "u")

    def test_rate_limit_is_model_unavailable(self):
        with self.assertRaises(run.ModelUnavailable):
            self.model(error=self.http_error(429, "quota exceeded")).complete([{"text": "s"}], "u")

    def test_server_error_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model(error=self.http_error(500, "boom")).complete([{"text": "s"}], "u")

    def test_blocked_prompt_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model({"promptFeedback": {"blockReason": "SAFETY"}}).complete([{"text": "s"}], "u")

    def test_no_candidates_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model({"candidates": []}).complete([{"text": "s"}], "u")

    def test_safety_stop_is_a_stage_error(self):
        with self.assertRaises(run.StageError):
            self.model(self.ok("half", finish="SAFETY")).complete([{"text": "s"}], "u")

    def test_max_tokens_stop_is_a_stage_error(self):
        with self.assertRaisesRegex(run.StageError, "max_tokens"):
            self.model(self.ok("half", finish="MAX_TOKENS")).complete([{"text": "s"}], "u")

    def test_timeout_is_a_stage_error(self):
        import urllib.error
        with self.assertRaises(run.StageError):
            self.model(error=urllib.error.URLError(TimeoutError("timed out"))).complete(
                [{"text": "s"}], "u")


class Relocalize(unittest.TestCase):
    """run_relocalize never fails the run, even with degenerate model replies."""

    LOG = {"locale_log": [{"original": "pond", "generic": "small lake",
                            "category": "place"}]}

    def _run(self, proposals, prompter):
        script = iter([self.LOG, {"proposals": proposals}])
        saved = {}
        result = run.RunResult("pass", 1, copy.deepcopy(VALID), Path("."))
        info = run.run_relocalize(
            SOURCE, "Nowhere", result, {"environment_assumptions": []},
            lambda *a: next(script), lambda n, o: saved.update({n: o}),
            prompter, {})
        return result, info, saved

    def test_empty_proposals_keeps_generic(self):
        result, info, _ = self._run([], run.ask.DefaultPrompter())
        self.assertEqual(result.sequence, VALID)
        self.assertEqual(info["applied"], [])
        self.assertTrue(any("no proposals" in n for n in result.notes),
                        result.notes)

    def test_skipped_proposal_keeps_generic(self):
        class Skip:
            def ask(self, choice):
                return ""
        result, info, saved = self._run(
            [{"id": 0, "proposed": "tarn", "reason": "fits"}], Skip())
        self.assertEqual(result.sequence, VALID)
        self.assertEqual(info["applied"], [])
        self.assertEqual(info["skipped"], [0])
        self.assertIn("locale-decisions.json", saved)

    def test_approved_proposal_missing_generic_keeps_generic(self):
        result, info, _ = self._run(
            [{"id": 0, "proposed": "tarn", "reason": "fits"}],
            run.ask.DefaultPrompter())
        self.assertEqual(result.sequence, VALID)
        self.assertEqual(info["applied"], [0])

    def test_additions_run_when_enabled(self):
        add = {"unit": "MLS-HYDRO-01", "step": 1,
               "anchor": "measuring local rainfall", "addition": "during the monsoon",
               "reason": "names the season"}
        script = iter([self.LOG, {"proposals": []}, {"additions": [add]}])
        saved = {}
        result = run.RunResult("pass", 1, copy.deepcopy(VALID), Path("."))
        info = run.run_relocalize(
            SOURCE, "Nowhere", result, {"environment_assumptions": []},
            lambda *a: next(script), lambda n, o: saved.update({n: o}),
            run.ask.DefaultPrompter(), {}, want_additions=True)
        action = result.sequence["mls_units"][0]["tasks"][0]["action"]
        self.assertIn("measuring local rainfall during the monsoon", action)
        self.assertEqual(info["added"], [0])
        self.assertIn("locale-additions.json", saved)
        self.assertIn("locale-add-decisions.json", saved)

    def test_additions_drop_individually_on_new_failures(self):
        good = {"unit": "MLS-HYDRO-01", "step": 1,
                "anchor": "measuring local rainfall", "addition": "during the monsoon",
                "reason": "names the season"}
        bad = {"unit": "MLS-HYDRO-01", "step": 1,
               "anchor": "measuring local rainfall", "addition": " ".join(["word"] * 100),
               "reason": "overflows the step"}
        script = iter([self.LOG, {"proposals": []}, {"additions": [good, bad]}])
        result = run.RunResult("pass", 1, copy.deepcopy(VALID), Path("."))
        info = run.run_relocalize(
            SOURCE, "Nowhere", result, {"environment_assumptions": []},
            lambda *a: next(script), lambda n, o: None,
            run.ask.DefaultPrompter(), {}, want_additions=True)
        action = result.sequence["mls_units"][0]["tasks"][0]["action"]
        self.assertIn("during the monsoon", action)
        self.assertNotIn("word word", action)
        self.assertEqual(info["added"], [0])
        self.assertEqual(info["add_skipped"], [1])
        self.assertTrue(any("addition 1 dropped" in n for n in result.notes),
                        result.notes)

    def test_additions_skipped_when_disabled(self):
        calls = []
        script = iter([self.LOG, {"proposals": []}])

        def call(*a):
            calls.append(a[0])
            return next(script)

        result = run.RunResult("pass", 1, copy.deepcopy(VALID), Path("."))
        run.run_relocalize(
            SOURCE, "Nowhere", result, {"environment_assumptions": []},
            call, lambda n, o: None, run.ask.DefaultPrompter(), {})
        self.assertEqual(calls, ["locale-log", "relocalize"])


class RoleRelocalize(unittest.TestCase):
    """locale_method "role": options by function, then a second review."""

    GENERIC = "measuring local rainfall"  # in MLS-HYDRO-01 step 1
    WANT = "measuring the first monsoon rain"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "run"
        self.answers = Path(self.tmp.name) / "answers.json"

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, critics, notes="The first monsoon rain is what everyone waits for.",
           topic=None, method="role", basis="user_notes", situations=(), mappings=None, items=None, repair=None):
        """A whole pipeline run; returns (result, model, summary's locale block)."""
        log = {"locale_log": items if items is not None else [{"original": "a town's rain gauge", "generic": self.GENERIC, "category": "object"}]}
        mapped = {"sensitive_topic": topic, "situations": list(situations), "mappings": mappings if mappings is not None else [
            {"id": 0, "replaces": self.GENERIC, "function": "Gives learners a rain they already care about.",
             "options": [{"proposed": self.WANT, "basis": basis, "quote": "first monsoon rain",
                          "reason": "a shared event"}]}]}
        proposals = {"proposals": [{"id": 0, "proposed": self.WANT, "reason": "r"}]}
        self.answers.write_text(json.dumps({
            "frameworks_excluded": ["evidence_based", "connected_learning", "participatory_budgeting"],
            "locale_mode": "relocalize", "locale_method": method, "locale_notes": notes}))

        class Model(FakeModel):
            def complete(self, system, user):
                text = system[0]["text"]
                for head, name, reply in (("# 55 ", "log", log), ("# 56 ", "category", proposals),
                                          ("# 56b ", "role", mapped)):
                    if text.startswith(head):
                        self.calls.append((name, user))
                        return json.dumps(reply), {"model": "fake"}
                return super().complete(system, user)

        m = Model([decomposed(VALID)] + ([repair] if repair else []), critics)
        r = run.run_pipeline(SOURCE, m, self.out, locale="Kerala",
                             prompter=ask.FilePrompter(self.answers))
        return r, m, json.loads((self.out / "summary.json").read_text())["locale"]

    def test_applies_and_reviews_the_localized_cards(self):
        r, m, info = self.go([critic("PASS"), critic("PASS")])
        self.assertEqual(r.status, "pass")
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "log", "role", "critic"])
        self.assertIn(self.WANT, m.calls[-1][1].split("<SEQUENCE_JSON>")[1])
        self.assertIn(self.WANT, m.calls[-1][1].split("<LOCALE_SCOPE>")[1])
        self.assertEqual((info["method"], info["applied"], info["review"]), ("role", [0], "pass"))
        self.assertIn(self.WANT, (self.out / "sequence.json").read_text())
        self.assertTrue((self.out / "locale-role-map.json").exists())

    def test_failed_or_unusable_review_restores_the_generic_cards(self):
        for second in (critic("REVISE", [self.HERE]), critic("REJECT"), "not json"):
            with self.subTest(second=second[:40]):
                r, _, info = self.go([critic("PASS"), second], repair=run.ModelUnavailable("offline"))
                self.assertEqual((r.status, r.sequence), ("pass", VALID))
                self.assertTrue(info["reverted"])
                self.assertEqual((info["applied"], info["skipped"]), ([], [0]))
                self.assertTrue(any("did not pass" in n for n in r.notes), r.notes)
                self.assertNotIn(self.WANT, (self.out / "cards.txt").read_text())

    HERE = {**ISSUE, "where": "mls_units[0].tasks[0]"}  # the step the local wording is in

    def localized(self, **swap):
        """The localized cards as a repair would return them, with `swap` applied to step 1."""
        seq = json.loads(json.dumps(VALID).replace(self.GENERIC, self.WANT))
        task = seq["mls_units"][0]["tasks"][0]
        for old, new in swap.items():
            task["action"] = task["action"].replace(old, new)
        return decomposed(seq)

    def test_a_complaint_about_untouched_text_is_reported_not_reverted(self):
        r, m, info = self.go([critic("PASS"), critic("REVISE", [ISSUE])])
        self.assertIn(self.WANT, json.dumps(r.sequence))
        self.assertEqual(info["review"], "pass")
        self.assertTrue(any("did not change" in n and "role does not fit" in n for n in r.notes), r.notes)
        self.assertEqual([s for s, _ in m.calls][-1], "critic")

    def test_a_stale_goal_counts_even_though_localization_missed_it(self):
        stale = {**ISSUE, "where": "mls_units[0].macro_alignment", "problem": "the steps now say monsoon"}
        _, _, info = self.go([critic("PASS"), critic("REVISE", [stale])],
                             repair=run.ModelUnavailable("offline"))
        self.assertTrue(info["reverted"])

    def test_one_repair_can_save_the_localized_cards(self):
        r, m, info = self.go([critic("PASS"), critic("REVISE", [self.HERE]), critic("PASS")],
                             repair=self.localized(reused="recycled"))
        self.assertEqual(info["review"], "pass")
        step = r.sequence["mls_units"][0]["tasks"][0]["action"]
        self.assertTrue(self.WANT in step and "recycled" in step, step)
        rule = m.calls[-2][1].split("<LOCALE_RULE>")[1].split("</LOCALE_RULE>")[0]
        self.assertIn(self.WANT, rule)

    def test_a_repair_that_loses_approved_wording_or_fails_review_reverts(self):
        lost = decomposed(VALID)
        for repair, critics in ((lost, []), (self.localized(reused="recycled"), [critic("REVISE", [self.HERE])])):
            r, _, info = self.go([critic("PASS"), critic("REVISE", [self.HERE])] + critics, repair=repair)
            self.assertTrue(info["reverted"])
            self.assertEqual(r.sequence, VALID)

    def test_unattended_runs_skip_ai_guesses(self):
        r, m, info = self.go([critic("PASS")], basis="ai_guess")
        self.assertEqual(r.sequence, VALID)
        self.assertEqual(info["applied"], [])
        self.assertNotIn("review", info)

    def test_sensitive_topic_without_notes_offers_nothing(self):
        r, _, info = self.go([critic("PASS")], notes="", topic="drugs")
        self.assertEqual(r.sequence, VALID)
        self.assertEqual(info["sensitive_topic"], "drugs")
        self.assertTrue(any("withheld" in n for n in r.notes), r.notes)

    def situation(self, replace):
        return {"now": "measuring", "function": "f", "options": [
            {"proposed": "swap", "basis": "user_notes", "quote": "first monsoon rain",
             "edits": [{"find": self.GENERIC, "replace": replace}]}]}

    def test_a_situation_applies_even_when_nothing_was_removed(self):
        r, m, info = self.go([critic("PASS"), critic("PASS")], items=[], mappings=[],
                             situations=[self.situation(self.WANT)])
        self.assertIn(self.WANT, json.dumps(r.sequence))
        self.assertEqual((info["situations"], info["review"]), ([0], "pass"))
        self.assertIn(self.WANT, m.calls[-1][1].split("<LOCALE_SCOPE>")[1])
        self.assertIn(self.WANT, (self.out / "locale-situation-decisions.json").read_text())

    def test_an_unusable_role_map_is_retried_once(self):
        r, m, info = self.go([critic("PASS")], mappings="nonsense")
        self.assertEqual([s for s, _ in m.calls].count("role"), 2)
        self.assertEqual(r.sequence, VALID)
        self.assertTrue(any("no usable role map" in n for n in r.notes), r.notes)

    def test_a_situation_that_cannot_fit_is_never_offered(self):
        r, m, info = self.go([critic("PASS"), critic("PASS")],
                             situations=[self.situation(" ".join(["word"] * 120))])
        self.assertEqual((info["situations"], info["applied"]), ([], [0]))
        self.assertEqual(json.loads((self.out / "locale-role-map.json").read_text())["situations"], [])
        self.assertIn("words, ", m.calls[-2][1].split("<STEP_ROOM>")[1])
        self.assertTrue(any("D11" in n for n in r.notes), r.notes)

    def test_like_for_like_is_unchanged(self):
        r, m, info = self.go([critic("PASS")], method="category")
        self.assertEqual([s for s, _ in m.calls], ["decompose", "critic", "log", "category"])
        self.assertIn(self.WANT, (self.out / "sequence.json").read_text())
        self.assertNotIn("review", info)


if __name__ == "__main__":
    unittest.main()
