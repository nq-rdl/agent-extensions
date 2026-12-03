"""Pin the analyse skill wording that must stay consistent with bootstrap and guardrails."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parent.parent
ANALYSE = REPO / "skills/data-request-analyse/SKILL.md"


def flat() -> str:
    return re.sub(r"\s+", " ", ANALYSE.read_text())


class AnalyseCarryAndCountText(unittest.TestCase):
    def test_no_stale_carry_rule(self):
        self.assertNotIn("A row does not carry", flat())

    def test_count_exception_never_written_by_agent(self):
        text = flat()
        self.assertIn("`count_exception`", text)
        self.assertIn("The agent never writes the field.", text)

    def test_unlocated_row_goes_into_carry_question(self):
        text = flat()
        self.assertIn("A row with no location goes into the one carry question", text)
        self.assertIn("never in a skip", text)

    def test_plausibility_sentences_are_short(self):
        text = flat()
        start = text.index("Return the inventory")
        end = text.index("Propose a count-only probe")
        for sentence in re.split(r"(?<=\.)\s+", text[start:end].strip()):
            self.assertLessEqual(len(sentence.split()), 25, sentence)
        self.assertNotIn("labels/format", text)
        self.assertNotIn("bounds/cost", text)


if __name__ == "__main__":
    unittest.main()
