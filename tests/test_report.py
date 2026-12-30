from datetime import datetime

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.openings import Opening
from gambit_ai.patterns import TITLES
from gambit_ai.report import render
from gambit_ai.tactics import Cause


def timestamp(day):
    """Noon local time on a day in December 2026."""
    return int(datetime(2026, 12, day, 12).timestamp())


def game(number=1, **overrides):
    fields = dict(
        id=f"https://www.chess.com/game/live/{number}",
        end_time=timestamp(15),
        time_class="rapid",
        time_control="900+10",
        player_is_white=True,
        player_rating=1000,
        opponent_rating=1010,
        player_result="win",
        opening="Italian Game",
        pgn="",
    )
    return Game(**fields | overrides)


def fact(**overrides):
    fields = dict(
        game=game(),
        ply=27,
        move_number=14,
        played="Qd2",
        best="d5",
        best_uci="d4d5",
        win_before=50.0,
        loss=0.0,
        cp_loss=0,
        phase="middlegame",
        seconds_spent=20.0,
        cause=None,
        chance=None,
        mate_kept=False,
        fen="r3k3/8/8/1N6/8/8/8/6K1 w - - 0 14",
    )
    return MoveFact(**fields | overrides)


def facts(*moves, opponent=(), number=1, final_win_chance=50.0, **game_overrides):
    return GameFacts(
        game(number, **game_overrides), list(moves), list(opponent), final_win_chance, False,
        Opening("Italian Game", None, 5),
    )


def hanging(count, loss=12.4):
    return [fact(loss=loss, cause=Cause("hanging")) for _ in range(count)]


def causes(key, count, loss=12.0, tactic=None):
    return [fact(loss=loss, cause=Cause(key, tactic)) for _ in range(count)]


def report(*games, notices=()):
    return render(list(games), 30, list(notices), "Alice", "all")


def test_header_has_games_dates_and_score():
    text = report(
        facts(end_time=timestamp(20)),
        facts(end_time=timestamp(2), player_result="agreed"),
        facts(end_time=timestamp(9), player_result="resigned"),
    )
    assert "3 games, 2 Dec 2026 to 20 Dec 2026: 1 won, 1 drawn, 1 lost." in text


def test_one_game_has_one_date():
    assert "1 game, 15 Dec 2026: 1 won, 0 drawn, 0 lost." in report(facts())


def test_example_line():
    text = report(facts(*hanging(5)))
    assert "[Move 14](https://www.chess.com/game/live/1): played Qd2, better was d5 (-12)" in text


def test_win_chance_is_explained_before_it_is_used():
    text = report(facts(*hanging(5)))
    assert text.index("Win chance is") < text.index("win-chance points")


def test_pattern_compares_the_player_with_the_opponents():
    text = report(facts(*hanging(21), opponent=hanging(8)))
    assert "**You 21 times, your opponents 8 times.**" in text
    assert "your opponents once.**" in report(facts(*hanging(5), opponent=hanging(1)))


def test_named_tactics_need_five_cases():
    def missed(name, count):
        return [fact(loss=12.0, cause=Cause("missed_tactic", name)) for _ in range(count)]

    text = report(facts(*missed("fork", 6), *missed("pin", 4), *missed(None, 10)))
    assert "By kind: fork 6, other 14." in text
    assert "By kind" not in report(facts(*missed("pin", 4), *missed(None, 10)))


def test_chances_show_a_percentage_only_from_twenty():
    def forks(found, missed):
        return [fact(chance="fork", loss=loss, ply=n, best_uci=f"a1a{n % 7 + 2}")
                for n, loss in enumerate([0.0] * found + [20.0] * missed)]

    text = report(facts(*forks(12, 8), opponent=forks(5, 14)))
    assert "| Fork | 12 of 20 (60%) | 5 of 19 |" in text


def test_pattern_shows_average_loss_per_game():
    text = report(facts(*hanging(5, loss=12.0)), facts())
    assert "costs you 30 win-chance points per game" in text


def test_only_the_three_costliest_causes_get_a_section():
    text = report(facts(
        *causes("hanging", 5, 50.0), *causes("missed_tactic", 5, 40.0),
        *causes("allowed_tactic", 5, 30.0), *causes("missed_break", 7, 11.0),
    ))
    assert text.index("### 1. Left material") < text.index("### 2. Missed a tactic") < text.index("### 3. Allowed")
    assert "### 4" not in text
    assert "| Missed pawn break | 7 | 0 | 77 |" in text


def test_each_finding_says_what_to_do():
    text = report(facts(*causes("hanging", 5)))
    assert "**Do this:** Before each move, ask what your opponent can take." in text
    assert "https://lichess.org/training/hangingPiece" in text


def test_practice_follows_the_most_common_kind_of_tactic():
    assert "https://lichess.org/training/skewer" in report(facts(*causes("missed_tactic", 5, tactic="skewer")))
    text = report(facts(*causes("missed_tactic", 4, tactic="skewer"), *causes("missed_tactic", 9)))
    assert "training/skewer" not in text


def test_every_cause_has_a_meaning_and_an_action():
    for key in TITLES:
        assert "**Do this:**" in report(facts(*causes(key, 5)))


def test_try_these_shows_the_board_without_the_answer():
    text = report(facts(*causes("missed_tactic", 1, tactic="fork")))
    section = text[text.index("## Try these"):].split("\n## ")[0]
    assert (
        "| 14, White | [Board](https://lichess.org/editor/r3k3/8/8/1N6/8/8/8/6K1_w_-_-_0_14?color=white) "
        "| Two targets at once | [Game](https://www.chess.com/game/live/1) |"
    ) in section
    assert "d5" not in section.replace("game/live", "")


def test_black_gets_the_board_from_blacks_side():
    move = fact(loss=12.0, cause=Cause("missed_mate"), game=game(player_is_white=False), fen="8/8/8/8/8/8/8/8 b - - 0 9")
    text = report(facts(move, player_is_white=False))
    assert "| 14, Black |" in text and "_b_-_-_0_9?color=black" in text


def test_rare_patterns_are_named():
    text = report(facts(*hanging(4)))
    assert "Nothing repeated often enough to rank" in text
    assert "| Left material hanging | 4 | 0 |" in text


def test_notices_come_first():
    text = report(facts(*hanging(5)), notices=["Network down; using stored games."])
    assert text.index("Network down") < text.index("Left material hanging")


def test_no_games():
    text = render([], 30, [], "Alice", "all")
    assert "No games to report from the last 30 days." in text
    assert "##" not in text


def test_no_games_keeps_notices():
    assert "Network down" in render([], 30, ["Network down."], "Alice", "all")


def test_sections_with_nothing_to_say_are_left_out():
    text = report(facts(fact(), player_result="resigned", final_win_chance=10.0))
    for heading in ("winning position", "resigned early", "Try these", "## Openings", "## Tactics"):
        assert heading not in text


def test_phases_compare_with_the_opponents():
    text = report(facts(*[fact(ply=30)] * 299, fact(ply=31, loss=20.0), opponent=[fact(ply=32)] * 300))
    assert "| Middlegame | 100 | 100 | 0% | 0% |" in text  # 1 mistake in 300 moves
    assert "Endgame" not in text.split("*How to read")[0]


def test_phases_with_few_moves_are_not_judged():
    assert "| Middlegame | too few moves to judge | | | |" in report(facts(fact(ply=30)))


def test_colours():
    lost = dict(player_result="resigned")
    even = [facts(), facts(**lost), facts(player_is_white=False), facts(player_is_white=False, **lost)] * 5
    text = report(*even)
    assert "| White | 10 | 50%" in text and "| Black | 10 | 50%" in text
    assert "No clear difference between the colours." in text

    text = report(*[facts()] * 30, *[facts(player_is_white=False, **lost)] * 30)
    assert "You score clearly better as White." in text
    # A gap of 20 points in 40 games is within luck.
    close = [facts()] * 12 + [facts(**lost)] * 8 + [facts(player_is_white=False)] * 8 + [
        facts(player_is_white=False, **lost)
    ] * 12
    assert "No clear difference" in report(*close)
    few = report(*[facts()] * 9, *[facts(player_is_white=False, **lost)] * 9)
    assert "clearly" not in few and "No clear" not in few
    assert "Black" not in report(facts()).split("*How to read")[0].split("## Your games")[1]


def test_winning_positions():
    text = report(facts(fact(win_before=85.0), player_result="agreed"), facts(fact(win_before=90.0)))
    assert "You reached a winning position in 2 games and did not win 1 of them." in text


def test_early_resignations_show_three():
    games = [
        facts(number=n, player_result="resigned", final_win_chance=40.0 + n) for n in range(1, 8)
    ]
    text = report(*games)
    assert "You resigned early in 7 of the 7 games you resigned" in text
    assert "[15 Dec 2026](https://www.chess.com/game/live/7) (47%)" in text
    assert text.count("](https://www.chess.com/game/live/") == 3


def test_openings():
    games = [facts() for _ in range(10)]
    assert "| Italian Game (White) | 10 | 100% ±18 | - | - |" in report(*games)

    games[0] = facts(fact(move_number=11, loss=10.0), fact(move_number=13, win_before=54.4))
    assert "| Italian Game (White) | 10 | 100% ±18 | 54% | 100% |" in report(*games)


def test_accuracy_is_labelled():
    assert "cannot be compared with Chess.com's" in report(facts(fact()))


def test_hanging_is_about_material_won_not_who_is_ahead():
    text = report(facts(*hanging(5)))
    assert "your opponent could take material at once and come out at least 2 pawns' worth ahead" in text


def test_heading_names_the_player():
    assert report(facts()).startswith("# Chess report for Alice: last 30 days\n")


def test_time_class_is_named_when_chosen():
    assert "\n1 rapid game, 15 Dec 2026" in render([facts()], 30, [], "Alice", "rapid")
    assert "No blitz games to report from the last 30 days." in render([], 30, [], "Alice", "blitz")


def test_report_says_how_many_mistakes_have_no_named_cause():
    pawns = [fact(loss=20.0, cause=Cause("pawn"))] * 9
    others = [fact(loss=20.0, cause=Cause("no_material"))] * 6
    text = report(facts(*hanging(5), *pawns, *others))
    assert "5 of your 20 mistakes have one of these causes." in text
    assert "9 came down to a pawn or two, and 6 were about something other than material" in text


def test_the_longest_repeated_line_of_each_opening():
    moves = [fact(ply=0, move_number=1, played="e4", phase="opening")]
    replies = [fact(ply=1, move_number=1, played="e5", phase="opening", fen="8/8/8/8/8/8/8/8 b - - 0 1")]
    text = report(*[facts(*moves, opponent=replies)] * 9, facts(*moves, opponent=replies, player_result="resigned"))
    assert "- Italian Game (White): 1. e4 e5 (10 games, score 90% ±21)" in text
    assert "The longest line you repeated in each opening, up to move 8" in text


def test_opening_moves_to_change():
    def slip(number, loss=8.0):
        slipped = fact(game=game(number), ply=0, move_number=1, played="a4", best="e4", loss=loss, phase="opening",
                       fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        return facts(slipped, number=number)

    text = report(slip(1), slip(2), slip(3, loss=0.0))
    assert "### Opening moves to change" in text
    assert "cost you 5 or more points of win chance in at least 2 games" in text
    assert (
        "| [Start](https://lichess.org/editor/rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR_w_KQkq_-_0_1?color=white) "
        "| 3 games | a4 (2 games) | **e4** | 8 |"
    ) in text
    assert "moves to change" not in report(slip(1), slip(2, loss=0.0), slip(3, loss=0.0))
