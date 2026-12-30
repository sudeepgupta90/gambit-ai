import chess
import pytest
from test_report import fact, facts, report

from gambit_ai.facts import GameFacts
from gambit_ai.openings import Opening, find_opening
from gambit_ai.paths import PATHS, find_lesson

CARO = "Caro-Kann Defense"
ADVANCE = "Advance Variation"


def boards(line):
    """Return the positions of a numbered line, or fail on an illegal move."""
    positions = [chess.Board()]
    for word in line.split():
        if not word[0].isdigit():
            board = positions[-1].copy()
            board.push_san(word)
            positions.append(board)
    return positions


def played(*moves, variation=ADVANCE, white=False, number=1):
    game = facts(*moves, number=number, player_is_white=white)
    return GameFacts(game.game, game.moves, game.opponent_moves, 50.0, False, Opening(CARO, variation, 5))


def plan(move_number=5, number=1):
    return played(fact(played="c5", move_number=move_number), number=number)


@pytest.mark.parametrize("path", PATHS, ids=lambda path: path.variation)
def test_every_line_is_legal_and_reaches_its_opening(path):
    positions = boards(path.line)
    reached = [find_opening(positions[: count + 1]) for count in range(len(positions))]
    assert (path.family, path.variation) in {(o.family, o.variation) for o in reached if o}
    assert path.puzzles.startswith("https://lichess.org/training/")


def test_the_bishop_is_trapped_in_the_advance():
    board = boards("1. e4 c6 2. d4 d5 3. e5 Bf5 4. h4 e6 5. g4 Be4 6. f3 Bg6 7. h5")[-1]
    [bishop] = [square for square in board.pieces(chess.BISHOP, chess.BLACK) if chess.square_name(square) == "g6"]
    escapes = [move for move in board.legal_moves if move.from_square == bishop]
    assert all(board.is_attacked_by(chess.WHITE, move.to_square) for move in escapes)


def test_the_plan_counts_games_not_moves():
    twice = played(fact(played="c5", move_number=5), fact(played="c5", move_number=9))
    lesson = find_lesson("Black", CARO, ADVANCE, [twice, plan(12), plan(13), played(fact(played="cxd4"))])
    assert lesson.plan_games == 2


def test_the_first_fix_is_a_repeated_costly_move():
    slip = fact(played="Bg6", best="Bxd3", loss=10.0, move_number=4, ply=7)
    games = [played(slip, number=n) for n in range(3)]
    assert find_lesson("Black", CARO, ADVANCE, games).fix.better == "Bxd3"
    assert find_lesson("Black", CARO, ADVANCE, games[:2]).fix is None


def test_other_openings_have_no_lesson():
    assert find_lesson("White", CARO, ADVANCE, []) is None
    assert find_lesson("Black", "Slav Defense", ADVANCE, []) is None


def test_the_report_teaches_a_variation_played_ten_times():
    text = report(*[plan(number=n) for n in range(10)])
    lesson = text.split("#### Learn the Advance Variation")[1].split("\n#")[0]
    assert "You played ...c5 by move 12 in 10 of your 10 games." in lesson
    assert "**Move to change:**" not in lesson
    for part in ("**The idea:**", "**Line to know:**", "**Watch out:**", "**Practise:**", "**Model game:**"):
        assert part in lesson
    assert "#### Learn" not in report(*[plan(number=n) for n in range(9)], played(variation=None))


def test_the_report_names_the_move_to_change_after_the_line():
    slip = fact(played="Bg6", best="Bxd3", loss=10.0, move_number=4, ply=7)
    text = report(*[played(slip, number=n) for n in range(10)])
    assert "- **Move to change:** you have gone wrong with Bg6 in [this position](" in text
    assert "Play Bxd3 there." in text
    assert text.index("**Line to know:**") < text.index("**Move to change:**") < text.index("**Watch out:**")
