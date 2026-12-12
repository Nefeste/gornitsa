#!/usr/bin/env python3
"""Prepare a blind pair. Adapted from studioigor-skill/scripts/ab.py (MIT, see LICENSE)."""
import argparse
import hashlib
import json
import random
import subprocess
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inspect(path):
    # Only trusted local captures. Keep the actual pixels and compression intact.
    info = subprocess.check_output([
        "magick", "identify", "-quiet", "-format", "%m %w %h %[profiles]|", str(path.resolve(strict=True))
    ], text=True)
    if info.count("|") != 1:
        raise ValueError("Expected a single still image")
    fmt, w, h, profiles = info[:-1].split(" ", 3)
    if fmt not in ("JPEG", "PNG") or profiles not in ("", "icc"):
        raise ValueError("Use PNG/JPEG captures without identifying profiles")
    return fmt, int(w), int(h), profiles


def prepare(rd, ref, cand, lens):
    if not lens.strip() or len(lens.splitlines()) != 1:
        raise ValueError("Give one neutral question")
    info = inspect(ref)
    if info != inspect(cand):
        raise ValueError("Reshoot at the same dimensions, format and profile types")
    ext = "jpg" if info[0] == "JPEG" else "png"
    sides = [("ref", ref.read_bytes()), ("cand", cand.read_bytes())]
    if sides[0][1] == sides[1][1]:
        raise ValueError("Identical files")
    random.SystemRandom().shuffle(sides)
    rd.mkdir(parents=True, mode=0o700)
    blind = rd / "blind"
    blind.mkdir()
    key = dict(lens=lens, ext=ext, width=info[1], height=info[2], sides={})
    for letter, (role, data) in zip("AB", sides):
        (blind / f"{letter}.{ext}").write_bytes(data)
        key["sides"][letter] = dict(role=role, sha256=digest(data))
    (rd / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--round", type=Path, required=True)
    p.add_argument("--ref", type=Path, required=True)
    p.add_argument("--cand", type=Path, required=True)
    p.add_argument("--lens", required=True)
    a = p.parse_args()
    try:
        prepare(a.round, a.ref, a.cand, a.lens)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
