import chess
import pytest

from gambit_ai.openings import Opening, find_opening


def opening(moves):
    board = chess.Board()
    positions = [board.copy()]
    for san in moves.split():
        board.push_san(san)
        positions.append(board.copy())
    return find_opening(positions)


@pytest.mark.parametrize("moves, expected", [
    ("e4 c6 d4 d5 e5", Opening("Caro-Kann Defense", "Advance Variation", 5)),
    ("e4 c6 d4 d5 exd5 cxd5", Opening("Caro-Kann Defense", "Exchange Variation", 6)),
    ("e4 c6", Opening("Caro-Kann Defense", None, 2)),
])
def test_family_and_variation(moves, expected):
    assert opening(moves) == expected


def test_the_last_named_position_counts():
    assert opening("e4 c6 d4 d5 e5 h6 a3 a6 h3") == Opening("Caro-Kann Defense", "Advance Variation", 5)


def test_move_order_does_not_matter():
    assert opening("d4 c6 e4 d5 e5") == opening("e4 c6 d4 d5 e5")


def test_deeper_names_keep_only_the_variation():
    found = opening("e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2")
    assert (found.family, found.variation) == ("Caro-Kann Defense", "Advance Variation")


def test_unknown_openings():
    board = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
    assert find_opening([board]) is None
