"""Name the opening of a game from the positions it reached."""

from dataclasses import dataclass
from functools import cache
from importlib.resources import files

import chess


@dataclass(frozen=True)
class Opening:
    family: str
    variation: str | None
    plies: int  # half-moves played when the last named position was reached


def find_opening(positions: list[chess.Board]) -> Opening | None:
    """Return the opening named by the last position on the list, or None. Move order does not matter."""
    names = _names()
    for plies in range(len(positions) - 1, -1, -1):
        name = names.get(positions[plies].epd())
        if name:
            family, _, rest = name.partition(": ")
            return Opening(family, rest.split(",")[0] or None, plies)
    return None


@cache
def _names() -> dict[str, str]:
    text = files("gambit_ai").joinpath("data/openings.tsv").read_text(encoding="utf-8")
    return dict(line.split("\t") for line in text.splitlines() if not line.startswith("#"))
