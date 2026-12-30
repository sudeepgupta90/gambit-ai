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


def plan(*order, last=9, number=1):
    """A game with these moves by the player, the last of them on move `last`."""
    order = order or ("Bf5", "e6", "c5")
    return played(
        *[fact(played=san, move_number=last - len(order) + 1 + n) for n, san in enumerate(order)], number=number
    )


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


def test_the_plan_counts_only_in_its_order_and_in_time():
    follows = [plan(), plan("Bf5", "Nd7", "e6+", "c5+"), plan(last=12), plan("Bf5", "e6", "c5", "c5")]
    others = [plan("c5", "Bf5", "e6"), plan("Bf5", "c5", "e6"), plan(last=13), plan("Bf5", "e6")]
    assert find_lesson("Black", CARO, ADVANCE, follows + others).plan_games == 4


def slips(count, *before, san="Bg6", loss=10.0, better="Bxd3", ply=7):
    slip = fact(played=san, best=better, loss=loss, move_number=(ply + 1) // 2, ply=ply, fen=f"8/8/8/8/8/8/{ply}p/7K b - - 0 4")
    first = [fact(played=move, move_number=3, ply=5, fen="8/8/8/8/8/8/8/7K b - - 0 3") for move in before]
    return [played(*first, slip, number=n) for n in range(count)]


def fix(games):
    return find_lesson("Black", CARO, ADVANCE, games).fix


def test_the_move_to_change_is_the_costliest_repeated_one():
    assert fix(slips(3, "Bf5")).better == "Bxd3"
    assert fix(slips(2, "Bf5")) is None
    two = [
        played(fact(played="Bf5", move_number=3, ply=5), *cheap.moves[1:], *dear.moves[1:], number=n)
        for n, (cheap, dear) in enumerate(zip(slips(3, "Bf5", loss=6.0), slips(3, "Bf5", san="a6", loss=20.0, ply=6)))
    ]
    assert fix(two).played == "a6"


def test_the_move_to_change_fits_the_plan():
    assert fix(slips(3, "c5", san="Bf5", better="Nc6")) is None  # another third move, so another line
    assert fix(slips(3, "c5", san="Qb6", better="Nc6")) is None
    assert fix(slips(3, "Bf5", san="c5", better="Nd7")) is None  # the plan itself


def test_other_openings_have_no_lesson():
    assert find_lesson("White", CARO, ADVANCE, []) is None
    assert find_lesson("Black", "Slav Defense", ADVANCE, []) is None


def test_the_report_teaches_a_variation_played_ten_times():
    text = report(*[plan(number=n) for n in range(9)], plan("c5"), *[facts()] * 3)
    lesson = text.split("#### Learn the Advance Variation")[1].split("\n#")[0]
    assert "You played these three moves in this order by move 12 in 9 of your 10 games." in lesson
    assert "**Move to change:**" not in lesson
    for part in ("**The idea:**", "**Line to know:**", "**Watch out:**", "**Practise:**", "**Model game:**"):
        assert part in lesson
    assert "#### Learn" not in report(*[plan(number=n) for n in range(9)], played(variation=None))


def test_the_report_names_the_move_to_change_after_the_line():
    text = report(*slips(10, "Bf5"))
    assert "- **Move to change:** you have gone wrong with Bg6 in [this position](" in text
    assert "7p/7K_b_-_-_0_4?color=black), which comes after " in text
    assert "Play Bxd3 there." in text
    assert "in 0 of your 10 games" in text
    assert text.index("**Line to know:**") < text.index("**Move to change:**") < text.index("**Watch out:**")


def test_a_path_without_a_model_game_leaves_it_out():
    text = report(*[played(fact(), variation="Exchange Variation")] * 10)
    assert "#### Learn the Exchange Variation" in text and "Model game" not in text
