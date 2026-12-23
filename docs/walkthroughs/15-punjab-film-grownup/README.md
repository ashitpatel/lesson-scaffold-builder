# Walkthrough 15 — Drug prevention: "They Looked Like They Were Living"

> **Live output, not a hand-written answer.** The cards below come from pipeline runs on 21 December 2026 (`claude-opus-5-5` through a Claude Code login). The source is a lesson written for this project around a real documentary: [tests/fixtures/punjab-film-grownup-source.md](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/tests/fixtures/punjab-film-grownup-source.md) (copied into this folder as [source.md](./source.md)).
> The AI model that ran this also played each teacher. The notes, picks and refusals below are the model's, not fieldwork. No teacher, clinician or native speaker from any of these places has reviewed the lessons, the translations or the films.
> Decision trace: [decisions.md](./decisions.md) · Generic cards: [final.md](./final.md) · The three localized lessons: [localizations.md](./localizations.md)

> **Locale note:** The generalized, kept, or relocalized terms shown below may be incorrect or incomplete — review them with the rest of this output to make sure the material is culturally and educationally appropriate and complete.

| | |
|---|---|
| **Source** | A Classes 9–10 drug-prevention lesson that tests one belief: the older boys are the ones really living |
| **Original film** | Documentary 5 on the [Nasha Mukt Punjab](https://www.youtube.com/@NashaMuktPunjab) YouTube channel, from the Parvaaz drug-prevention series used in Punjab's government schools. It belongs to its makers. The lesson retells its story in new words and uses none of its footage |
| **Result** | Passed: 1 unit, 2 weeks, 7 steps, 10 model calls, 135,650 input / 43,392 output tokens |
| **Localized for** | Recife, Pernambuco, Brazil; southern West Virginia, USA; Guadalajara, Jalisco, Mexico, matched by the job each detail does in the story |
| **Films** | Three new animated films, one per place, with fictional characters |
| **Added** | A whole-class recall check on scrap paper (EB-04). Connected Learning and participatory budgeting abstained |

## The three localized lessons

| Place | Language | Film | Stills | Cards | What changed |
|---|---|---|---|---|---|
| Recife, Pernambuco, Brazil | Brazilian Portuguese | [recife.mp4](./films/recife.mp4) (105 s) | [stills](./films/recife.jpg) | [final-recife.md](./final-recife.md) | the sea wall, a vape, loló, the CAPS |
| southern West Virginia, USA | English | [westvirginia.mp4](./films/westvirginia.mp4) (94 s) | [stills](./films/westvirginia.jpg) | [final-westvirginia.md](./final-westvirginia.md) | trucks at the gas station, vaping, someone else's pills, mamaw |
| Guadalajara, Jalisco, Mexico | Mexican Spanish | [guadalajara.mp4](./films/guadalajara.mp4) (106 s) | [stills](./films/guadalajara.jpg) | [final-guadalajara.md](./final-guadalajara.md) | lowered cars, a vape, cristal, the Centro de Integración Juvenil |

The films are **new cartoons, not altered footage**. No real person's face, voice or name is used, and every frame says the story is animated and the characters are fictional. The films name a drug where the lesson does, but only ever draw it as an abstract dark shape, and never say how it is used, what it costs or where it comes from. The narration is a computer voice, with subtitles in the local language and English. The same AI model wrote each film script separately, from the same teacher's notes. LSB makes the cards, not the films. To rebuild one on a Mac, see [scripts/film](../../../scripts/film/README.md).

## 1. The starting point
A two-week lesson for Classes 9 and 10, built round [a documentary film](https://www.youtube.com/@NashaMuktPunjab) shown in government schools in Punjab. A boy admires the older boys on their motorbikes, starts smoking to feel older, ignores their own warning, is injured, relapses after treatment, and recovers with people around him. Students follow the story in six parts, then recall, discuss, act out a refusal, write privately and learn where to get help.

## 2. What the pipeline kept, and why
- The six-part story with a stop after each part.
- The older boys' own warning, which is what makes "it won't happen to me" land.
- Relapse told plainly, more than once, with help that works in the end.
- The rule that students are never asked about drug use in their own family.

## 3. What was removed, and why

| In the source | What happened | Why |
|---|---|---|
| Showing the film on a laptop (§2.2) | The teacher tells the story in six parts | The cards must work with no devices. The films below are optional extras, not part of the cards |
| Punjab, the tubewell, *tor*, *bidis*, *chitta*, *nasha mukti kendra*, *sangat*, the Punjab helpline | Generic wording: "village water pump", "real style", "a hard drug", "company" | Base cards stay region-neutral; the localizations fill these in |
| An older boy holds out a cigarette (§2.6) | He *pretends* to hold one out | No real cigarette as a prop; also raised as the run's one source flag |

## 4. The units
One unit, `MLS-LIVING-01`, 2 weeks, seven steps. The run was told to keep the story in a single unit.

## 5. What each stage did
- **Evidence-Based: applied.** EB-04 (checking for understanding) turned the recall question into an answer from every student. Nothing is collected or recorded.
- **Connected Learning: abstained.** The only product is private writing, which must not be pooled or shown.
- **Participatory Budgeting: abstained.** There is no shared amount or real trade-off to vote on.

## 6. What the reviewers caught
The first decompose review sent the plan back for two blockers: parts 2 and 3 ran together, so a teacher couldn't see where to stop; and the unit's goal left out how a small first step leads to a larger one. Attempt 2 fixed both. After the Evidence-Based stage, the review found that step 7 assumed a helpline exists. One repair added what to do where there is none.

## 7. Before → after (step 3)

| Before | After |
|---|---|
| Ask the class to answer from memory: What was his first step, and what did it lead to next? Who warned him? What happened when he met his old friend again? | Before answering, every student shows thumbs-up, sideways or down for how sure they feel. Each student writes from memory on scrap paper his first step and what it led to next, who warned him, and what happened when he met his old friend again, then holds the paper up. Look at all the papers, retell any part that many students got wrong, then state the answers and ask for thumbs again. The papers and signals are not collected or recorded. |

## 8. Teacher card (from `cards.txt`)

```
WHO                   WHAT TO DO
------------------------------------------------------------------------------
1. Lead Educator      Tell Part 1 of the young man's story: he is good at his
                      studies and wants to be a football player, but the older
                      boys on motorbikes by the village water pump seem to
                      have real style, and his life feels dull. Part 2: in
                      Class 8 he starts smoking to feel older; alcohol comes
                      next. Part 3: he asks the older boys for a hard drug;
                      they warn him not to start because stopping hurts badly,
                      and he says, "It won't happen to me." Stop after each
                      part and ask the class what he believes at that moment.

2. Lead Educator      Tell parts 4 to 6, stopping after each to ask what he
                      believes at that moment. A motorbike accident ends his
                      football hopes and he uses more. After three months at a
                      de-addiction centre, an old friend visits and he starts
                      again, more than once, while his sister and mother keep
                      trying. In the end, treatment helps together with a
                      counsellor, his family and one friend he can tell the
                      truth to, and his advice is to find that person now.

3. Lead Educator      Before answering, every student shows thumbs-up,
[changed: EB-04]      sideways or down for how sure they feel. Each student
                      writes from memory on scrap paper his first step and
                      what it led to next, who warned him, and what happened
                      when he met his old friend again, then holds the paper
                      up. Look at all the papers, retell any part that many
                      students got wrong, then state the answers and ask for
                      thumbs again. The papers and signals are not collected
                      or recorded.

4. Lead Educator      In groups, students discuss what made the older boys
                      look as if they were enjoying life, and whether it was
                      true. They also discuss what kind of company helps you
                      and what kind pulls you the other way. Each group shares
                      one answer with the class. Do not ask any student about
                      drug use in their own family.

5. Peer Facilitator   In pairs, one student plays an older boy by the village
                      water pump who pretends to hold out a cigarette and
                      says, "Are you still a child?" The partner practises
                      three ways to refuse without losing face. Partners then
                      swap roles.

6. Lead Educator      Give a full period of quiet writing time. Each student
                      writes one page on something that looks grown-up but
                      isn't, what it really costs, and the qualities of a
                      person they could talk to. The writing is private:
                      students may keep it or hand it in without a name.

7. Lead Educator      Tell the class who they can talk to in school. Write on
                      the board the number of a local or national de-addiction
                      helpline. If there is none, write the name of the
                      nearest health worker or clinic and how to reach them.
```

## 9. What to watch for
- **The timing is tight.** The plan needs four 45-minute periods in two weeks, as the source lesson does. The localized reviews in West Virginia and Guadalajara pointed out that one period a week is not enough. Plan two.
- **Relapse needs care.** Some students may know someone who has relapsed. Keep the ending, where help works.
- **Evidence doesn't transfer.** Any results from the original programme in Punjab say nothing about these new cards or films.
- **No local review yet.** A teacher and a counsellor from each place should read the cards and watch the film before any student does.
