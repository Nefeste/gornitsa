#!/usr/bin/env python3
"""Reveal one frozen verdict. Adapted from studioigor-skill/scripts/reveal.py (MIT, see LICENSE)."""
import argparse
import json
import re
from pathlib import Path

from ab import digest


def reveal(rd):
    verdict = (rd / "verdict.md").read_bytes()
    match = re.fullmatch(r"WINNER: (A|B|TIE)\r?\nGAP: ([^\s][^\r\n]*)\r?\n?", verdict.decode())
    if not match:
        raise ValueError("Expected exactly two lines: WINNER: A|B|TIE and GAP: <observation>")
    winner, gap = match.groups()
    key = json.loads((rd / "key.json").read_bytes())
    sides = key["sides"]
    if key["ext"] not in ("jpg", "png") or set(sides) != {"A", "B"} or sorted(
        side["role"] for side in sides.values()
    ) != ["cand", "ref"]:
        raise ValueError("Invalid key")
    for letter, side in sides.items():
        frame = rd / "blind" / (letter + "." + key["ext"])
        if frame.is_symlink() or digest(frame.read_bytes()) != side["sha256"]:
            raise ValueError("Frame changed")
    result = dict(**key, winner=winner, gap=gap, verdict_sha256=digest(verdict),
                  preferred="tie" if winner == "TIE" else sides[winner]["role"])
    with (rd / "outcome.json").open("x", encoding="utf8") as out:
        json.dump(result, out, indent=2, ensure_ascii=False)
        out.write("\n")
    return result["preferred"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("round", type=Path)
    a = p.parse_args()
    try:
        print(reveal(a.round))
    except (KeyError, ValueError, OSError, TypeError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
