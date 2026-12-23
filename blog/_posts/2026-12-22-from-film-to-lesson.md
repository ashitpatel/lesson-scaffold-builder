---
title: "Start from a film, finish with a cartoon"
description: "How to turn a documentary into offline teacher cards, and how to make a short animated story for your own town to go with them. With a full example you can watch."
layout: post
series: scaffold
date: 2026-12-22 00:00:00 +0000
---

*Part 10 of 10 in a series on [Lesson Scaffold Builder](https://github.com/ashitpatel/lesson-scaffold-builder).*

Some of the best teaching material isn't a textbook chapter. It's a film: a real person, telling you what happened. But a film alone isn't a lesson, many classrooms have no screen, and a story from one place can feel far away in another.

This post shows both directions: getting a lesson *out of* a film, and making a short cartoon to go *with* the lesson. The examples are two drug-prevention lessons for Classes 9 and 10, each built around a documentary used in government schools in Punjab, India.

Here is where it ends up. This cartoon was made for Cape Town. Everyone in it is made up:

<div>
<video controls preload="none" playsinline width="100%" poster="{{ site.baseurl }}/assets/jay-poster.jpg">
  <source src="{{ site.baseurl }}/assets/what-hasnt-jay-told-us.mp4" type="video/mp4">
  <a href="{{ site.baseurl }}/assets/what-hasnt-jay-told-us.mp4">Watch the cartoon (99 seconds, 3.5 MB)</a>
</video>
</div>

*"What Hasn't Jay Told Us?" 99 seconds, 3.5 MB, with subtitles. It is about addiction and a death in the family.*

## Part one: from film to lesson

**The tool can't watch a video.** It reads a written lesson. So the first job is to turn the film into one, and that takes a person's judgment.

**1. Watch it all, and take notes.** Captions help, but they miss faces and silences. Note who speaks, what changes, and which moments you wouldn't show to students. For our first film we worked mostly from captions and sample frames, not a full viewing, and our first version missed most of what the family felt.

**2. Write the story in your own words.** Don't copy the script. Leave out real names and private details, and anything that shows how a drug is used. Name the film and link to it if its makers have made it public.

**3. Add what students will do.** A film gives you the story. You still need the questions, the practice and the place to get help. Ours have a discussion, a role-play, private writing and a help step.

**4. Mark what the film doesn't answer.** In our first film, a young man explains why he thought a drug was *safe for him*. He never says why he *wanted* to try it. Our first version of the lesson filled that gap with a neat reason, and someone who knew the film pointed out that it was wrong. So now you can put a line like this in the lesson:

```
[Leave open: Why did he want to try it?]
```

The cards then ask the question without answering it, and the reviewer must check that before the lesson can pass. It worked: the first draft let teachers rule out some of the students' ideas, and the reviewer sent it back.

**5. Run it like any other lesson:**

```bash
python3 -m lsb.run my-film-lesson.md
```

You get cards that work with no screen. If you do have one, showing the film is an extra. For the first lesson we also wrote [a guide to showing the film](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/docs/walkthroughs/14-punjab-film-stronger/film-guide.md), with where to stop and what to skip, and [a reading for a few adult voices](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/docs/walkthroughs/14-punjab-film-stronger/reading.md) for classes without a screen. Those were written beside the tool, not by it.

## Part two: moving the story to your town

Give the run a place, such as `--locale "Recife, Brazil"`, and when it asks about local details, choose *relocalize*, then matching *by the job it does in the lesson*. There are two ways to use this, and the choice matters.

| | Keep the real story | Move the whole story |
|---|---|---|
| **Use it when** | The power comes from a real person | The power comes from recognising your own street |
| **What changes** | Only what students do next: the offer they practise refusing, who they can ask for help | Places, habits and people, each matched by the job it does in the story |
| **Our example** | [Madurai, Seoul and Cape Town](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/docs/walkthroughs/14-punjab-film-stronger/localizations.md) | [Recife, West Virginia and Guadalajara](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/docs/walkthroughs/15-punjab-film-grownup/localizations.md) |

"The job it does" is the useful idea. In the Punjab story, older boys sit on motorbikes by the village water pump, and everyone greets them. In Recife they sit on the sea wall. What has to survive the move isn't the pump. It's the feeling that *they* are the ones really living.

![Eleven stills from the Recife cartoon, from the title to the closing question. A boy admires older boys on a sea wall, starts with a vape, is hurt, gets treatment, slips back, and recovers with his grandmother, his sister and a friend.]({{ site.baseurl }}/assets/recife-stills.jpg)

*The Recife version, in Portuguese with English below. The drug is only ever a dark shape.*

## Part three: making the cartoon

This part is optional, and drawing the film needs a Mac.

**1. Get a script.** Once a lesson has passed, the tool can draft one for your place. This example uses Moira, one of the voices that comes with a Mac:

```bash
python3 -m lsb.film write my-film-lesson.md runs/my-run --place "Dublin, Ireland" --voice Moira
```

You can also write the script yourself, and have it checked:

```bash
python3 -m lsb.film check my-film.json --source my-film-lesson.md
```

**2. Draw it.** The [film renderer](https://github.com/ashitpatel/lesson-scaffold-builder/tree/main/scripts/film) turns the script into a video, with a computer voice and subtitles. It works on your own computer and sends nothing anywhere.

```bash
swiftc -O scripts/film/render_film.swift -o /tmp/render_film
/tmp/render_film my-film.json my-film.mp4
```

**3. Watch it with someone who knows the place,** before any student does.

### What we got wrong first

In our early cartoons, a viewer took one of the narrator's lines for the mother's. The same computer voice read everything, so nothing showed who was speaking.

Now, when someone speaks, the picture moves to them, the others dim, and their name appears. Each speaker has a different pitch. The script also gets a blind check: a reviewer sees the lines *without* the names and lists everyone who could be saying each one. If a line could belong to the wrong person, the check flags it.

It isn't perfect. We wrote the six cartoon scripts before the drafting command existed, then ran this check on them. The line that confused our viewer is fixed, but the check still questions a few milder ones.

If you use a different video tool, the same rule helps: **make every speaker obvious.** You can [copy that section of our prompt](https://github.com/ashitpatel/lesson-scaffold-builder/blob/main/prompts/70-film-script.md).

## Use the cartoon as an extra

A cartoon with a computer voice can't do what a real mother's face does. So for the first lesson, we suggest this order:

1. **Show the real film,** if you have permission and a screen.
2. **Read the voices aloud,** if you don't.
3. **Then show the cartoon,** as a second story to try the same question on, or as a starting point if the real one is too close to home.

Some rules we kept, and suggest you keep too:

- **Ask the film's makers** before showing it outside their own programme.
- **No real faces, voices, names or footage** in the cartoon. Say on screen that it's made up.
- **Never show or say how a drug is used,** what it costs or where it comes from.
- **Tell a counsellor first,** and let any student step out.

## What we don't know

**Nobody has taught these lessons.** An AI model wrote the lessons, the scripts and the translations, and also played the local teachers. No teacher, counsellor or native speaker has checked them. We don't know whether a film, a cartoon or an open question changes what students do.

If you know one of these six places, the most useful thing you can do is watch its cartoon and [tell us what's wrong](https://github.com/ashitpatel/lesson-scaffold-builder/issues). They're all in walkthroughs [14](https://github.com/ashitpatel/lesson-scaffold-builder/tree/main/docs/walkthroughs/14-punjab-film-stronger) and [15](https://github.com/ashitpatel/lesson-scaffold-builder/tree/main/docs/walkthroughs/15-punjab-film-grownup). The series starts [here]({{ site.baseurl }}/from-lesson-to-classroom/).

{% include series.html %}
