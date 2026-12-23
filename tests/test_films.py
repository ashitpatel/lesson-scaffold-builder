"""The story films in docs/walkthroughs: each script is complete, labelled and drawable."""
import json
import unittest
from pathlib import Path

from lsb import film as lsb_film

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = sorted(ROOT.glob("docs/walkthroughs/*/films/*.json"))


class Films(unittest.TestCase):
    def test_there_are_films_to_check(self):
        self.assertEqual(len(SCRIPTS), 6)

    def test_every_script_is_labelled_drawable_and_rendered(self):
        for path in SCRIPTS:
            film = json.loads(path.read_text())
            with self.subTest(film=path.stem):
                # the disclosure is on screen throughout (badge) and spoken first (intro)
                for key in ("badge", "intro", "outro", "title_en", "intro_en", "outro_en"):
                    self.assertTrue(film[key].strip(), key)
                self.assertIn("made-up story", film["intro_en"])
                self.assertTrue(path.with_suffix(".mp4").exists())
                self.assertIn("n", film["voices"])
                self.assertEqual(lsb_film.problems(film), [])  # drawable, and no two speakers alike


if __name__ == "__main__":
    unittest.main()
