# Film renderer

Draws a short animated film from a JSON script: flat cartoon scenes, a computer voice, and subtitles. It made the six films in [walkthrough 14](../../docs/walkthroughs/14-punjab-film-stronger/) and [walkthrough 15](../../docs/walkthroughs/15-punjab-film-grownup/). It is separate from the pipeline: LSB makes the teacher cards. You can write the film script yourself, or have [`lsb.film`](../../docs/technical.md#film-scripts) draft it. Either way, `python3 -m lsb.film check my-film.json` tells you where a viewer could lose track of who is speaking.

It needs a Mac with Xcode's command-line tools and a system voice for the film's language. Nothing is downloaded or sent anywhere.

```bash
swiftc -O scripts/film/render_film.swift -o /tmp/render_film
```

```bash
/tmp/render_film docs/walkthroughs/14-punjab-film-stronger/films/madurai.json /tmp/madurai.mp4 --stills /tmp/madurai-stills
```

## Who is speaking

A line with no `"v"` is the narrator's. A line with `"v": "m"` belongs to cast member `m`, who must be in the scene and have a `name` (and a `name_en`). When someone speaks:

- there is a longer pause first, while the camera moves to them and the others dim;
- their name appears on a tab in the colour of their clothes, and the caption is in quotation marks;
- their mouth opens and closes with the sound.

Many languages have only one good voice on a Mac. `pitch` makes one voice into several (below 1 is deeper), and `pace` slows a speaker down. Keep people who share a scene, or speak one after the other, well apart. Try not to mix the narrator and a character in one scene about feelings: viewers take the whole speech as the character's.

The renderer stops with an error if a caption doesn't fit, a voice produces no sound, two speakers sound the same, or a speaker has no name or isn't in the scene.

Rules the six films follow, checked by `tests/test_films.py` where a test can check them:

- Every frame says that the story is animated and the characters are fictional, and the film opens by saying the story is made up.
- No real person's face, voice, name or footage.
- A drug is only an abstract dark shape. Never show or name a method, amount, price or source.
- Someone local, and someone who knows the topic, watches the film before students do.
