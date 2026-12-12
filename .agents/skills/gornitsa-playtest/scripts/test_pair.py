"""Offline regression tests for the blind review protocol."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ab import prepare
from reveal import reveal


@unittest.skipUnless(shutil.which("magick"), "ImageMagick 7 required")
class PairTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.rd = base / "round"
        self.ref, self.cand = base / "old.png", base / "new.png"
        for path, color in [(self.ref, "red"), (self.cand, "blue")]:
            subprocess.run(["magick", "-size", "4x4", "xc:" + color, "-strip", str(path)], check=True)
        prepare(self.rd, self.ref, self.cand, "Which is clearer?")
        self.verdict = self.rd / "verdict.md"

    def test_mapping_and_history(self):
        self.assertEqual({p.name for p in (self.rd / "blind").iterdir()}, {"A.png", "B.png"})
        a = (self.rd / "blind/A.png").read_bytes()
        vote = "WINNER: A\nGAP: clearer\n"
        self.verdict.write_text(vote)
        self.assertEqual(reveal(self.rd), "ref" if a == self.ref.read_bytes() else "cand")
        self.assertEqual(self.verdict.read_text(), vote)
        with self.assertRaises(FileExistsError):
            reveal(self.rd)
        with self.assertRaises(FileExistsError):
            prepare(self.rd, self.ref, self.cand, "Again?")
        self.assertEqual(json.loads((self.rd / "outcome.json").read_bytes())["winner"], "A")

    def test_tie(self):
        self.verdict.write_bytes(b"WINNER: TIE\r\nGAP: equivalent\r\n")
        self.assertEqual(reveal(self.rd), "tie")

    def test_bad_verdict_before_key(self):
        (self.rd / "key.json").unlink()
        for vote in ["WINNER: A\nGAP:  ", "WINNER: B\nWINNER: A\nGAP: why",
                     "WINNER: A\nGAP: one\nGAP: two", "WINNER: A or B\nGAP: why"]:
            self.verdict.write_text(vote)
            with self.assertRaises(ValueError):
                reveal(self.rd)

    def test_changed_picture(self):
        self.verdict.write_text("WINNER: B\nGAP: clearer")
        (self.rd / "blind/B.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Frame changed"):
            reveal(self.rd)
        self.assertFalse((self.rd / "outcome.json").exists())

    def test_bad_inputs(self):
        new = self.rd.parent / "another"
        with self.assertRaisesRegex(ValueError, "Identical"):
            prepare(new, self.ref, self.ref, "Test?")
        subprocess.run(["magick", "-size", "4x5", "xc:blue", "-strip", str(self.cand)], check=True)
        with self.assertRaisesRegex(ValueError, "Reshoot"):
            prepare(new, self.ref, self.cand, "Test?")
        self.assertFalse(new.exists())
