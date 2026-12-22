"""Generated browser-assistant files are in sync with prompt/ sources."""

import re
import subprocess
import sys
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
from lsb.render import card_names  # noqa: E402


class DistInSync(unittest.TestCase):
    def test_build_check_passes(self):
        proc = subprocess.run([sys.executable, "scripts/build.py", "--check"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class FullPrompt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = build.render()["dist/full-prompt.md"].decode()
        cls.codes = re.findall(r"Check code \d of 3: ([A-Z]+-\d{4})", cls.text)

    def test_carries_every_card_and_check(self):
        for card in card_names():
            self.assertRegex(self.text, rf"(?m)^## {card} ")
        for n in range(1, 22):
            self.assertEqual(len(re.findall(rf"(?m)^\| G{n:02d} ", self.text)), 1, f"G{n:02d}")

    def test_has_no_pipeline_leftovers(self):
        for leftover in ("{{", "prompts/", "source_trace", "attached as files"):
            self.assertNotIn(leftover, self.text)

    def test_check_codes_sit_at_the_start_middle_and_end(self):
        self.assertEqual(len(set(self.codes)), 3)
        first, middle, last = (self.text.index(c) / len(self.text) for c in self.codes)
        self.assertLess(first, 0.01)
        self.assertTrue(0.4 < middle < 0.75, middle)
        self.assertGreater(last, 0.99)

    def test_check_codes_change_with_the_text(self):
        other = build.full_prompt(build.strip_title(build.PROMPT.read_text(encoding="utf-8")), "9.9.9")
        self.assertFalse(set(self.codes) & set(re.findall(r"[A-Z]+-\d{4}", other)))


class PageLink(unittest.TestCase):
    def test_link_names_the_page_and_never_gives_away_a_code(self):
        proc = subprocess.run([sys.executable, "scripts/build.py", "--page-link", "--ref", "a-branch"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(proc.stdout.strip()).query)
        message = query["q"][0]
        self.assertIn("/blob/a-branch/dist/full-prompt.md", message)
        self.assertLessEqual(len(message), build.PAGE_MESSAGE_LIMIT)
        self.assertNotRegex(message, r"[A-Z]+-\d{4}")

    def test_only_the_google_link_uses_it(self):
        links = build.try_links(build.KICKOFF.read_text(encoding="utf-8"))
        self.assertEqual(links["Google AI Mode"], build.page_link("main"))
        for name in ("ChatGPT", "Claude"):
            self.assertNotIn("full-prompt.md", links[name])


if __name__ == "__main__":
    unittest.main()
