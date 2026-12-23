"""Locale handling: log/proposal checks, review, apply, keep-mode plumbing."""

import json
import unittest

from lsb import ask
from lsb import locale as loc
from lsb import run
from lsb import validate as v


def sequence():
    return {"macro_objective": "m", "global_context": "g", "mls_units": [
        {"mls_id": "U1", "tasks": [
            {"action": "Buy paper at the local market."},
            {"action": "Count coins from the market trip."}]},
        {"mls_id": "U2", "tasks": [{"action": "Read the story."}]}]}


def log():
    return [
        {"original": "Kariakoo market", "generic": "the local market", "category": "market"},
        {"original": "shillings", "generic": "coins", "category": "currency"},
        {"original": "trader story", "generic": None, "category": "story"},
    ]


class Texts(unittest.TestCase):
    def test_generalize_rule_is_the_old_generic_labels_line(self):
        self.assertIn("context-neutral names", loc.locale_rule("generalize"))
        self.assertIn("context-neutral names", loc.locale_rule("relocalize"))

    def test_scope_with_approved_terms_lists_exceptions(self):
        scope = loc.locale_scope("generalize", ["suomi (Finnish)", "chimanga"])
        self.assertIn("suomi (Finnish)", scope)
        self.assertIn("chimanga", scope)
        self.assertIn("G09", scope)
        plain = loc.locale_scope("generalize")
        self.assertNotIn("suomi", plain)

    def test_keep_rule_and_scope_cover_names_objects_stories(self):
        self.assertIn("stories", loc.locale_rule("keep"))
        self.assertIn("Do not file G09", loc.locale_scope("keep"))
        self.assertIn("G09 applies", loc.locale_scope("generalize"))


class ShapeChecks(unittest.TestCase):
    def test_locale_log_accepts_empty_and_full(self):
        self.assertEqual(loc.check_locale_log({"locale_log": []}), [])
        self.assertEqual(loc.check_locale_log({"locale_log": log()}), [])
        self.assertEqual(len(loc.check_locale_log({})), 1)
        found = loc.check_locale_log({"locale_log": [{"original": "x"}]})
        self.assertTrue(any("category" in p for p in found), found)

    def test_locale_log_checks_drop_reason(self):
        good = {"locale_log": [{"original": "x", "category": "market",
                                "generic": None, "drop_reason": "locale"}]}
        self.assertEqual(loc.check_locale_log(good), [])
        good["locale_log"][0]["drop_reason"] = "withheld"
        self.assertEqual(loc.check_locale_log(good), [])
        good["locale_log"][0]["drop_reason"] = None
        self.assertEqual(loc.check_locale_log(good), [])
        del good["locale_log"][0]["drop_reason"]
        self.assertEqual(loc.check_locale_log(good), [])
        bad = {"locale_log": [{"original": "x", "category": "market",
                               "drop_reason": "sometimes"}]}
        self.assertTrue(any("drop_reason" in p for p in loc.check_locale_log(bad)))

    def test_proposals_check_ids_and_text(self):
        good = {"proposals": [{"id": 0, "proposed": "Kisumu market"},
                              {"id": 1, "proposed": "shillings"}]}
        self.assertEqual(loc.check_proposals(good, 3), [])
        self.assertEqual(len(loc.check_proposals({}, 3)), 1)
        bad = {"proposals": [{"id": 0, "proposed": "x"}, {"id": 0, "proposed": "y"}]}
        self.assertTrue(loc.check_proposals(bad, 3))
        bad = {"proposals": [{"id": 5, "proposed": "x"}]}
        self.assertTrue(loc.check_proposals(bad, 3))
        bad = {"proposals": [{"id": 0, "proposed": "  "}]}
        self.assertTrue(loc.check_proposals(bad, 3))


class Additions(unittest.TestCase):
    ADD = {"unit": "U1", "step": 1, "anchor": "the local market",
           "addition": "in Kisumu", "reason": "names the district market"}

    def sequence(self):
        return {"mls_units": [
            {"mls_id": "U1", "tasks": [
                {"step": 1, "action": "Buy paper at the local market, then return to the local market."},
                {"step": 2, "action": "Count coins."}]},
            {"mls_id": "U2", "tasks": [{"step": 1, "action": "Read."}]}]}

    def test_check_accepts_good_rejects_bad(self):
        self.assertEqual(loc.check_additions({"additions": [dict(self.ADD)]}), [])
        self.assertEqual(loc.check_additions({"additions": []}), [])
        self.assertTrue(loc.check_additions({}))
        self.assertTrue(loc.check_additions({"additions": [{"unit": "U1"}]}))

    def test_choices_keyed_by_position_default_to_addition(self):
        (c,) = loc.addition_choices([dict(self.ADD)])
        self.assertEqual(c.key, "locale_add_0")
        self.assertEqual(c.default, "in Kisumu")
        self.assertTrue(c.free_text)
        self.assertIn("U1 step 1", c.question)

    def test_inserts_after_anchor_first_occurrence_only(self):
        out, notes = loc.apply_additions(self.sequence(), [dict(self.ADD)], {0: "in Kisumu"})
        action = out["mls_units"][0]["tasks"][0]["action"]
        self.assertIn("the local market in Kisumu, then return to the local market.", action)
        self.assertEqual(action.count("in Kisumu"), 1)
        self.assertTrue(any("added to U1 step 1" in n for n in notes), notes)
        # original untouched
        self.assertNotIn("Kisumu", str(self.sequence()))

    def test_adds_missing_space_and_reports_missing_targets(self):
        add = dict(self.ADD, addition="fresh")
        out, _ = loc.apply_additions(self.sequence(), [add], {0: "fresh"})
        self.assertIn("market fresh, then", out["mls_units"][0]["tasks"][0]["action"])
        for bad in (dict(self.ADD, unit="UX"),
                    dict(self.ADD, step=9),
                    dict(self.ADD, anchor="nowhere")):
            _, notes = loc.apply_additions(self.sequence(), [bad], {0: "x"})
            self.assertTrue(any("skipped" in n for n in notes), notes)


class Review(unittest.TestCase):
    def test_choices_default_to_proposed_with_free_text(self):
        props = [{"id": 0, "proposed": "Kisumu market", "reason": "r"},
                 {"id": 1, "proposed": "shillings", "reason": "r"}]
        choices = loc.review_choices(props, log())
        self.assertEqual([c.key for c in choices], ["locale_0", "locale_1"])
        self.assertEqual(choices[0].default, "Kisumu market")
        self.assertTrue(choices[0].free_text)
        self.assertIn("Kariakoo", choices[0].question)

    def test_file_answers_accept_custom_skip_and_default(self):
        import json
        import tempfile
        props = [{"id": 0, "proposed": "Kisumu market", "reason": "r"},
                 {"id": 1, "proposed": "shillings", "reason": "r"}]
        choices = loc.review_choices(props, log())
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"locale_0": "My town market", "locale_1": ""}, f)
            path = f.name
        prompter = ask.FilePrompter(path)
        self.assertEqual(prompter.ask(choices[0]), "My town market")
        self.assertEqual(prompter.ask(choices[1]), "")
        self.assertEqual(ask.DefaultPrompter().ask(choices[0]), "Kisumu market")


class RoleMap(unittest.TestCase):
    NOTES = "Students say the older   Tuition friends offer it first."

    def role_map(self, topic=None, **option):
        o = {"proposed": "a tuition friend", "basis": "user_notes",
             "quote": "older tuition friends", "reason": "same trust", **option}
        return {"sensitive_topic": topic, "mappings": [
            {"id": 0, "replaces": log()[0]["generic"],
             "function": "A trusted older peer makes the offer.", "options": [o]}]}

    def test_check_accepts_good_and_empty(self):
        self.assertEqual(loc.check_role_map(self.role_map(), 3), [])
        self.assertEqual(loc.check_role_map({"sensitive_topic": "drugs", "mappings": []}, 3), [])

    def test_check_rejects_bad_shapes(self):
        no_topic = self.role_map()
        del no_topic["sensitive_topic"]
        no_function = self.role_map()
        no_function["mappings"][0]["function"] = " "
        repeated = self.role_map()
        repeated["mappings"] *= 2
        too_many = self.role_map()
        too_many["mappings"][0]["options"] *= loc.MAX_ROLE_OPTIONS + 1
        none = self.role_map()
        none["mappings"][0]["options"] = []
        for bad in ({}, no_topic, no_function, repeated, too_many, none,
                    self.role_map(topic=" "), self.role_map(topic=False),
                    self.role_map(proposed=" "), self.role_map(basis="research")):
            with self.subTest(bad=bad):
                self.assertTrue(loc.check_role_map(bad, 3))
        self.assertTrue(loc.check_role_map(self.role_map(), 0))

    def test_quote_must_be_in_the_notes(self):
        (m,), notes = loc.settle_role_map(self.role_map(), log(), self.NOTES)
        self.assertEqual((m["options"][0]["basis"], notes), ("user_notes", []))
        for quote in ("cousins offer it", None, "", "it"):
            with self.subTest(quote=quote):
                (m,), notes = loc.settle_role_map(self.role_map(quote=quote), log(), self.NOTES)
                self.assertEqual(m["options"][0]["basis"], "ai_guess")
                self.assertIsNone(m["options"][0]["quote"])
                self.assertTrue(any("relabelled" in n for n in notes), notes)

    def test_sensitive_topic_needs_locale_notes(self):
        mappings, notes = loc.settle_role_map(self.role_map("drugs"), log(), "  ")
        self.assertEqual(mappings, [])
        self.assertTrue(any("withheld" in n for n in notes), notes)
        mappings, _ = loc.settle_role_map(self.role_map("drugs"), log(), self.NOTES)
        self.assertEqual(len(mappings), 1)

    def test_dropped_items_are_not_mapped_back_in(self):
        rm = self.role_map()
        rm["mappings"][0]["id"] = 2
        mappings, notes = loc.settle_role_map(rm, log(), self.NOTES)
        self.assertEqual(mappings, [])
        self.assertTrue(any("not mapped" in n for n in notes), notes)

    def test_a_mapping_whose_id_slipped_is_dropped(self):
        for replaces in (log()[1]["generic"], None):
            rm = self.role_map()
            rm["mappings"][0]["replaces"] = replaces
            mappings, notes = loc.settle_role_map(rm, log(), self.NOTES)
            self.assertEqual(mappings, [])
            self.assertTrue(any("written for" in n for n in notes), notes)

    def test_an_ai_guess_is_shown_but_never_the_default(self):
        rm = self.role_map(basis="ai_guess", quote=None)
        mappings, _ = loc.settle_role_map(rm, log(), "")
        (c,) = loc.role_choices(mappings, log())
        self.assertEqual((c.key, c.default), ("locale_0", ""))
        self.assertIn("AI guess", c.options[0][2])
        self.assertIn("A trusted older peer", c.context)

        rm["mappings"][0]["options"] += self.role_map(proposed="a cousin")["mappings"][0]["options"]
        mappings, _ = loc.settle_role_map(rm, log(), self.NOTES)
        (c,) = loc.role_choices(mappings, log())
        self.assertEqual(c.default, "a cousin")
        self.assertEqual([o[0] for o in c.options], ["a tuition friend", "a cousin", ""])


class Situations(unittest.TestCase):
    NOTES = "The pressure here is exams, not sport."

    def seq(self):
        return {"mls_units": [{"mls_id": "U1", "tasks": [
            {"step": 1, "action": "A basketball player looks up to a cousin. The player tries a drug."},
            {"step": 2, "action": "After evening practice, a teammate makes an offer."}]}]}

    def role_map(self, topic=None, **option):
        o = {"proposed": "exams replace sport", "basis": "user_notes", "quote": "pressure here is exams",
             "edits": [{"find": "basketball player", "replace": "top student"}, {"find": "The player", "replace": "The student"},
                       {"find": "evening practice", "replace": "evening class"}, {"find": "teammate", "replace": "classmate"}], **option}
        return {"sensitive_topic": topic, "mappings": [],
                "situations": [{"now": "sport", "function": "carries the pressure", "options": [o]}]}

    def test_a_malformed_option_is_dropped_alone(self):
        good = self.role_map()["situations"][0]
        for bad in (self.role_map(edits=[]), self.role_map(edits=[{"find": "x", "replace": " "}]),
                    self.role_map(proposed=""), self.role_map(basis="x"), {"situations": ["x"]},
                    {"situations": [{"now": "n", "options": good["options"]}]}):
            with self.subTest(bad=bad):
                self.assertEqual(loc.check_role_map({**self.role_map(), **bad}, 0), [])
                found, notes = loc.settle_situations({**bad, "situations": bad["situations"][:1] + [good]},
                                                     self.NOTES, self.seq())
                self.assertEqual([s["id"] for s in found], [1])
                self.assertTrue(notes)
        twice = {**good, "options": good["options"] * 2}
        self.assertEqual(len(loc.settle_situations({"situations": [twice]}, self.NOTES, self.seq())[0][0]["options"]), 1)
        self.assertEqual(loc.settle_situations({"situations": None}, self.NOTES, self.seq())[0], [])
        many = {"situations": [good] * (loc.MAX_SITUATIONS + 1)}
        self.assertEqual(len(loc.settle_situations(many, self.NOTES, self.seq())[0]), loc.MAX_SITUATIONS)

    def test_edits_apply_together_without_touching_the_input(self):
        before = self.seq()
        fallback = [{"assumes": "evening practice happens", "if_not": "skip"}]
        out, out_a, missing = loc.apply_edits(before, self.role_map()["situations"][0]["options"][0]["edits"], fallback)
        text = " ".join(t["action"] for t in out["mls_units"][0]["tasks"])
        self.assertEqual(text, "A top student looks up to a cousin. The student tries a drug. "
                               "After evening class, a classmate makes an offer.")
        self.assertEqual((out_a[0]["assumes"], missing), ("evening class happens", ""))
        self.assertEqual(before, self.seq())

    def test_goals_change_with_the_steps(self):
        seq = {"macro_objective": "a first cigarette", "mls_units": [
            {"title": "The cigarette", "macro_alignment": "how a cigarette led on", "tasks": [{"action": "a cigarette"}]}]}
        for out in (loc.apply_edits(seq, [{"find": "cigarette", "replace": "vape"}])[0],
                    loc.apply_locale(seq, [{"original": "bidi", "generic": "cigarette"}], {0: "vape"})[0]):
            self.assertNotIn("cigarette", json.dumps(out))

    def test_additions_join_cleanly(self):
        for anchor, extra, want in (("Class 8", "(8º ano)", "In Class 8 (8º ano), he runs."),
                                    ("Class 8", ", at school,", "In Class 8, at school, he runs."),
                                    ("he", "often", "In Class 8, he often runs.")):
            seq = {"mls_units": [{"mls_id": "U", "tasks": [{"step": 1, "action": "In Class 8, he runs."}]}]}
            out, _ = loc.apply_additions(seq, [{"unit": "U", "step": 1, "anchor": anchor}], {0: extra})
            self.assertEqual(out["mls_units"][0]["tasks"][0]["action"], want)

    def test_one_edit_never_rewrites_another(self):
        seq = {"mls_units": [{"tasks": [{"action": "team bus; bus"}]}]}
        out, _, _ = loc.apply_edits(seq, [{"find": "bus", "replace": "van"}, {"find": "team bus", "replace": "school bus"}])
        self.assertEqual(out["mls_units"][0]["tasks"][0]["action"], "school bus; van")

    def test_a_missing_phrase_drops_the_whole_option(self):
        rm = self.role_map()
        rm["situations"][0]["options"][0]["edits"].append({"find": "hockey", "replace": "exam"})
        found, notes = loc.settle_situations(rm, self.NOTES, self.seq())
        self.assertEqual(found, [])
        self.assertTrue(any("hockey" in n for n in notes), notes)

    def test_default_needs_the_users_notes(self):
        for notes, want in ((self.NOTES, "exams replace sport"), ("Nothing about that.", "")):
            with self.subTest(notes=notes):
                found, _ = loc.settle_situations(self.role_map(), notes, self.seq())
                (c,) = loc.situation_choices(found)
                self.assertEqual((c.key, c.default, c.free_text), ("locale_situation_0", want, False))
                self.assertIn("'teammate' -> 'classmate'", c.context)

    def test_contacts_the_user_did_not_give_are_dropped(self):
        edits = [{"find": "basketball player", "replace": "caller to 1-800-555-0100"}]
        for notes, kept in ((self.NOTES, 0), (self.NOTES + " Ring 1 800 555 0100.", 1)):
            with self.subTest(notes=notes):
                self.assertEqual(len(loc.settle_situations(self.role_map(edits=edits), notes, self.seq())[0]), kept)
                mapped = {"sensitive_topic": None, "mappings": [{"id": 0, "replaces": "a local helpline", "function": "f", "options": [
                    {"proposed": "the helpline (1-800-555-0100)", "basis": "ai_guess", "quote": None}]}]}
                log = [{"original": "x", "generic": "a local helpline"}]
                self.assertEqual(len(loc.settle_role_map(mapped, log, notes)[0]), kept)
        for fine in ("grade 10", "in 2024", "8º ano", "www is a word"):
            self.assertIsNone(loc._invented_contact([fine], ""))
        self.assertEqual(loc._invented_contact(["see www.example.org"], ""), "www.example.org")

    def test_an_article_the_card_already_holds_is_not_doubled(self):
        for proposed, generic, want in (("a treatment programme", "de-addiction centre", "treatment programme"),
                                        ("the clinic", "the helpline", "the clinic"), ("athlete", "player", "athlete")):
            self.assertEqual(loc._article_fits(proposed, generic), want)

    def test_sensitive_topic_needs_locale_notes(self):
        self.assertEqual(loc.settle_situations(self.role_map("drugs"), "", self.seq())[0], [])


class Translation(unittest.TestCase):
    def seq(self):
        return {"macro_objective": "Learn maps.", "global_context": {"grade_band": "Middle"},
                "mls_units": [
                    {"mls_id": "U1", "title": "Home maps", "duration_weeks": 2,
                     "dependencies": [], "macro_alignment": "Maps homes.",
                     "tasks": [{"step": 1, "role": "Lead_Educator", "action": "Draw home."},
                               {"step": 2, "role": "Peer_Facilitator", "action": "Share maps."}]},
                    {"mls_id": "U2", "title": "Totals", "duration_weeks": 2,
                     "dependencies": ["U1"], "macro_alignment": "Adds up.",
                     "tasks": [{"step": 1, "role": "Lead_Educator", "action": "Count all."}]}]}

    def assump(self):
        return [{"mls_id": "U1", "assumes": "Paper around.", "if_not": "Use slates."}]

    def translated(self):
        seq = self.seq()
        seq["macro_objective"] = "Apprendre les cartes."
        for u in seq["mls_units"]:
            u["title"] += " (fr)"
            u["macro_alignment"] += " (fr)"
            for t in u["tasks"]:
                t["action"] += " (fr)"
        assump = [{"mls_id": "U1", "assumes": "Papier autour. (fr)", "if_not": "Ardoises. (fr)"}]
        note = {"heading": "Si un groupe est bloque.", "lines": ["Demandez.", "Essayez.", "Aidez."]}
        return {"sequence": seq, "assumptions": assump, "stuck_note": note}

    def test_good_translation_passes(self):
        self.assertEqual(loc.check_translation(self.seq(), self.assump(), self.translated()), [])

    def test_missing_note_passes_and_falls_back_to_english(self):
        good = self.translated()
        del good["stuck_note"]
        self.assertEqual(loc.check_translation(self.seq(), self.assump(), good), [])

    def test_malformed_note_fails(self):
        for bad_note in ({"heading": "", "lines": ["a"]},
                         {"heading": "H", "lines": []},
                         {"heading": "H", "lines": ["a", "  "]},
                         {"heading": "H"},
                         "note"):
            with self.subTest(note=bad_note):
                bad = self.translated()
                bad["stuck_note"] = bad_note
                self.assertTrue(any("stuck_note" in p for p in
                                    loc.check_translation(self.seq(), self.assump(), bad)))

    def test_bad_shapes_fail(self):
        before, assump = self.seq(), self.assump()
        self.assertTrue(loc.check_translation(before, assump, {}))
        self.assertTrue(loc.check_translation(before, assump, {"sequence": {}, "assumptions": []}))

    def test_structure_changes_fail(self):
        before, assump = self.seq(), self.assump()
        good = self.translated()
        dropped = {"sequence": {"mls_units": good["sequence"]["mls_units"][:1],
                                "macro_objective": "x", "global_context": {"grade_band": "Middle"}},
                   "assumptions": good["assumptions"]}
        self.assertTrue(loc.check_translation(before, assump, dropped))
        bad = self.translated()
        bad["sequence"]["mls_units"][0]["tasks"][0]["role"] = "Peer_Facilitator"
        self.assertTrue(any("role" in p for p in loc.check_translation(before, assump, bad)))
        bad = self.translated()
        bad["sequence"]["mls_units"][1]["dependencies"] = []
        self.assertTrue(loc.check_translation(before, assump, bad))
        bad = self.translated()
        bad["sequence"]["mls_units"][0]["tasks"][0]["action"] = "  "
        self.assertTrue(any("emptied" in p for p in loc.check_translation(before, assump, bad)))
        bad = self.translated()
        bad["assumptions"][0]["mls_id"] = "U9"
        self.assertTrue(loc.check_translation(before, assump, bad))

    def test_output_language_normalizes_english_away(self):
        self.assertIsNone(loc.output_language(""))
        self.assertIsNone(loc.output_language("  "))
        self.assertIsNone(loc.output_language("en"))
        self.assertIsNone(loc.output_language("English"))
        self.assertEqual(loc.output_language("French"), "French")
        self.assertEqual(loc.output_language("  fr "), "fr")

    def test_source_language_normalizes_english_away(self):
        self.assertIsNone(loc.source_language(""))
        self.assertIsNone(loc.source_language("en"))
        self.assertIsNone(loc.source_language("English"))
        self.assertEqual(loc.source_language("French"), "French")

    def test_check_intake(self):
        self.assertEqual(loc.check_intake("L'eau.", {"source_text": "Water."}), [])
        self.assertTrue(loc.check_intake("L'eau.", {}))
        self.assertTrue(loc.check_intake("L'eau.", {"source_text": "  "}))
        self.assertTrue(loc.check_intake("L'eau.", {"source_text": "L'eau."}))


class Apply(unittest.TestCase):
    def test_replaces_in_actions_and_assumptions(self):
        assumptions = [{"assumes": "paper from the local market", "if_not": "use coins"}]
        out, out_a, notes = loc.apply_locale(sequence(), log(), {0: "Kisumu market", 1: "tokens"}, assumptions)
        text = out["mls_units"][0]["tasks"][0]["action"]
        self.assertIn("Kisumu market", text)
        self.assertNotIn("the local market", text)
        self.assertIn("tokens", out["mls_units"][0]["tasks"][1]["action"])
        self.assertIn("Kisumu market", out_a[0]["assumes"])
        self.assertIn("tokens", out_a[0]["if_not"])
        self.assertEqual(len(notes), 2)
        # inputs untouched
        self.assertIn("the local market", sequence()["mls_units"][0]["tasks"][0]["action"])

    def test_skips_empty_dropped_and_missing(self):
        out, _, notes = loc.apply_locale(sequence(), log(), {0: "", 2: "X"})
        self.assertNotIn("X", str(out))
        self.assertTrue(any("dropped" in n for n in notes), notes)
        out, _, notes = loc.apply_locale(
            sequence(), [{"original": "x", "generic": "nope", "category": "place"}], {0: "Y"})
        self.assertTrue(any("not found" in n for n in notes), notes)


class Plumbing(unittest.TestCase):
    def test_validate_skip_d10(self):
        term = v.load_config()["regional_terms"][0]
        payload = {"mls_units": [{"tasks": [{"action": f"Visit {term}."}]}]}
        self.assertIn("D10", v.validate(payload).failed_ids())
        self.assertNotIn("D10", v.validate(payload, skip_d10=True).failed_ids())

    def test_values_carry_locale_placeholders(self):
        src = run.Source(text="t", ref="r")
        self.assertIn("LOCALE_RULE", run.decompose_values(src))
        self.assertIn("Keep the source's locale",
                      run.decompose_values(src, locale_mode="keep")["LOCALE_RULE"])
        vals = run.critic_values(src, {"sequence": {}}, v.validate({}))
        self.assertIn("LOCALE_SCOPE", vals)
        kept = run.critic_values(src, {"sequence": {}}, v.validate({}), keep_locale=True)
        self.assertIn("Do not file G09", kept["LOCALE_SCOPE"])

    def test_new_prompts_have_their_placeholders(self):
        self.assertEqual(set(run.prompt_placeholders("55-locale-log.md")),
                         {"SOURCE_TEXT", "SEQUENCE_JSON"})
        self.assertEqual(set(run.prompt_placeholders("56-relocalize.md")),
                         {"LOCALE_LOG", "TARGET_LOCALE", "LOCALE_NOTES", "SEQUENCE_JSON"})
        self.assertEqual(set(run.prompt_placeholders("56b-role-map.md")),
                         {"SOURCE_TEXT", "LOCALE_LOG", "TARGET_LOCALE", "LOCALE_NOTES", "SEQUENCE_JSON",
                          "ENVIRONMENT_ASSUMPTIONS", "STEP_ROOM"})
        self.assertEqual(set(run.prompt_placeholders("57-locale-add.md")),
                         {"SEQUENCE_JSON", "TARGET_LOCALE", "LOCALE_NOTES", "LOCALE_LOG"})
        self.assertEqual(set(run.prompt_placeholders("59-translate.md")),
                         {"SEQUENCE_JSON", "ASSUMPTIONS", "STUCK_NOTE", "TARGET_LANGUAGE", "FEEDBACK"})
        self.assertEqual(set(run.prompt_placeholders("04-translate-source.md")),
                         {"SOURCE_TEXT", "SOURCE_LANGUAGE", "FEEDBACK"})

    def test_critic_values_carry_approved_terms(self):
        src = run.Source(text="t", ref="r")
        vals = run.critic_values(src, {"sequence": {}}, v.validate({}),
                                 approved_terms=["suomi (Finnish)"])
        self.assertIn("suomi (Finnish)", vals["LOCALE_SCOPE"])

    def test_locale_notes_default_is_empty(self):
        self.assertEqual(ask.DefaultPrompter().ask(run._locale_notes_choice()), "")
        self.assertEqual(run._locale_choice().default, "generalize")

    def test_locale_method_default_is_like_for_like(self):
        choice = run._locale_method_choice()
        self.assertEqual(ask.DefaultPrompter().ask(choice), "category")
        self.assertEqual(tuple(v for v, _, _ in choice.options), loc.METHODS)

    def test_locale_additions_default_is_off(self):
        self.assertFalse(ask.DefaultPrompter().ask(run._locale_additions_choice()))

    def test_output_language_default_is_empty(self):
        self.assertEqual(ask.DefaultPrompter().ask(run._output_language_choice()), "")

    def test_source_language_default_is_empty(self):
        self.assertEqual(ask.DefaultPrompter().ask(run._source_language_choice()), "")


if __name__ == "__main__":
    unittest.main()
