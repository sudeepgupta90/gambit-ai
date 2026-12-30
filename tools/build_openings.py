"""Rebuild src/gambit_ai/data/openings.tsv from the lichess-org/chess-openings list (CC0).

Usage: python tools/build_openings.py FOLDER_WITH_THE_TSV_FILES REVISION
"""

import sys
from pathlib import Path

import chess

OUTPUT = Path(__file__).parents[1] / "src" / "gambit_ai" / "data" / "openings.tsv"


def main(folder: str, revision: str) -> None:
    names = {}
    for volume in "abcde":
        rows = (Path(folder) / f"{volume}.tsv").read_text(encoding="utf-8").splitlines()[1:]
        for row in rows:
            _, name, moves = row.split("\t")
            board = chess.Board()
            for word in moves.split():
                if not word[0].isdigit():
                    board.push_san(word)
            names[board.epd()] = name
    header = f"# From https://github.com/lichess-org/chess-openings (CC0), revision {revision}\n"
    lines = "".join(f"{position}\t{name}\n" for position, name in sorted(names.items()))
    OUTPUT.write_text(header + lines, encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
