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
        cause=None, chance=None, mate_kept=False, fen=f"8/8/8/8/8/8/8/8 {'w' if white else 'b'} - - 0 {number}",
    )
    return MoveFact(**fields | overrides)


def text(*mine, theirs=(), all_moves=False, white=True, result="resigned", final=5.0):
    game = Game(
        id=LINK, end_time=1798600000, time_class="rapid", time_control="900+10", player_is_white=white,
        player_rating=919, opponent_rating=930, player_result=result, opening="x", pgn="",
    )
    facts = GameFacts(game, list(mine), list(theirs), final, True, Opening("Caro-Kann Defense", "Advance Variation", 5))
    return render_game(facts, all_moves)


@pytest.mark.parametrize("loss, played, expected", [
    (0.0, "d5", "best"), (0.0, "Qd2", "good"), (4.9, "Qd2", "good"), (5.0, "Qd2", "inaccuracy"),
    (9.9, "Qd2", "inaccuracy"), (10.0, "Qd2", "mistake"), (14.9, "Qd2", "mistake"), (15.0, "Qd2", "blunder"),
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


def what_decided(*mine, **options):
    return text(*mine, **options).split("## What decided it\n\n")[1].split("\n\n## ")[0].rstrip()


def test_what_decided_it_names_the_three_costliest_mistakes():
    decided = what_decided(
        move(11, loss=12.0), move(12, loss=40.0, cause=Cause("allowed_tactic", "fork")), move(13, loss=9.0),
        move(14, loss=30.0, cause=Cause("no_material")), move(15, loss=20.0, cause=Cause("hanging")),
    )
    assert [line[:11] for line in decided.splitlines() if line.startswith("- ")] == ["- **12. Qd2", "- **14. Qd2", "- **15. Qd2"]
    assert "- **12. Qd2**: win chance 60% to 20%. Better was d5. Allowed a tactic (fork)." in decided
    assert "- **14. Qd2**: win chance 60% to 30%. Better was d5.\n" in decided


SLIP = "- **10. Qd2**: win chance 60% to 45%. Better was d5."
THEIR_SLIP = "- **10... Qd2**: their win chance 60% to 45%. Better was d5."


def test_a_win_is_decided_by_the_opponents_mistakes():
    theirs = [
        move(11, False, loss=12.0), move(12, False, loss=40.0, cause=Cause("hanging")), move(13, False, loss=9.0),
        move(14, False, loss=30.0), move(15, False, loss=20.0),
    ]
    decided = what_decided(move(loss=15.0), theirs=theirs, result="win", final=95.0)
    first, own = decided.split("\n\nYou also slipped here:\n\n")
    assert first == (
        "Your opponent's costliest mistakes:\n\n"
        "- **12... Qd2**: their win chance 60% to 20%. Better was d5. Left material hanging.\n"
        "- **14... Qd2**: their win chance 60% to 30%. Better was d5.\n"
        "- **15... Qd2**: their win chance 60% to 40%. Better was d5."
    )
    assert own == SLIP


def test_a_win_without_own_mistakes():
    decided = what_decided(move(loss=9.9), theirs=[move(white=False, loss=15.0)], result="win", final=95.0)
    assert decided == (
        f"Your opponent's costliest mistake:\n\n{THEIR_SLIP}\n\n"
        "You made no mistakes that cost 10 points of win chance or more."
    )


def test_a_win_without_mistakes_by_the_opponent():
    decided = what_decided(move(loss=15.0), theirs=[move(white=False)], result="win", final=95.0)
    assert decided == (
        "Your opponent made no mistakes that cost 10 points of win chance or more.\n\n"
        f"You slipped here:\n\n{SLIP}"
    )


def test_a_win_while_the_opponent_could_still_play_on():
    note = "Your opponent's position was not lost yet: the game ended with their win chance at 35%."
    slip = [move(white=False, loss=15.0)]
    assert what_decided(theirs=slip, result="win", final=65.0).startswith(note + "\n\n")
    assert "not lost yet" not in what_decided(theirs=slip, result="win", final=65.1)


@pytest.mark.parametrize("result, ending", [
    ("resigned", "you resigned"), ("timeout", "you lost on time"), ("abandoned", "you left the game"),
    ("lose", "the game ended"),
])
def test_a_loss_from_a_playable_position_says_how_it_ended(result, ending):
    decided = what_decided(move(loss=15.0), result=result, final=35.0)
    assert decided == (
        f"Your position was not lost yet: {ending} with your win chance at 35%.\n\n"
        f"Your costliest mistake:\n\n{SLIP}"
    )


def test_a_loss_from_a_lost_position_and_a_draw_do_not_mention_the_ending():
    for decided in (what_decided(move(loss=15.0), final=34.9), what_decided(move(loss=15.0), result="agreed", final=50.0)):
        assert decided == f"Your costliest mistake:\n\n{SLIP}"


def test_a_loss_or_draw_where_only_the_opponent_made_mistakes():
    for result in ("resigned", "agreed"):
        decided = what_decided(move(loss=9.9), theirs=[move(white=False, loss=15.0)], result=result)
        assert decided == "You made no mistakes that cost 10 points of win chance or more."


@pytest.mark.parametrize("result, final", [("win", 95.0), ("agreed", 50.0), ("checkmated", 5.0)])
def test_no_mistakes_on_either_side(result, final):
    decided = what_decided(move(loss=9.9), theirs=[move(white=False, loss=9.9)], result=result, final=final)
    assert decided == "Neither of you made a mistake that cost 10 points of win chance or more."


def test_numbering_when_black_moves_first():
    report = text(move(2, ply=1, loss=15.0), theirs=[move(1, white=False, ply=0)], all_moves=True)
    assert "| 1... Qd2 |" in report and "| 2. Qd2 |" in report


def test_moves_worth_a_look():
    report = text(move(11, loss=4.9), move(12, loss=6.0, cp_loss=85), move(13, loss=5.0), theirs=[move(12, white=False, loss=50.0)])
    assert "| 12. Qd2 | inaccuracy | 60% to 54% | 85 | d5 | |" in report
    assert "| 13. Qd2 | inaccuracy |" in report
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


def test_phases_leave_out_the_moves_of_the_named_opening():
    book = [move(1, phase="opening", loss=20.0), move(2, phase="opening"), move(3, phase="opening")]  # plies 0, 2, 4
    replies = [move(2, white=False, phase="opening", loss=20.0), move(3, white=False, phase="opening")]  # plies 3, 5
    report = text(*book, move(4, phase="opening"), theirs=replies)
    assert "| Opening | 100 | 100 | 0 of 1 | 0 of 1 |" in report


def test_a_pawn_is_named_as_the_reason():
    assert "Better was d5. Lost a pawn." in text(move(14, loss=30.0, cause=Cause("lost_pawn")))
