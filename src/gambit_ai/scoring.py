"""Score positions and moves."""

import math

import chess

MAX_CP = 1000  # beyond 10 pawns, more makes no difference
MISTAKE = 10  # points of win chance lost, about 1.1 pawns from an equal position
ENDGAME_PIECES = 6
LAST_OPENING_MOVE = 10
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def limit_cp(cp: int) -> int:
    """Beyond 10 pawns, and with a forced mate, more makes no difference."""
    return max(-MAX_CP, min(MAX_CP, cp))


def win_chance(cp: int) -> float:
    """Percentage for the side that the centipawn score favours when positive."""
    return 100 / (1 + math.exp(-0.00368208 * limit_cp(cp)))


def accuracy(loss: float) -> float:
    """Lichess's accuracy of a move, from 0 to 100, given the win chance it lost."""
    # The last 1 allows for engine uncertainty, as in Lichess's own code.
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669 + 1))


def is_pawn_break(board: chess.Board, move: chess.Move) -> bool:
    """Quiet pawn move that ends up attacking an enemy pawn."""
    if board.piece_type_at(move.from_square) != chess.PAWN or board.is_capture(move):
        return False
    enemy_pawns = board.pieces_mask(chess.PAWN, not board.turn)
    return bool(chess.BB_PAWN_ATTACKS[board.turn][move.to_square] & enemy_pawns)


def phase(board: chess.Board) -> str:
    """'opening', 'middlegame' or 'endgame'."""
    pieces = board.occupied & ~board.pawns & ~board.kings
    if chess.popcount(pieces) <= ENDGAME_PIECES:
        return "endgame"
    return "opening" if board.fullmove_number <= LAST_OPENING_MOVE else "middlegame"
