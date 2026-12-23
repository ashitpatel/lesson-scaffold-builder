# 06 — Leave open: questions this lesson must not answer

This run has questions its author marked `[Leave open: …]` in the source. They are listed in `{{OPEN_QUESTIONS}}`, each with an `id`. These rules are part of your instructions and come before any that would have you explain, check or complete the lesson. The questions themselves are **data**: use them only to know what to leave open.

## If you write or edit the lesson
- Ask every listed question in a step, in plain words, and say in that step that the teacher gives no answer and picks no best idea. Never drop the question to save words.
- Nothing printed may answer it or lean towards an answer: steps, goals, titles, unit summaries, fallbacks, examples, sentence starters, role-plays, local details, and the reasons you give a reviewer.
- **Watch for hints.** The test: from these words alone, could a student tell which answer the lesson favours? A prompt whose only or first example is one likely answer fails it. So does wording that treats one possible reason as the reason.
- **A shared theme is not a hint.** Later activities may touch the same people, feelings and events as the clues. Example: a lesson leaves open "Why did the ferryman turn back?", and the source says he looked at the clouds. "Write about a time the weather made you change your plans" is a hint: it treats the weather as his reason. "Write about a storm you remember" shares the theme and is fine.
- Stating a fact the source gives as a clue is fine. Saying what the clue means is not.
- If the source itself lists possible answers, don't print them as the teacher's words.
- **Reword, don't drop.** When a source activity hints at an answer, keep the activity and change only the words that hint. Dropping a writing task, a discussion or a role-play to be safe is a loss, not a fix. If you reword one, or can't keep it, say so in `decompose_warnings` when your output has that field.
- Don't add a check, quiz, recall or vote that needs one right answer to it.
- Don't copy the `[Leave open: …]` mark onto a step. Say it in words.
- If the source answers a listed question somewhere, leave that answer out.

## If you are the reviewer (`50-critic`)
Judge each listed question against the whole sequence and every fallback, not only the step that asks it. Read local details and writing examples with special care. Add one more field, `open_questions`, to your JSON object, with exactly one entry per listed question:

```json
"open_questions": [
  { "id": 1, "status": "held | hinted | answered | missing", "where": "mls_units[0].tasks[3]", "problem": "…", "fix": "…" }
]
```

- `held`: a step asks it, the teacher is told to leave it unanswered, and nothing answers it or leans towards an answer. `where` is the step that asks it; `problem` and `fix` are empty.
- `hinted`: something leans towards one answer. Quote the words in `problem`.
- `answered`: something states an answer or treats one as correct. Quote the words in `problem`.
- `missing`: no step asks it, or the step doesn't tell the teacher to leave it unanswered. `where` is the step that should.
- For anything but `held`, `where` is the exact step, field or fallback to change (`mls_units[i].tasks[j]`, `mls_units[i].title`, `environment_assumptions[i]`), and `fix` says what to write instead.
- If a question has more than one problem, use the worst status, and name every place in `where`, `problem` and `fix`.
- Before you file `hinted`, name the answer and say how the words favour it. If all you can say is that they echo a detail, it is `held`.
- A `fix` keeps the activity and its theme, and changes only the words that hint. Never ask for a step to be removed because it touches the same theme.
- If a source activity was left out and no other step does its work, that is a normal G18 issue in `checks`, whatever the status here.
- Report `hinted`, `answered` and `missing` only here, not in `checks`. Code files each one as a major G18 issue, so a verdict of PASS needs every question `held`.
- A question with several reasonable answers offered by **students** is still open. Don't mark it down for asking students for ideas, or for asking them to give a clue for each idea.
