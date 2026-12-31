"""Measure how a player likes to play, compared with their opponents.

Style is what a player does when several moves are about equally good, so mistakes are left out. Many measures were
tried on one player's games, and these four were the most stable.
"""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

import chess

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.scoring import LAST_OPENING_MOVE, PIECE_VALUES

MIN_GAMES = 100
MIN_CASES = 20  # for each side with each colour, before comparing
LEVEL = 25, 75  # win chance; in won and lost positions other things decide
SAME_WORTH = 5  # points of win chance between two moves that are about equally good
# In standard errors. With 2, more than 10 in 100 players without a style would seem to have one; with 3, one or two.
MIN_ERRORS = 3
# In each half of the games and with each colour, the same way. This only keeps out a habit that is not there in one.
MIN_PART_ERRORS = 1
LATE_ERRORS = 2  # to say that a habit is there after the first ten moves too
MIN_RATIO = 1.2  # with many games even a tiny difference is certain, but not worth telling
LONGEST_THINK = 120  # seconds; one long pause should not decide the average

TAKING, CHECKS, CASTLING, PACE = "taking", "checks", "castling", "pace"
LATE = {TAKING: "taking late", CHECKS: "checks late"}  # the same after the first ten moves
ROMANTIC, CLASSICAL, HYPERMODERN = "romantic", "classical", "hypermodern"
# By the leans in taking and in checks. This rests on a reading of chess books, not on measured games of the masters.
# The fourth pair fits no school well. Schools that differ in training rather than in moves, such as the Soviet one,
# cannot be told from these counts and are not here.
SCHOOLS = {(1, 1): ROMANTIC, (1, -1): CLASSICAL, (-1, -1): HYPERMODERN}

Counts = dict[str, tuple[float, int]]  # by habit: the total and the number of cases


@dataclass(frozen=True)
class Habit:
    key: str
    mine: float  # a share, or seconds for the pace
    theirs: float
    lean: int  # 1 if the player clearly does it more than the opponents, -1 if less, 0 if neither is clear
    only_early: bool = False  # after the first ten moves there is no certain difference
    # The player and the opponents with White, and then with Black, if the difference is clear but not the same way
    colours: tuple[tuple[float, float], tuple[float, float]] | None = None


@dataclass(frozen=True)
class Example:
    key: str
    move: MoveFact
    other: str  # SAN: the computer's choice, which is the capture or check left out, or a quiet move


@dataclass(frozen=True)
class Style:
    habits: list[Habit]  # those with enough cases with both colours
    school: str | None
    examples: list[Example]


def find_style(games: list[GameFacts]) -> Style | None:
    """Return the player's style, or None if there are too few games to tell."""
    if len(games) < MIN_GAMES:
        return None
    games = sorted(games, key=lambda g: (g.game.end_time, g.game.id))
    counts = [_count_game(facts) for facts in games]
    habits = [habit for key in (TAKING, CHECKS, CASTLING, PACE) if (habit := _habit(key, games, counts))]
    leans = {habit.key: habit.lean for habit in habits}
    examples = [_example(games, key, leans[key]) for key in (TAKING, CHECKS) if leans.get(key)]
    return Style(habits, SCHOOLS.get((leans.get(TAKING), leans.get(CHECKS))), [e for e in examples if e])


def _count_game(facts: GameFacts) -> tuple[Counts, Counts]:
    """Count the habits of the player and of the opponent in one game."""
    before = {m.ply + 1: m for m in facts.moves + facts.opponent_moves}
    return _count(facts, facts.moves, before), _count(facts, facts.opponent_moves, before)


def _count(facts: GameFacts, moves: list[MoveFact], before: dict[int, MoveFact]) -> Counts:
    cases = defaultdict(list)
    for move in moves:
        if move.played.startswith("O-O"):
            cases[CASTLING].append(move.played.startswith("O-O-O"))
        if move.seconds_spent is not None:
            cases[PACE].append(min(move.seconds_spent, LONGEST_THINK))
        if _is_free(facts, move, before.get(move.ply)):
            can_take, can_check = _chances(move.fen)
            if can_take:
                cases[TAKING].append(_takes(move.played))
            if can_check:
                cases[CHECKS].append(_checks(move.played))
            if move.move_number > LAST_OPENING_MOVE:
                cases[LATE[TAKING]] += [_takes(move.played)] * can_take
                cases[LATE[CHECKS]] += [_checks(move.played)] * can_check
    return {key: (sum(values), len(values)) for key, values in cases.items()}


def _chances(fen: str) -> tuple[bool, bool]:
    """Whether the side to move can take something without losing material, and whether it can give such a check."""
    board = chess.Board(fen)
    checks = (move for move in board.legal_moves if board.gives_check(move))
    return any(_is_sound(board, m) for m in board.generate_legal_captures()), any(_is_sound(board, m) for m in checks)


def _is_sound(board: chess.Board, move: chess.Move) -> bool:
    """Whether the move loses no material on its square."""
    return _value(board, move.to_square) >= _value(board, move.from_square) or _net(board, move) >= 0


def _net(board: chess.Board, move: chess.Move) -> int:
    """Return the material that the move wins if both sides then take on that square for as long as it pays."""
    taken = 1 if board.is_en_passant(move) else _value(board, move.to_square)
    return taken - _pays_back(_after(board, move), move.to_square)


def _pays_back(board: chess.Board, square: chess.Square) -> int:
    """Return what the side to move wins by taking on the square, with its cheapest piece first, or 0."""
    if not board.attackers_mask(board.turn, square):  # the usual case, and much faster than looking for legal moves
        return 0
    takes = list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]))
    if not takes:
        return 0
    cheapest = min(takes, key=lambda move: _value(board, move.from_square))
    return max(0, _value(board, square) - _pays_back(_after(board, cheapest), square))


def _value(board: chess.Board, square: chess.Square) -> int:
    return PIECE_VALUES.get(board.piece_type_at(square), 0)


def _after(board: chess.Board, move: chess.Move) -> chess.Board:
    after = board.copy(stack=False)
    after.push(move)
    return after


def _is_free(facts: GameFacts, move: MoveFact, before: MoveFact | None) -> bool:
    """Whether the player had more than one good move in a level position, and played a good one."""
    return (
        move.ply >= facts.opening.plies
        and LEVEL[0] <= move.win_before <= LEVEL[1]
        and move.lead is not None
        and move.lead < SAME_WORTH
        and move.loss < SAME_WORTH
        and not (before and (_takes(before.played) or _checks(before.played)))  # those ask for an answer
    )


def _takes(san: str) -> bool:
    return "x" in san


def _checks(san: str) -> bool:
    return san.endswith(("+", "#"))


def _habit(key: str, games: list[GameFacts], counts: list[tuple[Counts, Counts]]) -> Habit | None:
    compared = _compare(key, games, counts)
    if compared is None:
        return None
    mine, theirs, error = compared
    low, high = sorted((mine, theirs))
    if not (high >= MIN_RATIO * low and high - low >= MIN_ERRORS * error and high > low):
        return Habit(key, mine, theirs, 0)
    sign = 1 if mine > theirs else -1
    white, black = (_compare(key, games, counts, MIN_CASES, (colour,)) for colour in (True, False))
    if (white[0] - white[1]) * (black[0] - black[1]) < 0:
        return Habit(key, mine, theirs, 0, colours=(white[:2], black[:2]))
    half = len(games) // 2
    halves = [_compare(key, games[part], counts[part], MIN_CASES // 2) for part in (slice(half), slice(half, None))]
    if not all(_leans(part, sign, MIN_PART_ERRORS) for part in (white, black, *halves)):
        return Habit(key, mine, theirs, 0)
    only_early = key in LATE and not _leans(_compare(LATE[key], games, counts), sign, LATE_ERRORS)
    return Habit(key, mine, theirs, sign, only_early)


def _leans(compared: tuple[float, float, float] | None, sign: int, errors: float) -> bool:
    """Whether there is a difference in this direction, of at least so many standard errors."""
    if compared is None:
        return False
    mine, theirs, error = compared
    return sign * (mine - theirs) > 0 and sign * (mine - theirs) >= errors * error


def _compare(
    key: str,
    games: list[GameFacts],
    counts: list[tuple[Counts, Counts]],
    min_cases: int | None = None,
    colours: tuple[bool, ...] = (True, False),
) -> tuple[float, float, float] | None:
    """Return the player's average, the opponents', and the standard error of the difference.

    White is compared with White and Black with Black, and both count the same. The moves of one game are alike, so
    the error comes from the differences between games.
    """
    min_cases = MIN_CASES if min_cases is None else min_cases
    averages, variance = {True: 0.0, False: 0.0}, 0.0
    for is_mine in (True, False):
        for white in colours:
            cells = [
                (mine if is_mine else theirs).get(key, (0, 0))
                for facts, (mine, theirs) in zip(games, counts, strict=True)
                if (facts.game.player_is_white == white) == is_mine
            ]
            cases = sum(count for _, count in cells)
            if cases < max(min_cases, 1):
                return None
            average = sum(total for total, _ in cells) / cases
            averages[is_mine] += average / len(colours)
            variance += sum((total - average * count) ** 2 for total, count in cells) / cases**2 / len(colours) ** 2
    return averages[True], averages[False], math.sqrt(variance)


def _example(games: list[GameFacts], key: str, lean: int) -> Example | None:
    """Return the player's newest clear case of the lean, from a middlegame if there is one."""
    find: Callable[[MoveFact], str | None] = {
        (TAKING, -1): _trade_left, (CHECKS, -1): _check_left, (TAKING, 1): _took, (CHECKS, 1): _checked
    }[key, lean]
    spare = None
    for facts in reversed(games):
        before = {m.ply + 1: m for m in facts.opponent_moves}
        for move in facts.moves:
            if not _is_free(facts, move, before.get(move.ply)) or not (other := find(move)):
                continue
            if move.phase == "middlegame":
                return Example(key, move, other)
            spare = spare or Example(key, move, other)
    return spare


def _trade_left(move: MoveFact) -> str | None:
    """Return an even trade of pieces, the computer's choice, that the player left out for a quiet move."""
    if not _takes(move.best) or not _is_quiet(move.played):
        return None
    board = chess.Board(move.fen)
    trade = board.parse_san(move.best)
    value = _value(board, trade.from_square)
    is_even = value == _value(board, trade.to_square) and _net(board, trade) == 0
    return move.best if is_even and value > PIECE_VALUES[chess.PAWN] else None


def _check_left(move: MoveFact) -> str | None:
    """Return a check without a capture, the computer's choice, that the player left out for a quiet move."""
    return move.best if _checks(move.best) and not _takes(move.best) and _is_quiet(move.played) else None


def _took(move: MoveFact) -> str | None:
    return move.best if _takes(move.played) and _is_quiet(move.best) else None


def _checked(move: MoveFact) -> str | None:
    return move.best if _checks(move.played) and _is_quiet(move.best) else None


def _is_quiet(san: str) -> bool:
    return not _takes(san) and not _checks(san)
