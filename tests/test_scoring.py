import chess
import pytest

from gambit_ai.scoring import is_pawn_break, material_gain, phase, win_chance


@pytest.mark.parametrize("cp, expected", [(0, 50.0), (100, 59.10), (-100, 40.90), (5000, 97.54)])
def test_win_chance(cp, expected):
    assert win_chance(cp) == pytest.approx(expected, abs=0.01)


@pytest.mark.parametrize("fen, uci, gain", [
    ("4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1", "d1d5", 3),      # undefended knight
    ("4k3/8/4p3/3n4/8/8/8/3RK3 w - - 0 1", "d1d5", -2),   # defended knight
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6", 1),     # en passant
    ("4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1", "d1d2", 0)])     # not a capture
def test_material_gain(fen, uci, gain):
    assert material_gain(chess.Board(fen), chess.Move.from_uci(uci)) == gain


def board_after(*sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board


def test_pawn_break():
    board = board_after("e4", "c6", "d4")
    assert is_pawn_break(board, chess.Move.from_uci("d7d5"))
    assert not is_pawn_break(board, chess.Move.from_uci("e7e6"))

    board.push_san("d5")
    assert not is_pawn_break(board, chess.Move.from_uci("e4d5"))  # a capture


def test_phase():
    board = chess.Board()
    assert phase(board) == "opening"
    board.fullmove_number = 11
    assert phase(board) == "middlegame"
    assert phase(chess.Board("4k2r/8/8/8/8/8/8/R3K3 w - - 0 5")) == "endgame"
