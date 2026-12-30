"""Keep downloaded games and engine evaluations in SQLite."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PositionEval:
    ply: int  # half-moves played before this position
    depth: int
    cp: int  # from the side to move's view
    best: str | None  # UCI; None when the game is over
