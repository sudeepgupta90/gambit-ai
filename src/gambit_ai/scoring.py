"""Score positions and moves."""

import math

import chess

MAX_CP = 1000
ENDGAME_PIECES = 6
LAST_OPENING_MOVE = 10
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def win_chance(cp: int) -> float:
    """Percentage for the side that the centipawn score favours when positive."""
    cp = max(-MAX_CP, min(MAX_CP, cp))
    return 100 / (1 + math.exp(-0.00368208 * cp))


def material_gain(board: chess.Board, move: chess.Move) -> int:
    """Value of the captured piece, minus the capturing piece if it can be recaptured."""
    if not board.is_capture(move):
        return 0
    captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    gain = PIECE_VALUES[captured]
    after = board.copy(stack=False)
    after.push(move)
    if any(reply.to_square == move.to_square for reply in after.generate_legal_captures()):
        gain -= PIECE_VALUES[board.piece_type_at(move.from_square)]
    return gain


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
