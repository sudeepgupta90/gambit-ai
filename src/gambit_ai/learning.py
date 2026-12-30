"""Choose the few points a player can learn most from."""

import math
from collections import Counter
from dataclasses import dataclass

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import Leak
from gambit_ai.patterns import (
    AHEAD,
    MIN_OCCURRENCES,
    OPENING_GAMES,
    TITLES,
    WINNING,
    Chances,
    Context,
    OpeningRow,
    Pattern,
    after_opening,
    ahead_after_opening,
    reached_winning,
)
from gambit_ai.scoring import LAST_OPENING_MOVE, MISTAKE

MIN_CASES = 20  # of one kind of mistake, or chances for one, before comparing with the opponents
MIN_SHARE = 0.1  # of the games in question, before calling something a habit
LUCK = 0.01  # stricter than the usual 0.05, because eight kinds of mistake are compared at once

WORST_OF_MANY = 1.5  # times the usual margin, about 1 in 300, because the slowest of all openings is picked


@dataclass(frozen=True)
class WeakSpot:
    """A kind of mistake the player makes more often than the opponents do."""

    games: int
    pattern: Pattern
    chances: Chances | None  # to win what was missed, for the mistakes that miss something


@dataclass(frozen=True)
class WinsGivenAway:
    games: int  # with a winning position that were not won
    reached: int
    opponents_reached: int
    opponents_not_won: int
    cause: str | None  # the named one that most often gave the win away
    cause_games: int
    example: MoveFact | None


@dataclass(frozen=True)
class EarlyResignations:
    games: int
    resigned: int
    example: GameFacts


@dataclass(frozen=True)
class SlowOpening:
    """An opening that scores less than the others although the player comes out ahead."""

    games: int  # that were ahead after the opening
    row: OpeningRow
    example: MoveFact | None


@dataclass(frozen=True)
class FineOpenings:
    games: int  # that were ahead after the opening and not won
    ahead: int
    level: int
    behind: int
    example: MoveFact | None


@dataclass(frozen=True)
class OpeningMove:
    games: int
    leak: Leak


Point = WeakSpot | WinsGivenAway | EarlyResignations | SlowOpening | FineOpenings | OpeningMove


def find_points(
    games: list[GameFacts], context: Context, ranked: list[Pattern], chances: list[Chances], leaks: list[Leak]
) -> list[Point]:
    """Return the points with enough evidence, those that rest on the most games first."""
    points = [
        _weak_spot(games, ranked, chances),
        _wins_given_away(games, context),
        _early_resignations(context),
        _slow_opening(games, context.openings) or _fine_openings(games),
        OpeningMove(leaks[0].costly, leaks[0]) if leaks else None,
    ]
    return sorted((point for point in points if point), key=lambda point: point.games, reverse=True)


def beyond_luck(more: int, fewer: int) -> bool:
    """Sign test: whether a fair coin would so rarely give this many heads (`more`) against tails.

    Each game counts once, for the side with more cases, because mistakes within a game depend on each other.
    Games where both sides are equal say nothing and are left out.
    """
    tosses = more + fewer
    return sum(math.comb(tosses, heads) for heads in range(more, tosses + 1)) / 2**tosses < LUCK


def _weak_spot(games: list[GameFacts], ranked: list[Pattern], chances: list[Chances]) -> WeakSpot | None:
    spots = []
    for pattern in ranked:
        mine = [_cases(game.moves, pattern.key) for game in games]
        theirs = [_cases(game.opponent_moves, pattern.key) for game in games]
        more = sum(a > b for a, b in zip(mine, theirs))
        fewer = sum(a < b for a, b in zip(mine, theirs))
        if pattern.occurrences < MIN_CASES or not beyond_luck(more, fewer):
            continue
        offered = _chances_for(pattern.key, chances)
        if offered and not _found_less(offered):
            continue
        spots.append(WeakSpot(sum(count > 0 for count in mine), pattern, offered))
    return max(spots, key=lambda s: s.pattern.occurrences - s.pattern.opponents, default=None)


def _cases(moves: list[MoveFact], key: str) -> int:
    return sum(move.cause is not None and move.cause.key == key for move in moves)


def _chances_for(key: str, chances: list[Chances]) -> Chances | None:
    """Add up the chances that this kind of mistake misses, or return None if it misses nothing countable."""
    if key == "missed_mate":
        rows = [row for row in chances if row.kind.startswith("mate")]
    elif key == "missed_material":
        rows = [row for row in chances if row.kind == "hanging piece"]
    elif key == "missed_tactic":
        rows = [row for row in chances if row.kind != "hanging piece" and not row.kind.startswith("mate")]
    else:
        return None
    return Chances(
        key,
        sum(row.found for row in rows),
        sum(row.missed for row in rows),
        sum(row.total for row in rows),
        sum(row.opponents_found for row in rows),
        sum(row.opponents_total for row in rows),
    )


def _found_less(chances: Chances) -> bool:
    """Whether the player found a smaller share. Otherwise more misses only mean more chances."""
    if min(chances.total, chances.opponents_total) < MIN_CASES:
        return False
    return chances.found / chances.total < chances.opponents_found / chances.opponents_total


def _wins_given_away(games: list[GameFacts], context: Context) -> WinsGivenAway | None:
    if not _is_habit(context.winning_not_won, context.reached_winning):
        return None
    mistakes = turning_points(games)
    causes = Counter(m.cause.key for m in mistakes if m.cause and m.cause.key in TITLES)
    cause, count = max(causes.items(), key=lambda item: item[1], default=(None, 0))
    if count < MIN_OCCURRENCES:
        cause, count = None, 0
    examples = [m for m in mistakes if cause is None or (m.cause and m.cause.key == cause)]
    theirs = [g for g in games if reached_winning(g, opponent=True)]
    return WinsGivenAway(
        context.winning_not_won,
        context.reached_winning,
        len(theirs),
        sum(g.game.score > 0 for g in theirs),
        cause,
        count,
        examples[0] if examples else None,
    )


def turning_points(games: list[GameFacts]) -> list[MoveFact]:
    """Return the mistake that gave each win away, costliest first."""
    mistakes = [_gave_win_away(g) for g in games if reached_winning(g) and g.game.score < 1]
    return sorted((m for m in mistakes if m), key=lambda m: m.loss, reverse=True)


def _gave_win_away(facts: GameFacts) -> MoveFact | None:
    """Return the costliest mistake from the player's last winning position on."""
    winning = [index for index, move in enumerate(facts.moves) if move.win_before >= WINNING]
    return _costliest(facts.moves[winning[-1]:]) if winning else None


def _costliest(moves: list[MoveFact]) -> MoveFact | None:
    return max((m for m in moves if m.loss >= MISTAKE), key=lambda m: m.loss, default=None)


def _early_resignations(context: Context) -> EarlyResignations | None:
    early = context.early_resignations
    if not _is_habit(len(early), context.resignations):
        return None
    return EarlyResignations(len(early), context.resignations, max(early, key=lambda g: g.final_win_chance))


def _is_habit(count: int, total: int) -> bool:
    return count >= MIN_OCCURRENCES and count >= MIN_SHARE * total


def _slow_opening(games: list[GameFacts], openings: list[OpeningRow]) -> SlowOpening | None:
    slow = [row for row in openings if _gap(row) > 0]
    if not slow:
        return None
    row = max(slow, key=_gap)
    ahead = [
        g
        for g in ahead_after_opening(games)
        if g.opening.family == row.name and g.game.player_is_white == (row.colour == "White")
    ]
    return SlowOpening(row.ahead.games, row, _lost_later(ahead))


def _gap(row: OpeningRow) -> float:
    """How far the score when ahead is below that of the other openings, beyond the range luck explains."""
    mine, others = row.ahead, row.detail.others_ahead
    if min(mine.games, others.games) < OPENING_GAMES:
        return 0.0
    return others.score - mine.score - WORST_OF_MANY * math.hypot(mine.margin, others.margin)


def _fine_openings(games: list[GameFacts]) -> FineOpenings | None:
    positions = [win for g in games if (win := after_opening(g)) is not None]
    ahead = ahead_after_opening(games)
    not_won = [g for g in ahead if g.game.score < 1]
    behind = sum(win < 100 - AHEAD for win in positions)
    if len(not_won) < MIN_OCCURRENCES or not beyond_luck(len(ahead), behind):
        return None
    level = len(positions) - len(ahead) - behind
    return FineOpenings(len(not_won), len(ahead), level, behind, _lost_later(ahead))


def _lost_later(games: list[GameFacts]) -> MoveFact | None:
    """Return the costliest mistake after the opening in the games that were not won."""
    return _costliest([m for g in games if g.game.score < 1 for m in g.moves if m.move_number > LAST_OPENING_MOVE])
