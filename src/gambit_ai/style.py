"""Measure how a player likes to play, compared with their opponents.

Style is what a player does when several moves are about equally good, so mistakes are left out. Many measures were
tried on real games. The four here were stable, and did not depend on the rating or on how well the player played.
"""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

import chess

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.scoring import PIECE_VALUES

MIN_GAMES = 100
MIN_CASES = 20  # for each side with each colour, before comparing
LEVEL = 25, 75  # win chance; in won and lost positions other things decide
SAME_WORTH = 5  # points of win chance between two moves that are about equally good
# In standard errors. With 2, more than 10 in 100 players without a style would seem to have one; with 3, one or two.
MIN_ERRORS = 3
MIN_RATIO = 1.2  # with many games even a tiny difference is certain, but not worth telling
LONGEST_THINK = 120  # seconds; one long pause should not decide the average

TAKING, CHECKS, CASTLING, PACE = "taking", "checks", "castling", "pace"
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


@dataclass(frozen=True)
class Example:
    key: str
    move: MoveFact
    other: str  # SAN: the capture or check left out, or the quiet move that the computer preferred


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
    return {key: (sum(values), len(values)) for key, values in cases.items()}


def _chances(fen: str) -> tuple[bool, bool]:
    """Whether the side to move can take something, and whether it can give check."""
    board = chess.Board(fen)
    return any(board.generate_legal_captures()), any(board.gives_check(move) for move in board.legal_moves)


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
    lean = 0
    if high >= MIN_RATIO * low and high - low >= MIN_ERRORS * error and high > low:
        half = len(games) // 2
        halves = [_compare(key, games[part], counts[part], 1) for part in (slice(half), slice(half, None))]
        if all(h and (h[0] - h[1]) * (mine - theirs) > 0 for h in halves):
            lean = 1 if mine > theirs else -1
    return Habit(key, mine, theirs, lean)


def _compare(
    key: str, games: list[GameFacts], counts: list[tuple[Counts, Counts]], min_cases: int = MIN_CASES
) -> tuple[float, float, float] | None:
    """Return the player's average, the opponents', and the standard error of the difference.

    White is compared with White and Black with Black, and both count the same. The moves of one game are alike, so
    the error comes from the differences between games.
    """
    averages, variance = {True: 0.0, False: 0.0}, 0.0
    for is_mine in (True, False):
        for white in (True, False):
            cells = [
                (mine if is_mine else theirs).get(key, (0, 0))
                for facts, (mine, theirs) in zip(games, counts, strict=True)
                if (facts.game.player_is_white == white) == is_mine
            ]
            cases = sum(count for _, count in cells)
            if cases < max(min_cases, 1):
                return None
            average = sum(total for total, _ in cells) / cases
            averages[is_mine] += average / 2
            variance += sum((total - average * count) ** 2 for total, count in cells) / cases**2 / 4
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
    """Return an even trade of pieces that the player left out for a quiet move, the computer's first choice."""
    if move.played != move.best or not _is_quiet(move.played):
        return None
    board = chess.Board(move.fen)
    for capture in board.generate_legal_captures():
        if board.is_en_passant(capture):
            continue
        piece, taken = board.piece_type_at(capture.from_square), board.piece_type_at(capture.to_square)
        if piece != chess.PAWN and PIECE_VALUES[piece] == PIECE_VALUES[taken] and _is_guarded(board, capture):
            return board.san(capture)
    return None


def _check_left(move: MoveFact) -> str | None:
    """Return a check on a safe square that the player left out for a quiet move, the computer's first choice."""
    if move.played != move.best or not _is_quiet(move.played):
        return None
    board = chess.Board(move.fen)
    for check in board.legal_moves:
        if board.gives_check(check) and not board.is_capture(check) and not _is_guarded(board, check):
            return board.san(check)
    return None


def _is_guarded(board: chess.Board, move: chess.Move) -> bool:
    """Whether the opponent could take the piece on its new square."""
    after = board.copy(stack=False)
    after.push(move)
    return any(reply.to_square == move.to_square for reply in after.generate_legal_captures())


def _took(move: MoveFact) -> str | None:
    return move.best if _takes(move.played) and _is_quiet(move.best) else None


def _checked(move: MoveFact) -> str | None:
    return move.best if _checks(move.played) and _is_quiet(move.best) else None


def _is_quiet(san: str) -> bool:
    return not _takes(san) and not _checks(san)
