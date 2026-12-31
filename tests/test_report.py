from datetime import datetime

import pytest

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
        lead=20.0,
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


@pytest.mark.parametrize("tactic, theme, hint", [
    ("trapped piece", "trappedPiece", "A piece with nowhere to go"),
    ("removing the defender", "capturingDefender", "A piece that guards another"),
])
def test_newer_tactics_have_puzzles_and_a_hint(tactic, theme, hint):
    text = report(facts(*causes("missed_tactic", 5, tactic=tactic)))
    assert f"https://lichess.org/training/{theme})" in text
    assert f"By kind: {tactic} 5." in text
    assert f"| {hint} |" in text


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
    for heading in ("a winning position", "resigned early", "Try these", "## Openings", "## Tactics"):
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
    assert text.split("## Your games")[1].count("](https://www.chess.com/game/live/") == 3


def at_move_11(win_before, *later, count=1, **overrides):
    return [facts(fact(move_number=11, win_before=win_before), *later, **overrides) for _ in range(count)]


def test_openings_table():
    games = at_move_11(70.0, count=6) + at_move_11(50.0, count=3) + at_move_11(20.0) + [facts()] * 2
    section = report(*games).split("## Openings")[1]
    assert "| Opening | Games | Score | Ahead | Level | Behind | Ended sooner |" in section
    assert "| Italian Game (White) | 12 | 100% ±16 | 6 | 3 | 1 | 2 |" in section
    assert "win chance was 60% or more" in section and "below 40%" in section


def test_opening_block_scores_the_games_that_were_ahead():
    games = at_move_11(70.0, count=15) + at_move_11(70.0, count=5, player_result="resigned")
    text = report(*games)
    assert "### Italian Game (White)" in text
    assert "- **When you came out ahead:** you scored 75% in 20 games." in text
    others = at_move_11(70.0, count=20, player_is_white=False, player_result="agreed")
    text = report(*games, *others)
    assert "you scored 75% in 20 games. In your other openings you scored 50% when ahead, in 20 games." in text


def test_opening_block_does_not_judge_a_few_games():
    text = report(*at_move_11(70.0, count=3), *[facts()] * 7)
    assert "- **When you came out ahead:** you scored 100% in 3 games. That is too few to judge." in text
    assert "- **When you came out ahead:** this has not happened yet." in report(*[facts()] * 10)


def test_opening_block_names_the_costliest_mistake_after_the_opening():
    slip = fact(loss=40.0, cause=Cause("hanging"))
    text = report(*at_move_11(50.0, slip, count=10), *[facts(player_is_white=False)] * 10)
    assert (
        "- **Costliest kind of mistake after move 10:** leaving something your opponent could take at once. "
        "You did this 10 times, or 10 times per 10 games. Across all your games it is 5 times per 10 games. "
        "Example: [move 14](https://www.chess.com/game/live/1), where you played Qd2. "
        "Better was d5. It cost you 40 points of win chance."
    ) in text
    few = report(*at_move_11(50.0, slip, count=2), *[facts()] * 8)
    assert "You did this 2 times, which is too few to call it a habit. Example:" in few
    assert "Costliest kind" not in report(*[facts()] * 10)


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


def test_report_says_how_many_mistakes_stay_unexplained():
    pawns = [fact(loss=20.0, cause=Cause("pawn"))] * 9
    others = [fact(loss=20.0, cause=Cause("no_material"))] * 6
    text = report(facts(*hanging(5), *causes("lost_pawn", 2), *pawns, *others))
    assert "7 of your 22 mistakes have one of these causes. This report cannot explain the other 15 yet:" in text
    assert "9 were partly about a pawn or two, and 6 were about something other than material" in text
    assert "cannot explain" not in report(facts(*hanging(5)))


def test_pawns_are_only_also_seen():
    text = report(*[facts(*causes("lost_pawn", 2, 50.0), *causes("missed_pawn", 1, 50.0), *hanging(1))] * 25)
    assert "| Lost a pawn | 50 | 0 | 2500 |" in text and "| Missed winning a pawn | 25 | 0 | 1250 |" in text
    assert "decide fewer games" in text
    assert "### 1. Left material hanging" in text and "### 2" not in text
    assert "pawn" not in text.split("## What to learn")[1].split("## Work on these")[0].replace("pawn or two", "")
    assert "decide fewer games" not in report(facts(*hanging(4)))


def test_the_longest_repeated_line_of_each_opening():
    moves = [fact(ply=0, move_number=1, played="e4", phase="opening")]
    replies = [fact(ply=1, move_number=1, played="e5", phase="opening", fen="8/8/8/8/8/8/8/8 b - - 0 1")]
    text = report(*[facts(*moves, opponent=replies)] * 9, facts(*moves, opponent=replies, player_result="resigned"))
    assert "- **Line you repeated most:** 1. e4 e5 (10 games, score 90% ±21)" in text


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


def learn(*games):
    return report(*games).split("## What to learn")[1].split("\n## ")[0]


def test_what_to_learn_comes_first_and_explains_its_terms():
    text = report(facts(*hanging(5)))
    assert text.index("## What to learn") < text.index("Win chance is") < text.index("## Work on these")
    assert text.count("Win chance is") == text.count("only from their moves in these same games") == 1


def test_nothing_to_learn_is_said_plainly():
    assert "Nothing stands out clearly enough yet" in learn(facts())
    assert "Nothing stands out" not in learn(*[facts(player_result="resigned", final_win_chance=60.0)] * 5)


def test_learn_a_weak_spot():
    text = learn(*[facts(fact(loss=40.0, cause=Cause("hanging")))] * 20)
    assert (
        "1. **Stop leaving things where they can be taken.** Your mistake: leaving something your opponent could take "
        "at once. You did this 20 times. Your opponents did it 0 times. "
        "Example: [move 14](https://www.chess.com/game/live/1), where you played Qd2."
    ) in text
    assert "**Do this:** Solve 10 of [these puzzles](https://lichess.org/training/hangingPiece) a day." in text


def test_learn_a_weak_spot_that_also_had_more_chances():
    missed, found = fact(loss=20.0, chance="fork", cause=Cause("missed_tactic", "fork")), fact(chance="fork")
    games = [facts(missed)] * 25 + [facts(found)] * 25 + [facts(opponent=[found])] * 20
    assert (
        "Counting only positions where one move was clearly best, you had 50 such chances and found 50% of them. "
        "Your opponents had 20 and found 100%. "
        "So part of the gap is that you had more chances."
    ) in learn(*games)
    assert "part of the gap" not in learn(*games, *[facts(opponent=[found])] * 30)


def test_every_cause_can_be_worded():
    for key in TITLES:
        text = learn(*[facts(fact(loss=40.0, cause=Cause(key), chance=chance), opponent=[fact(chance=chance, played="Qd2#")])
                       for chance in ("fork", "hanging piece", "mate in 1") for _ in range(20)])
        assert "Your mistake: " in text and "**Do this:**" in text


def test_learn_to_win_won_positions():
    slip = fact(win_before=90.0, loss=50.0, cause=Cause("hanging"))
    text = learn(*[facts(slip, player_result="resigned")] * 5, *[facts(fact(win_before=85.0))] * 5)
    assert (
        "**Turn winning positions into wins.** You had a winning position (a win chance of 80% or more on your turn) "
        "in 10 games and did not win 5 of them. The mistake that gave the win away most often: leaving something "
        "your opponent could take at once, in 5 of the 5. Example: [move 14]"
    ) in text
    assert "Your opponents" not in text.split("**Turn")[1]
    theirs = [facts(opponent=[fact(win_before=85.0)], player_result="resigned")] * 20
    assert "Your opponents had one in 20 games and did not win 0 of them." in learn(
        *[facts(slip, player_result="resigned")] * 5, *theirs
    )


def test_learn_not_to_resign_early():
    text = learn(*[facts(player_result="resigned", final_win_chance=60.0)] * 5)
    assert (
        "**Do not resign while you can still play.** You resigned 5 games. In 5 of them your win chance was still 35% "
        "or more. Example: [this game](https://www.chess.com/game/live/1), where it was 60%."
    ) in text


def test_learn_what_comes_after_an_opening():
    slip = fact(loss=40.0)
    black = dict(player_is_white=False)
    lost = at_move_11(70.0, slip, count=15, player_result="resigned", **black)
    text = learn(*at_move_11(70.0, count=30), *at_move_11(70.0, count=5, **black), *lost)
    assert (
        "**In the Italian Game (Black), work on what comes after the opening.** After 10 moves you were ahead "
        "(a win chance of 60% or more) in 20 games, but you scored only 25% in them. In your other openings you scored 100% "
        "when you were ahead. That is only 20 games, so take it as a hint. Example: [move 14]"
    ) in text


def test_learn_that_the_openings_are_fine():
    lost = at_move_11(70.0, fact(loss=40.0), count=5, player_result="resigned")
    text = learn(*at_move_11(70.0, count=10), *lost, *at_move_11(50.0, count=2), *at_move_11(30.0))
    assert (
        "**Your openings as a whole are fine. Work on what comes after them.** After 10 moves you were ahead (a win "
        "chance of 60% or more) in 15 games, level in 2 and behind (below 40%) in 1. You did not win 5 of the 15 games "
        "in which you were ahead. Example: [move 14]"
    ) in text


def test_learn_one_opening_move():
    slips = [facts(fact(game=game(n), ply=0, move_number=1, played="a4", best="e4", loss=8.0,
                        fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"), number=n) for n in range(3)]
    text = learn(*slips)
    assert (
        "**Change one opening move: play e4 instead of a4.** This is about [the starting position]"
        "(https://lichess.org/editor/rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR_w_KQkq_-_0_1?color=white). "
        "You reached it in 3 games. In 3 of them you played a4 and it cost you 5 points of win chance or more, 8 on "
        "average. That is only 3 games, so take it as a hint.\n\n   **Do this:** Open"
    ) in text


def stages(known=300, early=300, middlegame=300):
    """One game with enough moves in each stage; the named opening ends after 5 half-moves."""
    def moves(loss, known=300, early=300, middlegame=300):
        return (
            [fact(ply=4, move_number=3, phase="opening", loss=loss)] * known
            + [fact(ply=5, move_number=3, phase="opening", loss=3 * loss)] * early
            + [fact(loss=6 * loss)] * middlegame
        )

    theirs = moves(1.5)
    return [facts(*moves(1.0, known, early, middlegame), opponent=theirs)] + [facts()] * 9


def test_openings_say_what_a_move_costs_at_each_stage():
    text = report(*stages())
    assert (
        "On average, one of your moves lost 1.0 points of win chance while the moves still had an opening name, "
        "3.0 in the rest of your first 10 moves, and 6.0 in the middlegame. For your opponents it was 1.5, 4.5 and 9.0."
    ) in text


@pytest.mark.parametrize("few", ["known", "early", "middlegame"])
def test_the_cost_of_a_move_needs_enough_moves_at_each_stage(few):
    assert "On average, one of your moves" not in report(*stages(**{few: 299}))


def test_themes_to_study():
    fork = [
        facts(fact(game=game(n), loss=12.0, cause=Cause("missed_tactic", "fork")), number=n) for n in range(1, 11)
    ]
    text = render(fork, 180, [], "sample", "all")
    section = text.split("## Themes to study\n")[1].split("\n## ")[0]
    assert "**Forks.**" in section
    assert "You missed this 10 times (your opponents 0)." in section
    assert section.count("https://lichess.org/editor/") == 3
    assert "you missed it with Qd2. Better was d5" in section
    assert "Recognise it" in section and "other side" in section


def test_only_three_themes_are_shown_and_the_rest_are_named():
    kinds = [("missed_tactic", "fork", 40), ("missed_break", None, 30), ("hanging", None, 20), ("missed_mate", None, 12)]
    games = [
        facts(*causes(key, 1, loss=loss, tactic=tactic), number=100 * k + n)
        for k, (key, tactic, loss) in enumerate(kinds) for n in range(10)
    ]
    section = render(games, 180, [], "sample", "all").split("## Themes to study\n")[1].split("\n## ")[0]
    assert section.index("**Forks.**") < section.index("**Pawn breaks.**") < section.index("**Loose pieces.**")
    assert "**Checkmate patterns.**" not in section
    assert "Also seen often: checkmate patterns (10 times)." in section


def test_a_theme_says_what_was_allowed_and_where_it_stands_out():
    caro = Opening("Caro-Kann Defense", None, 2)
    games = [
        facts(fact(game=game(n), loss=12.0, cause=Cause("allowed_tactic", "fork")), number=n) for n in range(1, 13)
    ]
    games = [GameFacts(g.game, g.moves, [], 50.0, False, caro) for g in games]
    games += [facts(number=n) for n in range(100, 151)]
    games.append(GameFacts(game(200), [], [], 50.0, False, caro))
    section = render(games, 180, [], "sample", "all").split("## Themes to study\n")[1].split("\n## ")[0]
    assert "You allowed it 12 times (your opponents 0)." in section and "missed" not in section.split("**One way")[0]
    assert "you allowed it with Qd2. Better was d5" in section
    assert "it came up in 12 of those 13 games" in section


def test_a_theme_compares_each_side_with_the_opponents():
    def games(key, theirs):
        return [
            facts(fact(game=game(n), loss=12.0, cause=Cause(key)), opponent=causes(theirs, 2), number=n)
            for n in range(1, 11)
        ]

    def section(played):
        return render(played, 180, [], "sample", "all").split("## Themes to study\n")[1]

    both = section(games("missed_material", "hanging"))
    assert "You missed this 10 times (your opponents 0) and allowed it 0 times (your opponents 20)." in both
    both = section(games("hanging", "missed_material"))
    assert "You missed this 0 times (your opponents 20) and allowed it 10 times (your opponents 0)." in both


def test_centre_pushes_have_their_own_wording():
    pushes = [facts(fact(loss=12.0, best="d4", cause=Cause("no_material")), number=n) for n in range(1, 11)]
    section = render(pushes, 180, [], "sample", "all").split("## Themes to study\n")[1]
    assert "You missed such a push 10 times (your opponents 0)." in section


def test_no_themes_section_without_a_theme():
    assert "Themes to study" not in render([facts(*hanging(3))], 180, [], "sample", "all")


def style_section(games, schools=None):
    return render(games, 180, [], "sample", "all", schools).split("## Your playing style\n")[1].split("\n## ")[0]


def test_style_needs_a_hundred_games():
    section = style_section([facts(number=n) for n in range(99)], "../schools.md")
    assert "needs at least 100 analysed games, and this report has 99" in section
    assert "|" not in section and "school" not in section


def styled(mine, theirs, **options):
    from test_style import games

    return games(100, mine, theirs, **options)


def test_style_compares_and_names_the_closest_school():
    from test_style import prefer

    games = prefer(styled(dict(took=2, checked=2), dict(took=6, checked=6)), ("Be2", "Nxe4"), ("Rd1", "Re1+"))
    section = style_section(games, "../schools.md")
    assert "| Took, when that lost no material | 20% | 60% | less often |" in section
    assert "| Gave check, when that lost no material | 20% | 60% | less often |" in section
    assert "you could trade with Nxe5 and played Be7. The computer rates both about the same. [Game](" in section
    assert "you could give check with Re8+ and played Rd8." in section
    assert section.count("?color=black)") == 2 and "?color=white" not in section  # the newest game was as Black
    assert "**Closest school: the Hypermoderns.**" in section and "not a measurement" in section
    assert "[The schools of chess](../schools.md)" in section
    assert "Do this" not in section


def test_style_without_the_schools_page_has_no_link():
    assert "](../" not in style_section(styled(dict(took=2), dict(took=6)))


def test_style_can_find_no_clear_lean():
    section = style_section(styled(dict(took=4, checked=4), dict(took=4, checked=4)))
    assert "| Took, when that lost no material | 40% | 40% | no clear difference |" in section
    assert "**Closest school: no clear lean.**" in section
    assert "- [Move" not in section


def test_style_shows_the_pace_in_seconds():
    section = style_section(styled(dict(seconds=10.0), dict(seconds=20.0)))
    assert "| Time for a move | 10 seconds | 20 seconds | faster |" in section


def test_style_cannot_compare_one_colour():
    section = style_section(styled(dict(took=2), dict(took=6), colours=(True,)), "../schools.md")
    assert "with both colours" in section
    assert "|" not in section and "Closest" not in section


def test_a_player_who_takes_gets_such_an_example():
    from dataclasses import replace

    games = styled(dict(took=6), dict(took=2))
    for g in games:
        g.moves[:] = [replace(m, best="Bd3", loss=1.0) if "x" in m.played else m for m in g.moves]
    section = style_section(games)
    assert "you played Nxe5, and could play the quiet Bd3. The computer rates both about the same. [Game](" in section
    assert "You take and trade more readily" in section


def habit(key, mine, theirs, lean, **fields):
    from gambit_ai.style import Habit

    return Habit(key, mine, theirs, lean, **fields)


def style_text(*habits, school=None):
    from gambit_ai.report import _style
    from gambit_ai.style import Style

    return "\n".join(_style(Style(list(habits), school, []), 100, None))


@pytest.mark.parametrize("key, lean, verdict, sentence", [
    ("taking", -1, "less often", "You leave pieces and pawns facing each other more often"),
    ("taking", 1, "more often", "You take and trade more readily"),
    ("checks", -1, "less often", "You give check less often"),
    ("checks", 1, "more often", "You give check more often"),
    ("castling", -1, "less often", "You castle queenside less often"),
    ("castling", 1, "more often", "You castle queenside more often"),
    ("pace", -1, "faster", "You decide faster"),
    ("pace", 1, "slower", "You take more time"),
])
def test_every_lean_has_its_own_words(key, lean, verdict, sentence):
    mine, theirs = (40, 20) if lean > 0 else (20, 40)
    text = style_text(habit(key, mine, theirs, lean))
    assert f"| {verdict} |" in text and sentence in text


@pytest.mark.parametrize("school, name, idea", [
    ("romantic", "the Romantics", "You take more and check more"),
    ("classical", "the Classical school", "You take more but check less"),
    ("hypermodern", "the Hypermoderns", "You take less and check less"),
])
def test_every_school_has_its_own_words(school, name, idea):
    text = style_text(habit("pace", 10.0, 10.0, 0), school=school)
    assert f"**Closest school: {name}.** {idea}" in text
    assert "Sacrifices, plans and defence were not counted" in text  # what was not measured


def test_a_habit_that_differs_by_colour_shows_both():
    text = style_text(habit("castling", 0.33, 0.15, 0, colours=((0.57, 0.12), (0.10, 0.17))))
    assert "| Castled queenside, when castling | 33% | 15% | depends on the colour |" in text
    assert "White: you 57%, opponents 12%. Black: you 10%, opponents 17%." in text


def test_a_habit_of_the_opening_says_so():
    late = "After move 10 this difference is too small to be sure of."
    assert late in style_text(habit("taking", 0.3, 0.4, -1, only_early=True))
    assert late not in style_text(habit("taking", 0.3, 0.4, -1))


def test_rounding_does_not_hide_a_difference():
    assert "| 1.6 seconds | 2.4 seconds | faster |" in style_text(habit("pace", 1.6, 2.4, -1))
    assert "| 3.6% | 4.4% | less often |" in style_text(habit("checks", 0.036, 0.044, -1))
