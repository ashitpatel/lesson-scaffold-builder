# Walkthrough 14 — Drug prevention: "What Hasn't He Told Us?"

> **Live output, not a hand-written answer.** The cards below come from pipeline runs on 21 December 2026 (`claude-opus-5-5` through a Claude Code login). The source is a lesson written for this project around a real documentary: [tests/fixtures/punjab-film-stronger-source.md](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/tests/fixtures/punjab-film-stronger-source.md) (copied into this folder as [source.md](./source.md)).
> The film guide, the reading and the cartoons were written beside the pipeline by the same AI model. The AI model that ran this also played each teacher: the notes, picks and refusals are the model's, not fieldwork. No teacher, counsellor or native speaker has reviewed the lessons, the readings, the translations or the cartoons.
> Decision trace: [decisions.md](./decisions.md) · Generic cards: [final.md](./final.md) · The three localized lessons: [localizations.md](./localizations.md)

> **Locale note:** The generalized, kept, or relocalized terms shown below may be incorrect or incomplete — review them with the rest of this output to make sure the material is culturally and educationally appropriate and complete.

| | |
|---|---|
| **Original film** | Documentary 1, on the [Nasha Mukt Punjab](https://www.youtube.com/@NashaMuktPunjab) YouTube channel, from the Parvaaz drug-prevention series used in Punjab's government schools. It belongs to its makers and isn't copied here |
| **The question** | A young man tells us why he thought a drug was safe for him. He never says why he wanted to try it. The lesson never answers that: the source carries the mark `[Leave open: Why did he want to try it?]`, and LSB's reviewer had to rule on it at every review |
| **Result** | Passed on the second attempt: 1 unit, 2 weeks, 7 steps, 7 model calls, 98,548 input / 29,745 output tokens. One sentence in step 2 was clarified afterwards (§6) |
| **Localized for** | Madurai, Tamil Nadu, India; Seoul, South Korea; Cape Town, South Africa. The real family's story stays the same everywhere |
| **Added** | Nothing. All three method stages abstained |

## How to teach it

Use the first of these that you can:

1. **[Show the film](./film-guide.md).** Real people do what nothing else here can. The guide gives the two places to stop, the parts to skip, and what to arrange first.
2. **[Read the five voices aloud](./reading.md).** For classes with no screen: three or four adults, about four minutes, in English, Tamil or Korean.

Either way, follow the same cards. **The film or the reading is steps 1 and 3.** The cards mention only the reading, because LSB prints steps that work without devices.

The **cartoons** are not a replacement for the family. Each is a made-up local story that leaves the same question open, so a class can try the question again on someone else, or start there if the real story is too close to home.

## The three localized lessons

| Place | Cards | Reading | Cartoon | What changed |
|---|---|---|---|---|
| Madurai, Tamil Nadu, India | [Tamil](./final-madurai.md) | [Tamil](./reading.md#தமிழ்-tamil-for-madurai) | [95 s](./films/madurai.mp4), [stills](./films/madurai.jpg) | the walk home after kabaddi, pills, the PT teacher, the hospital ward |
| Seoul, South Korea | [Korean](./final-seoul.md) | [Korean](./reading.md#한국어-korean-for-seoul) | [114 s](./films/seoul.mp4), [stills](./films/seoul.jpg) | the walk to the bus after hagwon, study pills, the Wee class counsellor |
| Cape Town, South Africa | [English](./final-capetown.md) | [English](./reading.md#english) | [99 s](./films/capetown.mp4), [stills](./films/capetown.jpg) | the walk home after soccer, tik, the club coach, gogo or an aunty, the clinic |

In the cartoons no real face, voice or name is used, and every frame says the characters are fictional. A drug may be named but is only ever drawn as an abstract dark shape. When a character speaks, the picture moves to them and shows their name, and lines with no name are the narrator's. Each character has their own pitch, but it is still an installed computer voice and can't act: the feeling has to come from the film or the reading. To rebuild one on a Mac, see [scripts/film](../../../scripts/film/README.md).

## 1. The starting point
A two-week lesson for Classes 9 and 10. In the film, a young man loses the older cousin he calls his childhood idol. He cries alone and is angry with God. He says nobody should do this, and then he does it too, sure that it won't affect him as much. His mother, father and grandmother tell what they saw, what they refused to believe and what it cost.

His reason explains why it felt **safe**. It doesn't explain why he **wanted** to. Perhaps he wanted to be like his cousin, or stay close to him, or stop hurting. Students are asked to wonder, with clues, and the teacher ends on "We can't know."

## 2. What the pipeline kept, and why
- **The open question.** Step 2 tells the teacher to mark no idea right or wrong and choose no best one. The mark in the [source](./source.md) puts this on the reviewer's list, and the Evidence-Based and budgeting stages both gave the open design as a reason to add nothing.
- **Every member of the family.** Step 4 asks what each person noticed, what they told themselves, and what they never said.
- **One plain answer.** If a student says the drug made the cousin better at something, the teacher says that nothing in the story shows it, and that this young man could hardly play after two years.
- **The refusal practice, the private page and the help step.** Being moved is not the same as being ready.

## 3. What was removed, and why

| In the source | What happened | Why |
|---|---|---|
| Showing the film on a laptop, marked optional (§1.2) | Not on the cards | The cards must work with no devices. The [film guide](./film-guide.md) puts it back |
| The five voices in full (§1.2) | The cards say when to read them, not the words | Too long for a card. Take the [reading](./reading.md) or the [source](./source.md) with you |
| Example ideas such as "to be like his cousin" (§1.3) | Left out | Good: a teacher reading them out would be giving answers |
| "One way to follow or remember them that does me no harm" in the writing task (§1.6) | Reworded to "what they admire about that person, and one good thing they have learned from them" | The old words imply that he tried the drug to follow or remember his cousin, which is an answer. The page itself stays |
| The Punjab helpline | "The local de-addiction helpline" | Base cards stay region-neutral |

## 4. The units
One unit, `MLS-FILM-01`, 2 weeks, seven steps, two periods a week. The run was told to keep the lesson in a single unit.

## 5. What each stage did
All three stages abstained, and each gave a reason:
- **Evidence-Based:** most of the lesson is open discussion with no right answer, and the unit already has seven steps.
- **Connected Learning:** the remaining cards would expose private writing or add busywork to a sensitive lesson.
- **Participatory Budgeting:** there is nothing to share out or vote on.

## 6. What the reviewers caught
One thing, and it was about the open question. The source tells the teacher to correct a single idea: that the drug made the cousin better at something. The first attempt widened that to any idea "the story does not say", so a teacher could have ruled out "to stop hurting" and steered the class to the ideas that were left. The reviewer sent it back, and the second attempt passed.

**One thing was fixed afterwards.** The source says "this young man could hardly play after two years", but step 2 of the cards said "he", which could be read as the cousin who died. Two of the later reviews noticed. LSB left it, because localization had not touched that step. A follow-up request with `lsb.refine` changed that sentence in all four sets of cards, and the reviewer passed each one with the question still held.

## 7. Before → after
No method stage changed a step, so the useful comparison is with **the first version of this walkthrough**, which a reader who knew the film found wanting:

| | First version | This version |
|---|---|---|
| Why he tried it | "He tries it to prove it can't beat him": the excuse given as the motive | He says why he thought it was safe. The rest is the students' question |
| What students do with it | Say what he believes at six points, then recall it for a check | Offer ideas, each with a clue; no idea is marked |
| His family | "Relatives stop inviting him" | His mother, grandmother and father each speak |
| The people | A cartoon in place of the film | The real film first, then a reading; cartoons last |
| In each place | A new local hero replaced him | His story stays; the offer, the examples and the help are local |

## 8. Teacher card (from `cards.txt`)

```
WHO                   WHAT TO DO
------------------------------------------------------------------------------
1. Lead Educator      Say first: 'These are real people. The words are written
                      for this lesson, from what they say in a film.' Explain
                      briefly that a reason for wanting something is not the
                      same as a reason for thinking it is safe. Then, with the
                      other adult readers, read slowly only the young man's
                      first voice from §1.2 and stop there.

2. Lead Educator      Ask the class: 'He has told us why he thought it was
                      safe, but what hasn't he told us: why did he want to try
                      it?' Each student writes one idea alone, then the class
                      collects ideas on the board, each with a clue from his
                      words. Give no answer, pick no best idea, mark none
                      right or wrong, and end with: 'We can't know.' If an
                      idea says the drug must have made his cousin better at
                      something, say plainly that nothing in the story says
                      so: this young man himself could hardly play basketball
                      after two years.

3. Lead Educator      With the other adult readers, one person to a voice,
                      read slowly the rest of §1.2: his mother, his
                      grandmother, his father, and the young man, later.

4. Peer Facilitator   In groups, each group takes one person (the mother, the
                      father or the grandmother) and discusses what that
                      person noticed, what they told themselves, and what they
                      wanted to say but did not. Each group then speaks aloud
                      one sentence that person never said. Students are never
                      asked about drug use or death in their own family.

5. Peer Facilitator   In pairs, act out this scene: after evening practice, an
                      older teammate offers something behind the ground and
                      says, 'You're strong, once won't do anything.' The other
                      student practises three ways to refuse and leave, then
                      tells a trusted adult. Partners swap roles.

6. Lead Educator      Give quiet writing time in class. Each student writes
                      one page about someone they look up to, what they admire
                      about that person, and one good thing they have learned
                      from them. The writing is private: students may keep it,
                      or hand it in without a name.

7. Lead Educator      Tell the class who they can talk to in school about
                      drugs, about losing someone, or about worries at home.
                      Write the number of the local de-addiction helpline on
                      the board. Stay in the room after class for anyone who
                      wants to talk.
```

## 9. What to watch for
- **Grief in the room.** Steps 2, 4 and 6 may reach a student who has lost someone. Tell the school's counsellor beforehand, let students step out, and stay afterwards as step 7 says.
- **The pull to answer.** Teachers and students will want one. If the class settles on a favourite, ask what clue doesn't fit it.
- **"Remember them" is not a task for everyone.** Step 6 says "someone they look up to". Nobody has to write about a death.
- **Permission.** Ask the film's makers before showing it outside their programme.
- **No proof yet.** Nobody has taught this. Whether an open question or a moving film changes what students do is unknown, and the original programme's results say nothing about this lesson.
