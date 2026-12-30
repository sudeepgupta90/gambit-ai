"""Put together what a player does in one week: the focus, a task and positions from the player's own games."""

from dataclasses import dataclass
from datetime import date

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.focus import Change, Chosen, Focus, Learn, Place, Replay, Task, Week, change_from, choose_focus
from gambit_ai.learning import Point, find_points, turning_points
from gambit_ai.lines import Leak, find_leaks
from gambit_ai.patterns import (
    MISSED_WINS,
    PRACTICE,
    WINNING,
    Pattern,
    find_chances,
    find_patterns,
    summarise,
    worst_per_game,
)
from gambit_ai.scoring import LAST_OPENING_MOVE, MISTAKE

CLEAR = 5  # points of win chance by which the best move must beat the second best, or both are good answers


@dataclass(frozen=True)
class Findings:
    """What the player's games show, as far as a plan needs it."""

    games: list[GameFacts]
    ranked: list[Pattern]
    points: list[Point]
    leaks: list[Leak]
    lessons: list[Learn]


def find(games: list[GameFacts]) -> Findings:
    context, leaks = summarise(games), find_leaks(games)
    ranked, _ = find_patterns(games)
    points = find_points(games, context, ranked, find_chances(games), leaks)
    lessons = [
        Learn(row.lesson.path.colour, row.lesson.path.family, row.lesson.path.variation)
        for opening in context.openings
        for row in opening.variations
        if row.lesson
    ]
    return Findings(games, ranked, points, leaks, lessons)


def this_week(found: Findings, stored: Week | None, today: date, new: bool = False) -> Week:
    """Return the stored week until it ends, and then, or if `new`, another one. Its focus is None if nothing stands out."""
    choice = choose_focus(found.points, found.ranked)
    if stored and stored.includes(today) and not (new and choice):
        return stored
    return start_week(found, choice, stored, today)


def start_week(found: Findings, focus: Focus | None, before: Week | None, today: date) -> Week:
    """Return a week that starts today, with another task and other positions than the week before."""
    number = before.number + 1 if before else 1
    task = _pick_task(focus, found, number)
    positions, seen = _pick_positions(focus, found, task, before.seen if before else ())
    # A focus replaced on its first day was never worked on.
    history = tuple(chosen for chosen in before.history if chosen.started < today) if before else ()
    if focus:
        history += (Chosen(focus, today),)
    return Week(focus, today, number, task, positions, seen, history)


def same_squares(fen: str, other: str) -> bool:
    """Whether two positions are equal but for the move counters, which differ between games."""
    return _squares(fen) == _squares(other)


def _squares(fen: str) -> str:
    return " ".join(fen.split()[:4])


def _pick_task(focus: Focus | None, found: Findings, number: int) -> Task | None:
    if focus and focus.kind == "opening":
        return focus.change
    # The costliest move to change comes first, and then the lessons, so that they do not wait for weeks.
    changes = [change_from(leak) for leak in found.leaks]
    options = [*changes[:1], *found.lessons, *changes[1:]]
    if options:
        return options[(number - 1) % len(options)]
    if not found.games:
        return None
    lost = [g for g in found.games if g.game.score == 0]
    return Replay(max(lost or found.games, key=lambda g: g.game.end_time).game.id, bool(lost))


def _pick_positions(
    focus: Focus | None, found: Findings, task: Task | None, seen: tuple[Place, ...]
) -> tuple[tuple[Place, ...], tuple[Place, ...]]:
    """Return the costliest fitting positions not seen yet, and all seen by now. When all were seen, start again."""
    shown = _squares(task.fen) if isinstance(task, Change) else None  # the task gives its answer away
    fitting = {}
    for move in _fitting(focus, found.games):
        if _squares(move.fen) != shown:
            fitting.setdefault(_squares(move.fen), move)
    past = {_place(m): _squares(m.fen) for g in found.games for m in g.moves if _place(m) in set(seen)}
    fresh = [move for squares, move in fitting.items() if squares not in past.values()]
    if not fresh:
        fresh = list(fitting.values())
        seen = tuple(place for place in seen if past.get(place) not in fitting)
    picked = tuple(_place(move) for move in fresh[:PRACTICE])
    return picked, seen + picked


def _place(move: MoveFact) -> Place:
    return move.game.id, move.ply


def _fitting(focus: Focus | None, games: list[GameFacts]) -> list[MoveFact]:
    """Return the mistakes that fit the focus and have a clear answer, the most useful first."""
    if focus is None:
        return worst_per_game(games, lambda m: m.cause.key in MISSED_WINS and _is_clear(m))
    if focus.kind == "mistake":
        return worst_per_game(games, lambda m: m.cause.key == focus.cause and _is_clear(m))
    if focus.kind == "wins":
        # Those lost for the reason in the focus come first.
        return sorted(filter(_is_clear, turning_points(games)), key=lambda m: m.cause.key != focus.cause)
    early = [m for g in games for m in g.moves if m.move_number <= LAST_OPENING_MOVE and m.loss >= MISTAKE]
    return sorted(filter(_is_clear, early), key=lambda m: m.loss, reverse=True)


def _is_clear(move: MoveFact) -> bool:
    """Whether the move played no longer wins, and no other move is about as good as the best."""
    return move.win_before - move.loss < WINNING and move.lead is not None and move.lead >= CLEAR
