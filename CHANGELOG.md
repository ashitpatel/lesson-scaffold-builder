# Changelog

Each release on GitHub attaches the ready-to-use files from `dist/`. The version lives in [`VERSION`](VERSION). The pipeline is also installable: `pip install git+https://github.com/ashitpatel/lesson-scaffold-builder.git`.

## Unreleased

- **A repair can make every change the reviewer asked for.** When the reviewer pointed at one step but its fix also changed another, code threw out the repair for touching a step nobody had pointed at. That stopped the Kenya and Ghana runs on 28 December. A repair may now change any step the fix names, and the reviewer is told to list them all.
- **The regression test accepts word forms.** It looked for the exact word "blend" and failed a Bangladesh run whose cards said "blends" and "blending".

The two blocked repairs passed review when replayed live. Kenya, Ghana and Bangladesh then passed three full runs each, though no repair in those runs needed the new rule. The other six lessons haven't been run with these changes.

## 0.5.2 — 2026-12-24

Two fixes found by running the test lessons on v0.5.1. With both in place, ecosystems passed 3 runs out of 3, and six other lessons passed one run each. Hydrology and Ghana last ran with the first fix only. Splitting a step has been tested live once, on the run that failed. The [live results](https://github.com/ashitpatel/lesson-scaffold-builder#live-results) give every counted run.

- **A problem reported once stays reported.** Each run kept only the last review's list of problems in the source lesson, so anything a later review forgot was lost: on 24 December, a class prefect election and the privacy of home rainfall records. The list now carries over from review to review.
- **The reviewer also looks for what the source leaves out,** such as outdoor work with no mention of an adult staying or of what students mustn't touch. Two regression lessons now name the problems that must be reported.
- **A repair can split a crowded step in two.** A step may have at most 4 sentences and 100 words, but the reviewer also wants short sentences. When a step had too much in it for both, no repair could pass, which stopped an ecosystems run on 24 December. If the unit has room, the repair can now make two steps of it. The reviewer's suggested wording must also fit those limits.

## 0.5.1 — 2026-12-23

Fixes found by running the test lessons again on Claude. Results still vary from run to run: the [live results](https://github.com/ashitpatel/lesson-scaffold-builder#live-results) give every counted run, including the failures. The nine lessons haven't been run again since the record-keeping, home-task and repair fixes.

- **The reviewer reports everything that was dropped.** Source flags gain a `resources` category (purchases, devices, internet), and each problem gets its own flag at every review. In the 22 December sweep, five reviews of the ecosystems lesson each left out the same two: the school's tablets and field guides to buy. Three repeat runs on 23 December each reported both.
- **Lessons with measuring or making start from a sounder draft.** The writer now thinks a measuring method through first (where zero is, what is reset, how a reading covering several days is counted), avoids materials that need cutting or can shatter, and gives late approvals a cut-off.
- **Home tasks work for every pupil, and timing works without a clock.** A task that depends on someone at home now needs an in-class version the whole class does, so nobody is left out or singled out. The writer is told so, and the reviewer looks for it from the first review. All three Vietnam drafts on 23 December had left this out.
- **A repair can make a unit deliver its stated purpose.** When the reviewer said a unit's steps didn't deliver what it claims, code let the repair change the claim but not the steps, and threw out repairs that did both. That blocked a Vietnam run on 23 December. That unit's steps can now be edited too.
- **Reviews no longer assume the class meets once a week.** The default of a tutoring-only setting was sent to every stage and review, and reviews in at least 5 of 18 runs on 22 and 23 December read it as the timetable. It is now sent only when tutoring is opted in, and labelled.
- **Split steps are credited to the source.** When a method stage moves part of a step into a step of its own, the trace now says so instead of calling it an invention of the method card, and it names the routine a step uses. The reviewer judges what a step says, not how the trace labels it: no stage can edit the trace, so such an issue could never be repaired. That blocked the Vietnam lesson on 23 December.
- **A run cut off by a usage limit is no longer reported as a pass or a fail.** Every wording of Claude's limit message is recognised, `summary.json` records it as `interrupted`, and the regression report says INCOMPLETE. Edits dropped because the limit hit are no longer listed on the cards.

## 0.5.0 — 2026-12-22

- **Role-based localization (opt-in).** Relocalize runs can match items by the job they do in the lesson instead of by kind (`locale_method: "role"`): up to three options per item, each marked as from your locale notes or an AI guess. Guesses are never applied by default, topics flagged as sensitive need locale notes, and the critic reviews the localized cards again, with one repair, restoring the generic ones if they still don't pass. Whole situations (a sport, a vehicle, a first step) can change together across steps and goals, and phone numbers or web addresses that aren't in your notes are dropped. Like for like stays the default and is unchanged.
- **Leave a question open.** Write `[Leave open: your question]` in a source lesson and no stage may answer it or hint at an answer. The critic must rule on every marked question; anything but "held" blocks a pass, and like-for-like localization is then reviewed too. Lessons without a mark run as before.
- **Two film-based walkthroughs, six localizations.** Drug-prevention lessons built round two documentaries, each localized for three places. [14](https://github.com/ashitpatel/lesson-scaffold-builder/tree/main/docs/walkthroughs/14-punjab-film-stronger/) keeps the real family's story and an open question, with a guide to the original film and a reading for classes with no screen; [15](https://github.com/ashitpatel/lesson-scaffold-builder/tree/main/docs/walkthroughs/15-punjab-film-grownup/) moves the story to each place. The cartoons come from the new `scripts/film/` renderer (Mac only), not from the pipeline.
- **Film scripts with clear speakers (optional).** `lsb-film write` drafts a cartoon script for a finished run, and `lsb-film check` tests anyone's. Code checks names, voices and who is on screen; a reviewer who isn't told who speaks shows where a viewer would lose track. The renderer now moves to each speaker, names them and matches their mouth to the sound.
- **Full prompt in one file, and a new Google AI Mode link.** `dist/full-prompt.md` holds the instructions, all 21 method cards, the 21 checks and the card layout, with three check codes that show whether an assistant read all of it. The "Open in Google AI Mode" link now asks it to read that page instead of carrying the short prompt; the ChatGPT and Claude links are unchanged.
- **Source-flag severity taxonomy.** Critic flags now carry severity (`blocker`/`major`/`minor`), category and handling notes; `summary.json` counts them and blockers stand out in CLI output. Flags still never fail a run: the adapter decides use.
- **`--max-model-steps` for the muse backend.** Raises the per-call model-step budget when calls fail for needing more steps (default 1, unchanged); the failure message now names the flag.
- **Guided methodology choices.** `--ask` opens with plain-language goals that propose method families, every option explains itself via `?N` with research pointers, and an eligibility preview shows what will and won't apply (and why) before the run proceeds.
- **Guided interview by default.** Runs on a terminal now ask instead of silently defaulting; `--yes` takes every default without asking, sweeps run detached so they never prompt.
- **Narrowed method opt-in.** Talk uptake, civic mapping and UDL choice now apply by content fit with no opt-in; only peer tutoring (staffing commitment) and the tech-conditional families ask. Old answers files naming the retired options still validate; those values are ignored.
- **Blog Parts 9 and 10:** [*Tell it your goals; it proposes the methods*](https://ashitpatel.github.io/lesson-scaffold-builder/guided-methods/) and [*Start from a film, finish with a cartoon*](https://ashitpatel.github.io/lesson-scaffold-builder/from-film-to-lesson/).
- **Browser-assistant advice brought up to date** in the README, docs and blog: which link carries which version, and why not to paste a long prompt into Google AI Mode.

## 0.4.0 — 2026-11-19

- [x] A. Stuck-group note: **keep** the one-exception policy. Teachers new to group work need a first move when a group stalls; the note ends in help (EB-03-consistent); the exception is disclosed in the disclaimer.
- [x] B. Stuck-note wording: **keep** the three lines unchanged. Short, plain, printable; dropping "before giving any hints" was the right cut.
- [x] C. Untranslated note on non-English cards: **keep English-fixed for now**, translate in a follow-up. Renderer string-table plumbing is real work; the limitation is already disclosed in the blog.
- [x] D. EF routines: **strengthen** into required-when-fitting edits, then re-sweep to verify. The fractions sweep showed optional bullets get skipped; the routines are sound, the failure is prompt strength.
- [x] E. Already-present widening: **keep widened**. Routine-less units with base practice stay eligible targets; with D, this is how the routines reach most units.
- [x] R. Standing rule: **adopted** for this session. Bug fixes and factual corrections proceed silently; teacher-facing content, project claims, or pipeline-behavior changes get a one-question checkpoint first.

Follow-up to C (implemented):
- **Translated stuck note.** The translate stage now carries the fixed "If a group is stuck" note's heading and lines into the run's language; which units get the note is decided on the reviewed English, since translated steps no longer match the group-work pattern. Runs translated before this change re-render with the English note via `english-final.json`.
- **Translated-page language tag.** `cards.html` now declares the run's output language (`<html lang>`, BCP47 with an `en` fallback for unknown languages); the G21 self-check verifies the tag.
- **Stanford methods.** Opt-in method families (peer tutoring, talk uptake, civic mapping, UDL choice) as named routines gated on a tech/time inventory, plus a fourth optimisation stage with two tech-conditional cards (ST-01 ROAR screening, ST-02 AI literacy) applied only with opt-in plus a passing inventory; applied tech steps carry a `(needs: …)` marker and plan B. Recording children stays vetoed. Deck grows to twenty-one cards. See docs/methodologies.md.
- **EF+Math routines on EB cards.** One-sentence plan gates on EB-03/EB-08 multi-step problems and thumbs-signal confidence checks on EB-01/EB-04, applied as required-unless-capped edits and labeled project adaptations with inspected sources.
- **Stuck-group note.** Unit cards with group work print a fixed "If a group is stuck" note (two questions, then show the next step); the onboarding disclaimer names it as the one exception to no prescribed routines. Final environment assumptions are saved so re-rendered cards match.
- **Non-English intake.** Source lessons in another language are translated to English first, with the original kept alongside for checking.
- **Docs.** Tagline on front doors, ELEVATE export note, exploratory field-evaluation protocol with adopter outreach template, eighth blog post, annotated teacher/method card examples, per-unit method-limit correction.

## 0.3.0 — 2026-11-09

- **Locale support.** An outset choice — generalize, keep, or relocalize locale-specific content — with a removal log, target proposals, overall locale notes, and per-item approve/skip/own-text review (revertible as a set when replacements newly break a code check). Locale additions propose anchored insertions with per-item review and per-addition trial application; final-content translation renders the cards in the run's language (English original kept), with per-language word-cap multipliers (`--language`, `--locale`).
- **Multi-turn refine.** A new `lsb-refine` entry point revises steps over days or weeks, storing each turn in `revisions/revN/` with structure, code-check, and critic review scoped to the edit (harm checks stay global); replies come back in the run's language.
- **More evidence-based practices.** EB-06 to EB-09 — TaRL-inspired level grouping plus interleaving, self-explanation, and elaboration from Dunlosky — bring the deck to nineteen cards, with verified citations; a plain-language evidence guide covers EB-01 to EB-05.
- **Check updates.** D11 step cap 80 → 100 words; G02 flags two separable teacher actions even under the cap; readability (Flesch) is recorded in `summary.json`, never gated; a dependencies repair may add the G15 Recall opener to the unit's first step.
- **Thirteen walkthroughs.** New Tanzania, Philippines, and two ATREE S.N.A.I.L. water lessons, each with decision trace and final cards; every walkthrough carries per-locale final cards, and the regression suite extends to 13 cases.
- **Docs.** A seventh blog post on tweak-it-later revision, locale-choice coverage across the series, decision-points documentation, and the Zenodo concept DOI wired into `CITATION.cff` and the README badge.

## 0.2.0 — 2026-11-08

- **"Lesson" everywhere.** The input is now consistently called a lesson, not a chapter, across the README, docs, prompts, browser-assistant kickoff and blog posts (including two renamed post URLs). Test fixtures, walkthrough records and validated model prompts keep the original term.
- **Better evidence coverage.** Each evidence-based practice now cites its own reviews: Rowland (2014) and Karpicke & Roediger (2008) for retrieval, Cepeda et al. (2006) for spacing, Atkinson et al. (2000) for worked examples, and Kingston & Nash (2011) — with its modest 0.20 mean effect as an honest caution — for checking understanding. All references carry DOI/ERIC/IES links.
- **Shikshagraha acknowledgment.** The README, first blog post and about page credit Shikshagraha's Micro-Improvement Plan as the inspiration for the Micro-Lesson Scaffold.
- **Discoverability.** Repository topics, homepage and description; a generated `CITATION.cff` (GitHub's "Cite this repository" button); a social preview image.

## 0.1.0 — 2026-11-07

First release. A pipeline that turns a long, lecture-heavy teaching chapter into at most four 2-to-4-week Micro-Lesson Scaffolds (or one spanning the chapter), printed as offline teacher cards.

- **Stages:** decompose → 11 deterministic checks (D01–D11) → a 21-check reviewer (G01–G21) with revise/reject → three optimisation stages (evidence-based practices, Connected Learning, participatory budgeting), each per unit and each allowed to abstain → repair of flagged steps → rendered cards with a G21 clarity check.
- **Backends:** Claude Code login (default, no key), Muse login (`--backend muse`), Gemini on a free AI Studio key (`--backend gemini`), or the Anthropic API (`--backend api`). Per-call input/output tokens are reported; every reply and intermediate JSON is saved.
- **Choices:** `--ask` asks which method families to exclude, whether to build one scaffold or several (with breakdown focus and max weeks), and each stage's limits; `--answers FILE` supplies them for sweeps.
- **Checks and guardrails:** no child data or ranked scores, no unsupervised trips or hazardous work, no real money through learners' hands, offline paper-or-chalk steps with conditions and fallbacks, region-neutral output, no invented tactics or outcome claims.
- **Nine walkthroughs** on original test chapters set in different countries, each with the source, a decision trace and the final cards.
- **Browser assistants:** a condensed first-message prompt (`dist/kickoff.md`, under 4,000 characters) with one-click links for ChatGPT, Claude and Google AI Mode, generated by `scripts/build.py`.
