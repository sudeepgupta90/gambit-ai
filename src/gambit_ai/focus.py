"""Choose the one thing to work on, and store the week that is built on it."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

import chess

from gambit_ai.learning import OpeningMove, Point, WeakSpot, WinsGivenAway
from gambit_ai.lines import Leak
from gambit_ai.paths import PATHS
from gambit_ai.patterns import MIN_OCCURRENCES, TITLES, Pattern

DAYS = 7  # long enough to practise one thing, short enough not to get bored
FORMAT = 3  # of the stored file; raise it when the fields change
NO_HISTORY = 2  # the format before the history was added, which is still read


@dataclass(frozen=True)
class Change:
    """An opening move to change. Like all that is stored, it holds no numbers, because new games change those."""

    fen: str
    played: str
    better: str
    moves: str  # one way to reach the position; empty for the start of the game


@dataclass(frozen=True)
class Learn:
    """The variation of an opening to learn."""

    colour: str
    family: str
    variation: str


@dataclass(frozen=True)
class Replay:
    game: str  # its ID, which is also its link
    lost: bool


Task = Change | Learn | Replay
TASKS = {"change": Change, "learn": Learn, "replay": Replay}  # by their names in the stored file
Place = tuple[str, int]  # the ID of a game and the half-moves played before the position


@dataclass(frozen=True)
class Focus:
    kind: str  # "mistake", "wins" (given away) or "opening" (a move to change)
    cause: str | None = None  # the kind of mistake; for wins, the one that gave most away, if any
    change: Change | None = None  # for an opening


@dataclass(frozen=True)
class Chosen:
    """A focus and the first day of the week it was chosen for."""

    focus: Focus
    started: date


@dataclass(frozen=True)
class Week:
    focus: Focus | None  # None for the general plan, which is never stored
    started: date
    number: int  # counts the player's weeks, so that each can bring another task
    task: Task | None = None
    positions: tuple[Place, ...] = ()
    seen: tuple[Place, ...] = ()  # the positions of this week and of those before
    history: tuple[Chosen, ...] = ()  # one for each week with a focus, this one last

    @property
    def last_day(self) -> date:
        return self.started + timedelta(days=DAYS - 1)

    def includes(self, day: date) -> bool:
        return self.started <= day <= self.last_day


def choose_focus(points: list[Point], ranked: list[Pattern]) -> Focus | None:
    """Return the first point that can be trained, else the costliest kind of mistake, else None."""
    for point in points:
        if isinstance(point, WeakSpot):
            return Focus("mistake", point.pattern.key)
        if isinstance(point, WinsGivenAway):
            return Focus("wins", point.cause)
        # A move that was costly in two or three games is worth a task, but not a week.
        if isinstance(point, OpeningMove) and point.leak.costly >= MIN_OCCURRENCES:
            return Focus("opening", change=change_from(point.leak))
    return Focus("mistake", ranked[0].key) if ranked else None


def change_from(leak: Leak) -> Change:
    return Change(leak.fen, leak.played, leak.better, leak.moves)


SENSELESS = (ValueError, TypeError, KeyError, AttributeError, RecursionError)  # what wrong data can raise


def load_week(path: Path) -> Week | None:
    """Return the stored week, or None if there is none that makes sense."""
    try:
        return _week(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, *SENSELESS):
        return None


def save_week(path: Path, week: Week) -> None:
    """Store the week in one step, so that a crash or another run cannot leave half a file."""
    data = {"version": FORMAT} | asdict(week)
    if week.task:
        [kind] = [name for name, task in TASKS.items() if isinstance(week.task, task)]
        data["task"]["kind"] = kind
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, unfinished = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.")
    try:
        with open(handle, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, default=date.isoformat)
        os.replace(unfinished, path)
    except BaseException:
        os.unlink(unfinished)
        raise


def _week(data: dict) -> Week:
    """Return the week in this data, or raise an error if anything in it is wrong."""
    number, version = data["number"], data["version"]
    if version not in (NO_HISTORY, FORMAT) or type(number) is not int or number < 1:
        raise ValueError("unknown format")
    running = _chosen(data["focus"], data["started"])
    return Week(
        running.focus,
        running.started,
        number,
        _task(**data["task"]) if data["task"] else None,
        _places(data["positions"]),
        _places(data["seen"]),
        _history(data.get("history")) or (running,),
    )


def _history(data: object) -> tuple[Chosen, ...]:
    """Return the entries that make sense. One that does not, such as a kind no longer known, must not cost the rest."""
    history = []
    for entry in data if isinstance(data, list) else []:
        try:
            history.append(_chosen(**entry))
        except SENSELESS:
            pass
    return tuple(history)


def _chosen(focus: dict, started: str) -> Chosen:
    return Chosen(_focus(**focus), date.fromisoformat(started))


def _focus(kind: str, cause: str | None = None, change: dict | None = None) -> Focus:
    if kind == "opening":
        return Focus(kind, change=_task("change", **change))
    if cause not in {"mistake": [*TITLES], "wins": [None, *TITLES]}[kind]:
        raise ValueError("unknown kind of mistake")
    return Focus(kind, cause)


def _task(kind: str, **fields) -> Task:
    task = TASKS[kind](**fields)
    if isinstance(task, Change):
        board = chess.Board(task.fen)
        board.parse_san(task.played)
        board.parse_san(task.better)
        known = isinstance(task.moves, str)
    elif isinstance(task, Learn):
        known = task in [Learn(path.colour, path.family, path.variation) for path in PATHS]
    else:
        known = isinstance(task.game, str) and isinstance(task.lost, bool)
    if not known:
        raise ValueError("unknown task")
    return task


def _places(data: list) -> tuple[Place, ...]:
    if not all(isinstance(game, str) and type(ply) is int for game, ply in data):
        raise ValueError("unknown position")
    return tuple((game, ply) for game, ply in data)
