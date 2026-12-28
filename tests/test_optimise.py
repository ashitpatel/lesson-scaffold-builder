"""The code check on optimisation-stage edits, and merging accepted edits back."""

import copy
import json
import re
import unittest
from pathlib import Path

from lsb import optimise as opt
from lsb import validate as v

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = json.loads((ROOT / "tests/fixtures/example-persuasive-valid.json").read_text(encoding="utf-8"))
BEFORE = EXAMPLE["mls_units"][1]


def prompt_example():
    """The worked output in prompts/30-connected-learning.md."""
    text = (ROOT / "prompts/30-connected-learning.md").read_text(encoding="utf-8")
    return json.loads(re.findall(r"```json\n(.*?)```", text, re.S)[-1])


def abstain():
    return {"mls_id": BEFORE["mls_id"], "decision": "ABSTAIN", "reason": "r", "credit": [],
            "unit": copy.deepcopy(BEFORE), "changes": [], "deferred": []}


def modified(step=2, card="CL-04"):
    out = abstain()
    out["decision"] = "APPLY"
    out["unit"]["tasks"][step - 1]["action"] += " Add each draft to a class folder."
    out["changes"] = [{"step": step, "change": "modified", "replaces_step": step, "card": card, "summary": "s"}]
    return out


def problems(result):
    return opt.check_unit_edit(BEFORE, result)


class Accepted(unittest.TestCase):
    def test_prompt_example_passes_the_check(self):
        self.assertEqual(problems(prompt_example()), [])

    def test_prompt_example_merged_passes_every_code_check(self):
        ex = prompt_example()
        merged = opt.merge(EXAMPLE, {ex["mls_id"]: ex["unit"]})
        report = v.validate(merged)
        self.assertTrue(report.passed, v.format_text(report))
        self.assertEqual(len(merged["mls_units"][1]["tasks"]), 5)
        self.assertEqual(merged["mls_units"][0], EXAMPLE["mls_units"][0])
        self.assertEqual(len(EXAMPLE["mls_units"][1]["tasks"]), 4, "merge must not change its input")

    def test_abstain_unchanged(self):
        self.assertEqual(problems(abstain()), [])

    def test_modified_step_with_replaces_step(self):
        self.assertEqual(problems(modified()), [])

    def test_modified_plus_added(self):
        out = modified()
        out["unit"]["tasks"].append({"step": 5, "role": "Lead_Educator", "action": "Show the letters to another class."})
        out["changes"].append({"step": 5, "change": "added", "replaces_step": None, "card": "CL-05", "summary": "s"})
        self.assertEqual(problems(out), [])


class Rejected(unittest.TestCase):
    def assertProblem(self, result, fragment):
        found = problems(result)
        self.assertTrue(any(fragment in p for p in found), found)

    def test_abstain_with_edits(self):
        out = modified()
        out["decision"] = "ABSTAIN"
        self.assertProblem(out, "ABSTAIN but the steps changed")

    def test_apply_without_changes(self):
        out = abstain()
        out["decision"] = "APPLY"
        self.assertProblem(out, "APPLY but 'changes' is empty")

    def test_wrong_unit(self):
        out = abstain()
        out["mls_id"] = "MLS-PERSUADE-01"
        self.assertProblem(out, "mls_id is")

    def test_fixed_fields_cannot_change(self):
        for f, value in (("dependencies", []), ("duration_weeks", 4), ("macro_alignment", "x"), ("title", "x")):
            with self.subTest(field=f):
                out = modified()
                out["unit"][f] = value
                self.assertProblem(out, f"unit.{f} changed")

    def test_removed_step(self):
        out = modified()
        del out["unit"]["tasks"][3]
        self.assertProblem(out, "removed")

    def test_two_added_steps(self):
        out = abstain()
        out["decision"] = "APPLY"
        for s in (5, 6):
            out["unit"]["tasks"].append({"step": s, "role": "Lead_Educator", "action": f"Extra {s}."})
            out["changes"].append({"step": s, "change": "added", "replaces_step": None, "card": "CL-05", "summary": "s"})
        self.assertProblem(out, "2 steps added")

    def test_unlogged_change(self):
        out = modified()
        out["changes"] = []
        out["unit"]["tasks"][0]["action"] += " Also this."
        self.assertProblem(out, "step 1 differs from every original step but has no change entry")

    def test_role_change_counts_as_a_change(self):
        out = modified()
        out["unit"]["tasks"][2]["role"] = "Lead_Educator"
        self.assertProblem(out, "step 3 differs")

    def test_change_logged_on_an_exact_copy(self):
        out = modified()
        out["changes"].append({"step": 1, "change": "modified", "replaces_step": 1, "card": "CL-04", "summary": "s"})
        self.assertProblem(out, "exact copy")

    def test_replaces_a_kept_step(self):
        out = modified()
        out["changes"][0]["replaces_step"] = 1
        self.assertProblem(out, "kept or already replaced")

    def test_reordered_steps(self):
        out = abstain()
        out["decision"] = "APPLY"
        tasks = out["unit"]["tasks"]
        tasks[1], tasks[2] = tasks[2], tasks[1]
        tasks[1]["step"], tasks[2]["step"] = 2, 3
        tasks[2]["action"] += " Then swap."
        out["changes"] = [{"step": 3, "change": "modified", "replaces_step": 2, "card": "CL-02", "summary": "s"}]
        self.assertProblem(out, "reordered")

    def test_unknown_card(self):
        self.assertProblem(modified(card="EB-01"), "unknown card")

    def test_three_cards(self):
        out = modified(step=1, card="CL-01")
        for step, card in ((2, "CL-02"), (3, "CL-03")):
            out["unit"]["tasks"][step - 1]["action"] += " More."
            out["changes"].append({"step": step, "change": "modified", "replaces_step": step, "card": card, "summary": "s"})
        self.assertProblem(out, "3 cards applied")

    def test_user_limits_tighten_cards_and_added_steps(self):
        out = modified(step=1, card="CL-01")
        out["unit"]["tasks"][1]["action"] += " More."
        out["changes"].append({"step": 2, "change": "modified", "replaces_step": 2, "card": "CL-02", "summary": "s"})
        self.assertEqual(opt.check_unit_edit(BEFORE, out), [])
        found = opt.check_unit_edit(BEFORE, out, opt.CL_CARDS, max_cards=1)
        self.assertTrue(any("at most 1" in p for p in found), found)
        out["unit"]["tasks"].append({"step": 5, "role": "Lead_Educator", "action": "An added step."})
        out["changes"].append({"step": 5, "change": "added", "replaces_step": None, "card": "CL-01", "summary": "s"})
        found = opt.check_unit_edit(BEFORE, out, opt.CL_CARDS, max_added=0)
        self.assertTrue(any("at most 0" in p for p in found), found)

    def test_user_allowlist_rejects_other_stage_cards(self):
        found = opt.check_unit_edit(BEFORE, modified(), ("CL-02",))
        self.assertTrue(any("unknown card" in p for p in found), found)

    def test_garbage(self):
        for result in (None, [], {"mls_id": BEFORE["mls_id"]}, {**abstain(), "changes": "none"},
                       {**abstain(), "unit": {**BEFORE, "tasks": [1, 2]}}):
            with self.subTest(result=result):
                self.assertTrue(problems(result))


class PbExample(unittest.TestCase):
    FIXTURE = json.loads((ROOT / "tests/fixtures/example-percent-valid.json").read_text(encoding="utf-8"))

    def example(self):
        text = (ROOT / "prompts/31-participatory-budgeting.md").read_text(encoding="utf-8")
        return json.loads(re.findall(r"```json\n(.*?)```", text, re.S)[-1])

    def test_fixture_passes_every_code_check(self):
        self.assertTrue(v.validate(self.FIXTURE).passed)

    def test_prompt_example_passes_the_check_with_pb_cards_only(self):
        before = self.FIXTURE["mls_units"][1]
        self.assertEqual(opt.check_unit_edit(before, self.example(), opt.PB_CARDS), [])
        self.assertTrue(any("unknown card" in p for p in opt.check_unit_edit(before, self.example(), opt.CL_CARDS)))

    def test_prompt_example_merged_passes_every_code_check(self):
        ex = self.example()
        report = v.validate(opt.merge(self.FIXTURE, {ex["mls_id"]: ex["unit"]}))
        self.assertTrue(report.passed, v.format_text(report))


class EbExample(unittest.TestCase):
    FIXTURE = PbExample.FIXTURE

    def example(self):
        text = (ROOT / "prompts/25-evidence-based.md").read_text(encoding="utf-8")
        return json.loads(re.findall(r"```json\n(.*?)```", text, re.S)[-1])

    def test_prompt_example_passes_the_check_with_eb_cards(self):
        self.assertEqual(opt.check_unit_edit(self.FIXTURE["mls_units"][0], self.example(), opt.EB_CARDS), [])

    def test_prompt_example_merged_passes_every_code_check(self):
        ex = self.example()
        report = v.validate(opt.merge(self.FIXTURE, {ex["mls_id"]: ex["unit"]}))
        self.assertTrue(report.passed, v.format_text(report))


class Trace(unittest.TestCase):
    TRACE = [{"mls_id": "MLS-PERSUADE-02", "step": s, "source_locator": f"para {s}"} for s in range(1, 5)]

    def test_added_step_traces_to_its_card(self):
        trace = opt.unit_trace(BEFORE, prompt_example(), self.TRACE)
        self.assertEqual(trace[:4], self.TRACE)
        self.assertEqual(trace[4], {"mls_id": "MLS-PERSUADE-02", "step": 5, "card": "CL-05", "change": "added"})

    def test_modified_step_keeps_its_source_and_adds_the_card(self):
        trace = opt.unit_trace(BEFORE, modified(), self.TRACE)
        step2 = [e for e in trace if e["step"] == 2]
        self.assertEqual(step2, [self.TRACE[1], {"mls_id": "MLS-PERSUADE-02", "step": 2, "card": "CL-04",
                                                 "change": "modified"}])

    def split(self, moved):
        """Step 2 rewritten, with `moved` logged as an added step after it."""
        out = modified()
        out["unit"]["tasks"].insert(2, {"step": 3, "role": "Lead_Educator", "action": moved})
        for n, t in enumerate(out["unit"]["tasks"], start=1):
            t["step"] = n
        out["changes"].append({"step": 3, "change": "added", "replaces_step": None, "card": "CL-04", "summary": "s"})
        return [e for e in opt.unit_trace(BEFORE, out, self.TRACE) if e["step"] == 3]

    def test_a_step_split_off_a_rewritten_one_keeps_its_source(self):
        moved = BEFORE["tasks"][1]["action"].split(". ", 1)[1]
        self.assertEqual(self.split(moved), [
            {**self.TRACE[1], "step": 3}, {"mls_id": "MLS-PERSUADE-02", "step": 3, "card": "CL-04", "change": "split"}])

    def test_new_or_repeated_wording_is_not_a_split(self):
        for moved in ("Tie the finished letters into one class book.",  # new
                      BEFORE["tasks"][2]["action"] + " Then stop.",  # step 3 is kept whole, so nothing moved
                      "Stop."):  # too short to compare
            with self.subTest(moved=moved):
                self.assertEqual([e.get("change") for e in self.split(moved)], ["added"])

    def test_the_routine_is_named(self):
        out = modified()
        out["changes"][0]["routine"] = "uptake-moves"
        self.assertEqual([e["routine"] for e in opt.unit_trace(BEFORE, out, self.TRACE) if "routine" in e], ["uptake-moves"])

    def test_merge_trace_replaces_only_the_retraced_unit(self):
        other = {"mls_id": "MLS-PERSUADE-01", "step": 1, "source_locator": "intro"}
        merged = opt.merge_trace([other] + self.TRACE, {"MLS-PERSUADE-02": [{"mls_id": "MLS-PERSUADE-02", "step": 1}]})
        self.assertEqual(merged, [other, {"mls_id": "MLS-PERSUADE-02", "step": 1}])


class Repair(unittest.TestCase):
    def full(self):
        return {"sequence": copy.deepcopy(EXAMPLE), "source_trace": [],
                "environment_assumptions": [{"mls_id": "MLS-PERSUADE-01", "assumes": "a", "if_not": "b"}]}

    def test_locations(self):
        self.assertEqual(opt.locations("mls_units[2].tasks[3], mls_units[2].tasks[4]"),
                         [("task", 2, 3), ("task", 2, 4)])
        self.assertEqual(opt.locations("mls_units[1] (MLS-X-02).tasks[0]"), [("task", 1, 0)])
        self.assertEqual(opt.locations("mls_units[1].macro_alignment"), [("field", 1, "macro_alignment")])
        self.assertEqual(opt.locations("mls_units[0]"), [("unit", 0)])
        self.assertEqual(opt.locations("environment_assumptions[3]"), [("assumption", 3)])
        self.assertEqual(opt.locations("$.macro_objective"), [])

    def test_flagged_step_and_fallback_may_change(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][1]["tasks"][2]["action"] = "fixed"
        after["environment_assumptions"][0]["if_not"] = "fixed"
        issues = [{"where": "mls_units[1].tasks[2]"}, {"where": "environment_assumptions[0]"}]
        self.assertEqual(opt.check_repair(before, after, issues), [])

    def test_unflagged_changes_are_rejected(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][0]["tasks"][0]["action"] = "x"
        after["sequence"]["mls_units"][0]["duration_weeks"] = 3
        after["environment_assumptions"][0]["if_not"] = "x"
        found = opt.check_repair(before, after, [{"where": "mls_units[1].tasks[2]"}])
        self.assertEqual(len(found), 3, found)

    def test_a_repaired_units_fallbacks_may_follow_its_step(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][0]["tasks"][2]["action"] = "fixed"
        after["environment_assumptions"][0]["if_not"] = "updated to match"
        self.assertEqual(opt.check_repair(before, after, [{"where": "mls_units[0].tasks[2]"}]), [])
        after["environment_assumptions"][0]["mls_id"] = "MLS-PERSUADE-02"
        self.assertTrue(opt.check_repair(before, after, [{"where": "mls_units[0].tasks[2]"}]))

    def test_steps_and_units_are_edited_in_place(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][1]["tasks"].append({"step": 5, "role": "Lead_Educator", "action": "x"})
        self.assertTrue(any("edits steps in place" in p for p in
                            opt.check_repair(before, after, [{"where": "mls_units[1]"}])))
        after = self.full()
        after["sequence"]["mls_units"].pop()
        self.assertTrue(any("same units" in p for p in opt.check_repair(before, after, [])))

    def split(self, before, i, j, *halves):
        after = copy.deepcopy(before)
        tasks = after["sequence"]["mls_units"][i]["tasks"]
        tasks[j:j + 1] = [{**tasks[j], "action": h} for h in halves]
        return after

    def test_an_overloaded_step_may_be_split(self):
        before = self.full()
        unit = before["sequence"]["mls_units"][1]
        uid, n = unit["mls_id"], len(unit["tasks"])
        unit["tasks"][3]["action"] = "Use the notes from step 1 and the chart from steps 2 and 3."
        before["environment_assumptions"] = [{"mls_id": uid, "assumes": "a", "if_not": "Skip step 4."}]
        before["source_trace"] = [{"mls_id": uid, "step": s, "source_locator": f"§{s}"} for s in range(1, n + 1)]
        before["source_trace"].append({"mls_id": uid, "step": 2, "card": "EB-04", "change": "modified"})
        issues = [{"check": "G02", "where": "mls_units[1].tasks[1]"}, {"check": "G17", "where": "mls_units[1].tasks[2]"}]
        after = self.split(before, 1, 1, "First half.", "Second half.")
        self.assertEqual(opt.check_repair(before, after, issues, 7), [])
        splits = opt.split_origins(before["sequence"], after["sequence"], issues, 7)
        self.assertEqual(splits, {1: [0, 1, 1, *range(2, n)]})
        out, moved = opt.apply_splits(before, after, issues, splits)
        tasks = out["sequence"]["mls_units"][1]["tasks"]
        self.assertEqual([t["step"] for t in tasks], list(range(1, n + 2)))
        self.assertEqual(tasks[4]["action"], "Use the notes from step 1 and the chart from steps 2 and 4.")
        self.assertEqual(out["environment_assumptions"][0]["if_not"], "Skip step 5.")
        self.assertEqual([i["where"] for i in moved], ["mls_units[1].tasks[1]", "mls_units[1].tasks[3]"])
        self.assertEqual([(e["step"], e["source_locator"]) for e in out["source_trace"] if "source_locator" in e][:4],
                         [(1, "§1"), (2, "§2"), (3, "§2"), (4, "§3")])
        self.assertEqual([e["step"] for e in out["source_trace"] if e.get("card")], [2, 3])

    def test_a_split_needs_a_flag_room_and_unchanged_neighbours(self):
        before = self.full()
        after = self.split(before, 1, 1, "First half.", "Second half.")
        flagged = [{"check": "G02", "where": "mls_units[1].tasks[1]"}]
        in_place = lambda *a: any("edits steps in place" in p for p in opt.check_repair(before, after, *a))
        self.assertTrue(in_place(flagged))  # localized cards: no splits
        self.assertTrue(in_place(flagged, len(before["sequence"]["mls_units"][1]["tasks"])))
        self.assertTrue(in_place([{"check": "G17", "where": "mls_units[1].tasks[1]"}], 7))
        after["sequence"]["mls_units"][1]["tasks"][3]["action"] = "Sneaky change."
        self.assertEqual(opt.check_repair(before, after, flagged, 7),
                         ["mls_units[1].tasks[3] changed but no issue points at it"])

    def test_the_step_that_was_split_is_told_from_one_that_was_reworded(self):
        before = self.full()
        tasks = before["sequence"]["mls_units"][1]["tasks"]
        tasks[1]["action"] = "Name the parts of the food web. Draw the arrows between the animals."
        tasks[2]["action"] = "Every pair counts the insects in the square and writes the total."
        after = self.split(before, 1, 2, "Every pair counts the insects.", "Pairs write the total for the square.")
        after["sequence"]["mls_units"][1]["tasks"][1]["action"] = "Name the parts of the food web."
        issues = [{"check": "G02", "where": "mls_units[1].tasks[1], mls_units[1].tasks[2]"}]
        self.assertEqual(opt.split_origins(before["sequence"], after["sequence"], issues, 7)[1][:4], [0, 1, 2, 2])

    def test_whole_unit_flag_allows_its_fields_and_steps(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][1]["macro_alignment"] = "x"
        after["sequence"]["mls_units"][1]["tasks"][0]["action"] = "x"
        self.assertEqual(opt.check_repair(before, after, [{"where": "mls_units[1]"}]), [])

    def test_alignment_flag_allows_that_units_steps_in_place(self):
        before, after = self.full(), self.full()
        issues = [{"where": "mls_units[1].macro_alignment"}]
        after["sequence"]["mls_units"][1]["macro_alignment"] = "x"
        after["sequence"]["mls_units"][1]["tasks"][2]["action"] = "x"
        self.assertEqual(opt.check_repair(before, after, issues), [])
        after["sequence"]["mls_units"][0]["tasks"][0]["action"] = "another unit"
        after["sequence"]["mls_units"][1]["title"] = "x"
        self.assertEqual(len(opt.check_repair(before, after, issues)), 2)
        after = self.full()
        after["sequence"]["mls_units"][1]["tasks"].append({"step": 5, "role": "Lead_Educator", "action": "x"})
        self.assertTrue(any("edits steps in place" in p for p in opt.check_repair(before, after, issues)))

    def test_steps_the_fix_names_may_change_too(self):
        seq = self.full()["sequence"]
        uid = seq["mls_units"][0]["mls_id"]
        named = lambda fix: opt.fix_locations({"where": "mls_units[1].tasks[1]", "fix": fix}, seq)
        self.assertEqual(named("In mls_units[1].tasks[1], say X. In mls_units[1].tasks[2], say Y."),
                         {("task", 1, 1), ("task", 1, 2)})
        self.assertEqual(named("Move it to the end of step 3."), {("task", 1, 2)})
        self.assertEqual(named(f"Match {uid} steps 1–3."), {("task", 0, 0), ("task", 0, 1), ("task", 0, 2)})
        self.assertEqual(named("Reword it; keep step 3 unchanged. Step 4 already says so."), set())
        self.assertEqual(named("The name in mls_units[1].tasks[2] can stay. Rewrite mls_units[0]."), set())

        before, after = self.full(), self.full()
        for j in (1, 2):
            after["sequence"]["mls_units"][1]["tasks"][j]["action"] = "fixed"
        issue = {"where": "mls_units[1].tasks[1]", "fix": "Reword step 2 and use the same words in step 3."}
        self.assertEqual(opt.check_repair(before, after, [issue]), [])
        after["sequence"]["mls_units"][1]["tasks"][3]["action"] = "Sneaky change."
        self.assertEqual(opt.check_repair(before, after, [issue]),
                         ["mls_units[1].tasks[3] changed but no issue points at it"])

    def test_dependencies_flag_allows_the_recall_opener_only(self):
        before, after = self.full(), self.full()
        after["sequence"]["mls_units"][1]["dependencies"] = ["MLS-PERSUADE-01"]
        after["sequence"]["mls_units"][1]["tasks"][0]["action"] = "Recall from MLS-PERSUADE-01: x"
        self.assertEqual(opt.check_repair(before, after, [{"where": "mls_units[1].dependencies"}]), [])
        after["sequence"]["mls_units"][1]["tasks"][1]["action"] = "x"
        found = opt.check_repair(before, after, [{"where": "mls_units[1].dependencies"}])
        self.assertEqual(len(found), 1, found)
        self.assertIn("tasks[1]", found[0])


class RoutineGates(unittest.TestCase):
    METHODS = {"method_opt_in": ["tutoring", "uptake", "mapping", "udl"],
               "sessions_per_week": 3, "tutor_staff": True,
               "classroom_devices": "none", "classroom_internet": False, "home_access": "few"}

    def gated(self, routine, card, methods):
        out = modified(card=card)
        out["changes"][0]["routine"] = routine
        cards = opt.EB_CARDS if card.startswith("EB") else opt.CL_CARDS
        return opt.check_unit_edit(BEFORE, out, cards, methods=methods)

    def test_opted_in_routines_pass(self):
        for routine, card in (("uptake-moves", "EB-04"), ("udl-choice", "EB-05"),
                              ("nssa-tutoring", "CL-02"), ("civic-mapping", "CL-03")):
            with self.subTest(routine=routine):
                self.assertEqual(self.gated(routine, card, self.METHODS), [])

    def test_content_fit_routines_need_no_opt_in(self):
        methods = {**self.METHODS, "method_opt_in": []}
        for routine, card in (("uptake-moves", "EB-04"), ("udl-choice", "EB-05"),
                              ("civic-mapping", "CL-03")):
            with self.subTest(routine=routine):
                self.assertEqual(self.gated(routine, card, methods), [])
                self.assertEqual(self.gated(routine, card, None), [])

    def test_tutoring_without_opt_in_is_blocked(self):
        methods = {**self.METHODS, "method_opt_in": []}
        found = self.gated("nssa-tutoring", "CL-02", methods)
        self.assertTrue(any("below threshold" in p and "method_opt_in" in p for p in found), found)

    def test_tutoring_needs_dosage_and_tutor(self):
        methods = {**self.METHODS, "sessions_per_week": 2, "tutor_staff": False}
        found = self.gated("nssa-tutoring", "CL-02", methods)
        self.assertTrue(any("sessions_per_week is 2" in p for p in found), found)
        self.assertTrue(any("no consistent tutor" in p for p in found), found)

    def test_gated_routine_without_answers_is_blocked(self):
        out = modified(card="CL-02")
        out["changes"][0]["routine"] = "nssa-tutoring"
        found = opt.check_unit_edit(BEFORE, out, opt.CL_CARDS)
        self.assertTrue(any("methodology answers unavailable" in p for p in found), found)

    def test_unknown_routine_and_wrong_host_fail(self):
        out = modified(card="EB-04")
        out["changes"][0]["routine"] = "roar-screening"
        self.assertTrue(any("unknown routine" in p
                            for p in opt.check_unit_edit(BEFORE, out, opt.EB_CARDS, methods=self.METHODS)))
        out["changes"][0]["routine"] = "uptake-moves"
        out["changes"][0]["card"] = "EB-03"
        found = opt.check_unit_edit(BEFORE, out, opt.EB_CARDS, methods=self.METHODS)
        self.assertTrue(any("belongs on EB-04" in p for p in found), found)


class StanfordGates(unittest.TestCase):
    METHODS = {"method_opt_in": ["roar", "ai"], "sessions_per_week": 1, "tutor_staff": False,
               "classroom_devices": "one-per-student", "classroom_internet": True,
               "home_access": "few", "grade_band": "Primary", "time_block_minutes": 45}

    def st_reply(self, card="ST-01", marker=True):
        out = modified(card=card)
        if marker:
            out["unit"]["tasks"][1]["action"] += " (needs: one browser device per student + internet.)"
        return out

    def gated(self, result, methods):
        return opt.check_unit_edit(BEFORE, result, opt.ST_CARDS, methods=methods)

    def test_passing_inventory_with_marker_passes(self):
        self.assertEqual(self.gated(self.st_reply(), self.METHODS), [])

    def test_missing_marker_fails(self):
        found = self.gated(self.st_reply(marker=False), self.METHODS)
        self.assertTrue(any("(needs:" in p for p in found), found)

    def test_failing_inventory_fails(self):
        methods = {**self.METHODS, "classroom_devices": "none", "grade_band": "Middle"}
        found = self.gated(self.st_reply(), methods)
        self.assertTrue(any("one browser device per student" in p for p in found), found)
        self.assertTrue(any("Primary grade band" in p for p in found), found)

    def test_no_answers_blocks(self):
        found = self.gated(self.st_reply(), None)
        self.assertTrue(any("methodology answers unavailable" in p for p in found), found)


if __name__ == "__main__":
    unittest.main()
