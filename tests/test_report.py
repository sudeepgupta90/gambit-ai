from datetime import datetime

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.report import render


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
        phase="middlegame",
        seconds_spent=20.0,
        best_gain=0,
        reply_gain=0,
        best_is_break=False,
    )
    return MoveFact(**fields | overrides)


def facts(*moves, number=1, final_win_chance=50.0, **game_overrides):
    return GameFacts(game(number, **game_overrides), list(moves), final_win_chance, players_turn=False)


def hanging(count, loss=12.4):
    return [fact(loss=loss, reply_gain=3) for _ in range(count)]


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
    assert text.lower().index("win chance is") == text.lower().index("win chance")


def test_pattern_shows_count_and_opportunities():
    quiet = [fact() for _ in range(39)]
    assert "21 of 60 moves you played" in report(facts(*hanging(21), *quiet))


def test_pattern_shows_average_loss_per_game():
    text = report(facts(*hanging(5, loss=12.0)), facts())
    assert "costs you 30 win-chance points per game" in text


def test_overlap_and_time_caveats_are_present():
    text = report(facts(*hanging(5)))
    assert "One move can count in more than one pattern." in text
    assert "Fast moves are often the easy ones, so this shows a link, not a cause." in text


def test_rare_patterns_are_named():
    text = report(facts(*hanging(4)))
    assert "Nothing repeated often enough to rank" in text
    assert "Too few to rank:" in text
    assert "Left material hanging" in text


def test_notices_come_first():
    text = report(facts(*hanging(5)), notices=["Network down; using stored games."])
    assert text.index("Network down") < text.index("Left material hanging")


def test_no_games():
    text = render([], 30, [], "Alice", "all")
    assert "No games to report from the last 30 days." in text
    assert "##" not in text


def test_no_games_keeps_notices():
    assert "Network down" in render([], 30, ["Network down."], "Alice", "all")


def test_no_clock_data():
    text = report(facts(fact(seconds_spent=None)))
    assert "## Mistakes by time" not in text
    assert "Fast moves" not in text


def test_sections_with_nothing_to_say_are_left_out():
    text = report(facts(fact(), player_result="resigned", final_win_chance=10.0))
    for heading in ("Winning positions", "Early resignations", "Openings"):
        assert heading not in text


def test_empty_phases_and_time_buckets_are_left_out():
    text = report(facts(fact(loss=10.0), fact()))
    assert "- Middlegame: 50% (1 of 2 moves)" in text
    assert "- 15 to 30 s: 50% (1 of 2 moves)" in text
    assert "Endgame" not in text
    assert "under 5 s" not in text


def test_winning_positions():
    text = report(facts(fact(win_before=85.0), player_result="agreed"), facts(fact(win_before=90.0)))
    assert "## Winning positions not won" in text
    assert "that you did not win: 1 of 2." in text


def test_early_resignations_show_five_and_count_the_rest():
    games = [
        facts(number=n, player_result="resigned", final_win_chance=40.0 + n) for n in range(1, 8)
    ]
    text = report(*games)
    assert "[15 Dec 2026](https://www.chess.com/game/live/7): win chance 47%" in text
    assert text.count("](https://www.chess.com/game/live/") == 5
    assert "live/2)" not in text
    assert "And 2 more." in text


def test_openings():
    games = [facts() for _ in range(10)]
    assert "- Italian Game as White: 10 games, score 100%, win chance at move 11: -" in report(*games)

    games[0] = facts(fact(move_number=11, win_before=54.4))
    assert "win chance at move 11: 54%" in report(*games)


def test_hanging_is_about_material_won_not_who_is_ahead():
    text = report(facts(*hanging(5)))
    assert "let your opponent win material worth at least 2 pawns more than you had just taken" in text


def test_heading_names_the_player():
    assert report(facts()).startswith("# Chess report for Alice: last 30 days\n")


def test_time_class_is_named_when_chosen():
    assert "\n1 rapid game, 15 Dec 2026" in render([facts()], 30, [], "Alice", "rapid")
    assert "No blitz games to report from the last 30 days." in render([], 30, [], "Alice", "blitz")


def test_report_says_how_much_the_patterns_cover():
    text = report(facts(*hanging(5), *[fact(loss=20.0) for _ in range(15)]))
    assert "These kinds of mistake, common or rare, cover 5 of your 20 mistakes. The other 15 fit none of them yet." in text
