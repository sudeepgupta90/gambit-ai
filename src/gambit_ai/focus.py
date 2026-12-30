"""Choose the one thing to work on this week, and remember it."""

import json
import os
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

import chess

from gambit_ai.learning import OpeningMove, Point, WeakSpot, WinsGivenAway
from gambit_ai.patterns import TITLES, Pattern

DAYS = 7  # long enough to practise one thing, short enough not to get bored
FORMAT = 1  # of the stored file; raise it when the fields change


@dataclass(frozen=True)
class Focus:
    """What to work on. It holds no numbers, because those change with every new game."""

    kind: str  # "mistake", "wins" (given away) or "opening" (a move to change)
    cause: str | None = None  # the kind of mistake; for wins, the one that gave most away, if any
    fen: str = ""  # these three are for an opening move
    played: str = ""
    better: str = ""


@dataclass(frozen=True)
class Week:
    focus: Focus
    started: date
    number: int  # counts the player's weeks, so that each can bring other positions

    @property
    def last_day(self) -> date:
        return self.started + timedelta(days=DAYS - 1)


def choose_focus(points: list[Point], ranked: list[Pattern]) -> Focus | None:
    """Return the first point that can be trained, else the costliest kind of mistake, else None."""
    for point in points:
        if isinstance(point, WeakSpot):
            return Focus("mistake", point.pattern.key)
        if isinstance(point, WinsGivenAway):
            return Focus("wins", point.cause)
        if isinstance(point, OpeningMove):
            return Focus("opening", fen=point.leak.fen, played=point.leak.played, better=point.leak.better)
    return Focus("mistake", ranked[0].key) if ranked else None


def this_week(stored: Week | None, choice: Focus | None, today: date, new: bool = False) -> Week | None:
    """Return the stored week until it ends, and then, or if `new`, one that starts today with `choice`."""
    if stored and not new and 0 <= (today - stored.started).days < DAYS:
        return stored
    if choice is None:
        return None
    return Week(choice, today, stored.number + 1 if stored else 1)


def load_week(path: Path) -> Week | None:
    """Return the stored week, or None if there is none that makes sense."""
    try:
        return _week(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def save_week(path: Path, week: Week | None) -> None:
    """Store the week in one step, so that a crash cannot leave half a file. None forgets the stored one."""
    if week is None:
        path.unlink(missing_ok=True)
        return
    data = {"version": FORMAT, "started": week.started.isoformat(), "number": week.number, "focus": asdict(week.focus)}
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_name(f"{path.name}.new")
    unfinished.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(unfinished, path)


def _week(data: dict) -> Week:
    """Return the week in this data, or raise an error if anything in it is wrong."""
    focus, number = Focus(**data["focus"]), data["number"]
    if focus.kind == "opening":
        board = chess.Board(focus.fen)
        board.parse_san(focus.played)
        board.parse_san(focus.better)
    elif focus.cause not in {"mistake": [*TITLES], "wins": [None, *TITLES]}[focus.kind]:
        raise ValueError("unknown kind of mistake")
    if data["version"] != FORMAT or type(number) is not int or number < 1:
        raise ValueError("unknown format")
    return Week(focus, date.fromisoformat(data["started"]), number)
