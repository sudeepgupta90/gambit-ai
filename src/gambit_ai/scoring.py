"""Score positions and moves."""

import math

import chess

MAX_CP = 1000
MISTAKE = 10  # points of win chance lost
ENDGAME_PIECES = 6
LAST_OPENING_MOVE = 10
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def win_chance(cp: int) -> float:
    """Percentage for the side that the centipawn score favours when positive."""
    cp = max(-MAX_CP, min(MAX_CP, cp))
    return 100 / (1 + math.exp(-0.00368208 * cp))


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
