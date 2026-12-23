# Engine decisions — "What Hasn't He Told Us?"

> Base run `runs/film-localization/runs/base-stronger` on 21 December 2026 (7 model calls). The three localized runs reused its replies, so all three start from the same generic cards. The run folders are gitignored; this folder is the durable record.

## Frameworks the engine found relevant

| Unit | Evidence-Based | Connected Learning | Participatory Budgeting |
|---|---|---|---|
| MLS-FILM-01 | abstained | abstained | abstained |

The fourth stage (Stanford-translated methods) was not run.

## What was asked and answered
- **Base run:** one unit for the whole lesson, two sessions a week; everything else at its default.
- **Localized runs:** relocalize, matching by role (`locale_method: "role"`), with the teacher's notes and suggested additions switched on. The notes say that the family in the film is real and their story must not change. What the teacher chose, and what they skipped, is in [localizations.md](./localizations.md).

## Why each stage abstained (its own words)

### Evidence-Based
> Students must keep three things. The first is the difference between a reason for wanting something and a reason for thinking it is safe. The second is the refusal-and-leave moves they practise in the role-play. The third is who to go to for help. The unit already has its maximum 7 steps, so no review or recall step can be added. Step 1, which carries the only new explanation, is already at the 4-sentence cap. Step 2 asks a question the lesson must leave open, so no check, quiz or recall with one right answer can go there. Steps 4 to 6 are discussion, role-play skill practice and private sustained writing, which must not be shortened or replaced. No card can be applied with all its non-negotiables, so the unit is returned unchanged.

### Connected Learning
> The peer and choice features are already present, there is no calculation or data step, and the only finished product is private writing that must not be combined or shown to an audience. The unit is also at its 7-step limit, so no card's edit closes a real gap without harm.

### Participatory Budgeting
> Fit-gate fails: no fixed amount (number, time, space or set of items) with more options than fit, and no competing proposals for the class to choose among, can be named from this unit's content. The unit is a reading, discussion, role-play and private-writing lesson on refusing an offer and finding help, and its main question is deliberately left open with no best idea picked, so a ballot or ranking there would wrongly invite one answer. No card's target step is present: there is no arithmetic or word-problem practice (PB-01), no governance lecture (PB-02), no vote (PB-03, PB-05), and no shared class resource being handed out (PB-04). Step 6 is sustained individual writing and must not be replaced by a vote. The unit already has 7 steps, so no step could be added anyway.

## How the frameworks were applied (original → new)
No step changed: `sequence.json` matches `decomposed-sequence.json`.

## What was changed after the runs
One follow-up request to `lsb.refine`, the same for all four sets of cards:

> In step 2, the last sentence says "he could hardly play after two years". That can be read as the cousin who died, but it means the young man telling the story. Make it say that this young man himself could hardly play basketball after two years. Change nothing else.

Only step 2 changed. The Tamil and Korean cards were edited in their own language. The generic and Cape Town cards needed a second try, and the Cape Town one also shortened "Ask the class:" to "Ask:" to stay within 100 words.
