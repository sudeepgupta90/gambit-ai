import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.game import label, render_game
from gambit_ai.openings import Opening
from gambit_ai.tactics import Cause

LINK = "https://www.chess.com/game/live/7"


def move(number=10, white=True, **overrides):
    fields = dict(
        game=None, ply=2 * number - (2 if white else 1), move_number=number, played="Qd2", best="d5",
        best_uci="d4d5", win_before=60.0, loss=0.0, cp_loss=0, phase="middlegame", seconds_spent=None,
        cause=None, chance=None, mate_kept=False, fen="",
    )
    return MoveFact(**fields | overrides)


def text(*mine, theirs=(), all_moves=False, white=True, result="resigned"):
    game = Game(
        id=LINK, end_time=1798600000, time_class="rapid", time_control="900+10", player_is_white=white,
        player_rating=919, opponent_rating=930, player_result=result, opening="x", pgn="",
    )
    facts = GameFacts(game, list(mine), list(theirs), 5.0, True, Opening("Caro-Kann Defense", "Advance Variation", 5))
    return render_game(facts, all_moves)


@pytest.mark.parametrize("loss, played, expected", [
    (0.0, "d5", "best"), (0.0, "Qd2", "good"), (4.9, "Qd2", "good"), (5.0, "Qd2", "inaccuracy"),
    (9.9, "Qd2", "inaccuracy"), (10.0, "Qd2", "mistake"), (19.9, "Qd2", "mistake"), (20.0, "Qd2", "blunder"),
])
def test_labels(loss, played, expected):
    assert label(move(loss=loss, played=played)) == expected


def test_header():
    report = text(move())
    assert report.startswith("# You (919) against an opponent rated 930")
    assert "You had White and lost." in report
    assert "Caro-Kann Defense, Advance Variation" in report and LINK in report
    assert "You had Black and won." in text(move(white=False), white=False, result="win")
    assert "You had White and drew." in text(move(), result="agreed")


def test_what_decided_it_names_the_three_costliest_mistakes():
    report = text(
        move(11, loss=12.0), move(12, loss=40.0, cause=Cause("allowed_tactic", "fork")), move(13, loss=9.0),
        move(14, loss=30.0, cause=Cause("no_material")), move(15, loss=20.0, cause=Cause("hanging")),
    )
    decided = report.split("## What decided it")[1].split("\n## ")[0]
    assert [line[:11] for line in decided.splitlines() if line.startswith("- ")] == ["- **12. Qd2", "- **14. Qd2", "- **15. Qd2"]
    assert "- **12. Qd2**: win chance 60% to 20%. Better was d5. Allowed a tactic (fork)." in decided
    assert "- **14. Qd2**: win chance 60% to 30%. Better was d5.\n" in decided


def test_a_game_without_mistakes():
    assert "You made no mistakes that cost 10 points of win chance or more." in text(move(loss=9.9))


def test_moves_worth_a_look():
    report = text(move(11, loss=4.9), move(12, loss=6.0, cp_loss=85), theirs=[move(12, white=False, loss=50.0)])
    assert "| 12. Qd2 | inaccuracy | 60% to 54% | 85 | d5 | |" in report
    assert "11. Qd2" not in report and "12... Qd2" not in report


def test_all_moves_are_in_playing_order():
    report = text(
        move(11), move(12, played="d5"), theirs=[move(11, white=False, loss=25.0)], all_moves=True
    )
    rows = [line.split(" | ")[0] for line in report.splitlines() if line.startswith("| 1")]
    assert rows == ["| 11. Qd2", "| 11... Qd2", "| 12. d5"]
    assert "| 12. d5 | best | 60% to 60% | 0 | | |" in report


def test_phases_compare_both_players():
    report = text(move(loss=20.0), move(), theirs=[move(white=False)])
    assert "| Middlegame | 71 | 100 | 1 of 2 | 0 of 1 |" in report
    assert "Endgame" not in report
