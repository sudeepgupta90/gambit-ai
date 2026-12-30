"""Work out why a mistake was one, by following the engine's lines and counting material."""

import math
from dataclasses import dataclass

import chess

from gambit_ai.scoring import PIECE_VALUES, is_pawn_break, win_chance
from gambit_ai.store import PositionEval

MATERIAL = 2  # pawns' worth: ignores single pawns, but counts losing a rook for a minor piece
ONLY_MOVE_MARGIN = 10  # points of win chance by which the best move must beat the next one
PLAYABLE = 35  # win chance below which a chance no longer matters
PIECE = 3  # a knight or bishop, the least that is more than a pawn
LONG_MATE = "mate in 4 or more"

# The square and value of what the opponent has just captured, or None.
Taken = tuple[str, int] | None


@dataclass(frozen=True)
class Cause:
    key: str
    tactic: str | None = None


def diagnose(board: chess.Board, move: chess.Move, before: PositionEval, after: PositionEval, taken: Taken) -> Cause:
    """Return the main cause of a mistake made on `board`."""
    if after.mate is not None and after.mate > 0:
        return Cause("allowed_mate")
    # `after` is scored for the opponent, so a negative mate there means the player still mates.
    if before.mate is not None and before.mate > 0 and not (after.mate is not None and after.mate < 0):
        return Cause("missed_mate")

    replied = board.copy(stack=False)
    replied.push(move)
    start = _balance(board, board.turn)
    best = [(ply, balance - start) for ply, balance in _quiet_points(board, before.line, board.turn)]
    actual = [(ply, balance - start) for ply, balance in _quiet_points(replied, after.line, board.turn)]
    kept, got = best[-1][1], actual[-1][1]

    if kept - got >= MATERIAL:
        if got <= -MATERIAL and -got >= kept:
            ply = next(ply for ply, balance in actual if balance <= -MATERIAL)
            if ply == 1 or _takes_freely(replied, after.line):
                return Cause("hanging")
            return Cause("allowed_tactic", _tactic(replied, after.line, ply))
        if kept >= MATERIAL:
            if kept - _taken_back(before, taken) < MATERIAL:
                return Cause("missed_recapture")
            ply = next(ply for ply, balance in best if balance >= MATERIAL)
            if ply == 1 or _takes_freely(board, before.line):
                return Cause("missed_material")
            return Cause("missed_tactic", _tactic(board, before.line, ply))
    if before.best is not None and is_pawn_break(board, chess.Move.from_uci(before.best)):
        return Cause("missed_break")
    return Cause("pawn" if kept - got >= 1 else "no_material")


def chance(board: chess.Board, evaluation: PositionEval, taken: Taken) -> str | None:
    """Name the chance to win material or mate that one move offers, or return None."""
    if evaluation.mate is not None and evaluation.mate > 0:
        return f"mate in {evaluation.mate}" if evaluation.mate <= 3 else LONG_MATE
    win = win_chance(evaluation.cp)
    if win < PLAYABLE:
        return None
    # Finding the only legal move takes no skill.
    if evaluation.second is None or win - win_chance(evaluation.second) < ONLY_MOVE_MARGIN:
        return None
    start = _balance(board, board.turn)
    points = [(ply, balance - start) for ply, balance in _quiet_points(board, evaluation.line, board.turn)]
    if points[-1][1] - _taken_back(evaluation, taken) < MATERIAL:
        return None
    ply = next(ply for ply, balance in points if balance >= MATERIAL)
    tactic = _tactic(board, evaluation.line, ply)
    if tactic is None and (ply == 1 or _takes_freely(board, evaluation.line)):
        return "hanging piece"
    return tactic or "other tactic"


def _balance(board: chess.Board, colour: chess.Color) -> int:
    """Material of `colour` minus that of the other side."""
    return sum(
        value * (len(board.pieces(piece, colour)) - len(board.pieces(piece, not colour)))
        for piece, value in PIECE_VALUES.items()
    )


def _quiet_points(board: chess.Board, line: tuple[str, ...], colour: chess.Color) -> list[tuple[int, int]]:
    """Half-moves played and balance, wherever the line is not in the middle of captures."""
    board = board.copy(stack=False)
    moves = [chess.Move.from_uci(uci) for uci in line]
    points = [(0, _balance(board, colour))]
    for ply, move in enumerate(moves, start=1):
        captured = board.is_capture(move)
        board.push(move)
        # After the last move, nobody knows whether a capture would be answered.
        busy = board.is_capture(moves[ply]) if ply < len(moves) else captured
        if not busy:
            points.append((ply, _balance(board, colour)))
    return points


def _taken_back(evaluation: PositionEval, taken: Taken) -> int:
    """Value the opponent has just taken, if the best move recaptures there."""
    if taken is None or evaluation.best is None:
        return 0
    square, value = taken
    return value if evaluation.best[2:4] == square else 0


def _takes_freely(board: chess.Board, line: tuple[str, ...]) -> bool:
    """Whether the line starts by taking something that is not taken back, whatever else gets captured."""
    first = chess.Move.from_uci(line[0])
    taken = board.piece_type_at(first.to_square)
    if taken is None or PIECE_VALUES[taken] < MATERIAL:
        return False
    return len(line) == 1 or line[1][2:4] != line[0][2:4]


def _tactic(board: chess.Board, line: tuple[str, ...], plies: int) -> str | None:
    """Name the tactic that the side to move starts at once and that has paid off after `plies`."""
    moves = [chess.Move.from_uci(uci) for uci in line[:plies]]
    if any(move.promotion for move in moves[:3:2]):
        return "promotion"
    if len(moves) < 3:
        return None
    first, reply, second = moves[:3]
    enemy = not board.turn
    threat = board.copy(stack=False)
    threat.push(first)
    answered = threat.copy(stack=False)
    answered.push(reply)
    won = answered.piece_type_at(second.to_square)
    if won is None or PIECE_VALUES[won] < PIECE or reply.to_square == second.to_square:
        return None  # nothing much was won, or it only stepped onto that square with the reply

    line_between = chess.SquareSet.between(second.from_square, second.to_square)
    if second.from_square == first.to_square:
        piece = threat.piece_type_at(first.to_square)
        # A king can only take what is undefended, so nothing is worth more than it.
        attacker = math.inf if piece == chess.KING else PIECE_VALUES[piece]
        targets = [
            square for square in threat.attacks(first.to_square) if _is_target(threat, square, enemy, attacker)
        ]
        if len(targets) >= 2 and second.to_square in targets:
            return "fork"
        front = threat.piece_type_at(reply.from_square)
        if reply.from_square in line_between and (
            front == chess.KING or PIECE_VALUES[front] >= PIECE_VALUES[won]
        ):
            return "skewer"
    elif first.from_square in line_between:
        return "discovered attack"
    if answered.is_pinned(enemy, second.to_square):
        return "pin"
    return None


def _is_target(board: chess.Board, square: chess.Square, enemy: chess.Color, attacker: float) -> bool:
    """Whether attacking this square with a piece worth `attacker` is a real threat."""
    piece = board.piece_at(square)
    if piece is None or piece.color != enemy:
        return False
    value = PIECE_VALUES[piece.piece_type]
    undefended = value >= PIECE and not board.is_attacked_by(enemy, square)
    return piece.piece_type == chess.KING or value > attacker or undefended
