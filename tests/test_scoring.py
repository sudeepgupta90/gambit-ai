import chess
import pytest

from gambit_ai.scoring import accuracy, is_pawn_break, phase, win_chance


@pytest.mark.parametrize("cp, expected", [(0, 50.0), (100, 59.10), (-100, 40.90), (5000, 97.54)])
def test_win_chance(cp, expected):
    assert win_chance(cp) == pytest.approx(expected, abs=0.01)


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


@pytest.mark.parametrize("loss, expected", [(0, 100), (10, 64.58), (50, 9.53), (100, 0)])
def test_accuracy(loss, expected):
    assert accuracy(loss) == pytest.approx(expected, abs=0.01)
