import re
from datetime import date

import pytest
from test_learning import thrown
from test_paths import ADVANCE, plan as caro_game
from test_report import fact, facts

from gambit_ai.focus import Focus, Week, choose_focus
from gambit_ai.patterns import TITLES
from gambit_ai.plan import find, render_plan
from gambit_ai.tactics import Cause

START = date(2026, 12, 31)
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
# Puzzle themes that exist on Lichess.
LICHESS = {"mix", "advantage", "defensiveMove", "hangingPiece", "mate", "opening"}


def written(games, focus=None, number=1, notices=(), time_class="all"):
    found = find(games)
    focus = focus or choose_focus(found.points, found.ranked)
    week = Week(focus, START, number) if focus else None
    return render_plan(found, week, 180, list(notices), "Alice", time_class)


def section(text, heading):
    return text.split(f"## {heading}")[1].split("\n## ")[0]


def slip(number, key="hanging", loss=20.0, tactic=None, **overrides):
    """A game with one mistake of this kind, in a position of its own."""
    fields = dict(loss=loss, cause=Cause(key, tactic), fen=f"8/8/8/8/8/8/{number % 7 + 1}k/K7 w - - 0 {number}", best=f"Kb{number}")
    move = fact(**fields | overrides)
    game = facts(move, number=number, player_result="resigned")
    return facts(fact(**fields | overrides | {"game": game.game}), number=number, player_result="resigned")


def opening_slip(number, played="a4", better="Nf3", loss=6.0, fen=FEN, **overrides):
    return slip(number, None, loss, played=played, best=better, fen=fen, move_number=3, ply=4, phase="opening", **overrides)


def test_the_plan_says_when_it_runs_and_what_it_rests_on():
    text = written([slip(n) for n in range(1, 41)], time_class="rapid")
    assert text.startswith("# Study plan for Alice\n\n31 Dec 2026 to 6 Jan 2027, from your 40 rapid games of the last 180 days.")
    end = section(text, "When the week ends")
    assert "7 Jan 2027" in end and "`--new`" in end


def test_the_sections_come_in_order_with_the_answers_last():
    text = written([slip(n) for n in range(1, 41)])
    assert re.findall(r"^## (.*)", text, re.MULTILINE) == [
        "Your focus this week", "Every day, about 20 minutes", "Your own positions", "Once this week",
        "In every game", "When the week ends", "Answers",
    ]


def test_a_weak_spot_is_explained_in_numbers():
    games = [slip(n) for n in range(1, 41)] + [facts(opponent=[fact(loss=20.0, cause=Cause("hanging"))], number=99)]
    focus = section(written(games), "Your focus this week")
    assert "**Stop leaving things where they can be taken.**" in focus
    assert "You did this 40 times in 41 games. Your opponents did it once in the same games." in focus
    assert "costs you most" in focus and "hint" not in focus and "%" not in focus


def test_the_costliest_mistake_is_explained_as_such_and_few_games_are_a_hint():
    games = [slip(n) for n in range(1, 6)] + [slip(n, "missed_break", 11.0) for n in range(6, 11)]
    focus = section(written(games), "Your focus this week")
    assert "You did this 5 times in 10 games. Your opponents did not do it at all." in focus
    assert "costs you most" in focus and "only 10 games" in focus
    # A focus kept from an earlier day may cost less by now.
    assert "costs you most" not in section(written(games, Focus("mistake", "missed_break")), "Your focus this week")


def test_a_hint_is_for_fewer_than_thirty_games():
    games = [slip(n) for n in range(1, 31)]
    assert "hint" in written(games[:29]) and "hint" not in written(games)


def chances(mine, theirs):
    """Games with these numbers of found and missed chances."""
    def move(missed):
        return fact(chance="fork", loss=20.0 * missed, cause=Cause("missed_tactic") if missed else None)
    return [facts(move(m)) for m in [False] * mine[0] + [True] * mine[1]] + [
        facts(opponent=[move(m)]) for m in [False] * theirs[0] + [True] * theirs[1]
    ]


def test_missed_chances_are_compared_as_shares():
    text = section(written(chances((25, 25), (20, 5))), "Your focus this week")
    assert "you had more chances" in text and "you found 50% of your clear chances and they found 80% of theirs" in text
    text = section(written(chances((15, 25), (32, 8))), "Your focus this week")
    assert "more chances" not in text and "You found 38% of your clear chances. They found 80% of theirs." in text


def test_wins_given_away_are_explained_in_numbers():
    games = [thrown(fact(loss=30.0, cause=Cause("hanging")))] * 6
    text = written(games)
    focus = section(text, "Your focus this week")
    assert "**Turn winning positions into wins.**" in focus
    assert "You had a clearly winning position, by the computer's estimate, in 6 games. You did not win 6 of them." in focus
    assert "leaving something your opponent could take at once, in 6 of the 6" in focus
    assert "Once you are winning, slow down: before each move, ask what your opponent can take." in text
    assert "training/hangingPiece" in text
    # The reason kept from an earlier day is no longer the most common one.
    focus = section(written(games, Focus("wins", "missed_mate")), "Your focus this week")
    assert "in 6 games" in focus and "most often" not in focus


def test_wins_given_away_without_a_known_reason():
    text = written([thrown()] * 6)
    assert "most often" not in text and "training/defensiveMove" in text and "None" not in text


def test_the_opponents_wins_are_compared_only_if_there_are_enough():
    theirs = [facts(opponent=[fact(win_before=90.0)], player_result="resigned")]
    assert "opponents" not in section(written([thrown()] * 6 + theirs * 19), "Your focus this week")
    assert "Your opponents had one in 20 games and did not win 0" in written([thrown()] * 6 + theirs * 20)


def test_an_opening_move_is_the_focus_and_the_task():
    games = [opening_slip(n) for n in range(1, 4)]
    text = written(games)
    focus = section(text, "Your focus this week")
    assert "**Play Nf3 instead of a4 in " in focus and "You reached this position in 3 games" in focus
    assert "In 3 of them you played a4" in focus and "only 3 games" in focus
    assert "to go by" not in focus and "training/opening" in text
    assert "play Nf3" in section(text, "Once this week")
    assert "Take your time" in section(text, "In every game")


def test_an_opening_focus_without_games_shows_the_position_but_no_numbers():
    focus = Focus("opening", fen=FEN, played="a4", better="Nf3")
    for games in ([], [facts()], [opening_slip(n, better="Nc3") for n in range(1, 4)]):
        text = section(written(games, focus), "Your focus this week")
        assert "**Play Nf3 instead of a4 in [this position](https://lichess.org/editor/rnbqkbnr" in text
        assert "do not give clear numbers" in text and " 0 " not in text and "You reached" not in text


@pytest.mark.parametrize("focus", [Focus("mistake", "hanging"), Focus("wins", "hanging"), Focus("wins")])
@pytest.mark.parametrize("games", [[], [slip(1)]])
def test_a_kept_focus_without_support_shows_no_numbers(focus, games):
    text = section(written(games, focus), "Your focus this week")
    assert "do not give clear numbers" in text and not re.search(r"\d", text)


@pytest.mark.parametrize("kind", ["mistake", "wins"])
@pytest.mark.parametrize("key", TITLES)
def test_every_cause_gives_a_whole_plan(kind, key):
    text = written([slip(n, key) for n in range(1, 8)], Focus(kind, key))
    themes = re.findall(r"https://lichess.org/training/(\w+)", text)
    assert len(themes) == 1 and set(themes) <= LICHESS
    assert "None" not in text and section(text, "In every game").strip().count(".") == 1


def test_causes_without_puzzles_of_their_own_say_so():
    games = [slip(n, "missed_break") for n in range(1, 8)]
    assert "training/mix" in written(games) and "no puzzles for exactly this" in written(games)
    assert "no puzzles for exactly this" not in written([slip(1)] * 7)


def test_own_positions_fit_the_focus_and_hide_the_answer():
    games = [slip(n, loss=20.0 + n) for n in range(1, 8)] + [slip(9, "missed_break", 90.0, best="d9")]
    text = written(games, Focus("mistake", "hanging"))
    question, answers = section(text, "Your own positions"), section(text, "Answers")
    assert question.count("[Board](https://lichess.org/editor/") == 5
    assert "chess.com" not in question and "Kb" not in question and "Qd2" not in question
    assert "1. Kb7 (you played Qd2). [Game](https://www.chess.com/game/live/7)" in answers
    assert "5. Kb3 " in answers and "6." not in answers and "d9" not in text


def test_positions_say_whose_move_it_is():
    text = written([slip(1, move_number=25)] * 5)
    assert "1. [Board](https://lichess.org/editor/8/8/8/8/8/8/2k/K7_w_-_-_0_1?color=white), move 25, you have White" in text
    black = facts(fact(loss=20.0, cause=Cause("hanging")), player_is_white=False)
    move = fact(loss=20.0, cause=Cause("hanging"), game=black.game)
    text = written([facts(move, player_is_white=False)] * 5)
    assert "?color=black), move 14, you have Black" in text


def test_the_same_position_is_asked_once():
    text = written([slip(n, fen="8/8/8/8/8/8/k7/K7 w - - 0 1") for n in range(1, 8)])
    assert section(text, "Your own positions").count("[Board]") == 1


def test_positions_for_wins_come_from_the_games_not_won_and_show_the_reason_first():
    lost = [thrown(fact(loss=30.0, cause=Cause("hanging"), best="Kb1", fen="8/8/8/8/8/8/k7/K7 w - - 0 1")),
            thrown(fact(loss=50.0, cause=Cause("pawn"), best="Kb2", fen="8/8/8/8/8/k7/8/K7 w - - 0 1"))]
    won = facts(fact(win_before=90.0, loss=60.0, best="Kb3", cause=Cause("hanging")))
    answers = section(written([*lost, won], Focus("wins", "hanging")), "Answers")
    assert "1. Kb1" in answers and "2. Kb2" in answers and "Kb3" not in answers


def test_positions_for_an_opening_come_from_the_first_moves_without_the_one_shown():
    games = [opening_slip(n, loss=12.0) for n in range(1, 4)]
    games += [opening_slip(4, "h4", "Nc3", 15.0, "8/8/8/8/8/8/k7/K7 w - - 0 4"), slip(5, best="Kb5", move_number=11)]
    games += [opening_slip(6, "h3", "Bf4", 9.0, "8/8/8/8/8/k7/8/K7 w - - 0 4")]
    answers = section(written(games, Focus("opening", fen=FEN, played="a4", better="Nf3")), "Answers")
    assert "1. Nc3 (you played h4)" in answers and "2." not in answers


def test_the_move_to_change_is_not_also_asked():
    games = [opening_slip(n, loss=30.0) for n in range(1, 4)]
    games = [facts(fact(**vars(g.moves[0]) | {"cause": Cause("hanging")}), number=n) for n, g in enumerate(games)]
    text = written(games, Focus("mistake", "hanging"))
    task = section(text, "Once this week")
    assert "play Nf3 instead of a4" in task and "That is only 3 games, so take it as a hint." in task
    assert "## Your own positions" not in text and "## Answers" not in text
    assert "## Every day, about 15 minutes" in text and "own positions" not in text


def test_the_next_week_brings_other_positions():
    games = [slip(n, loss=20.0 + n) for n in range(1, 8)]
    answers = section(written(games, number=2), "Answers")
    assert re.findall(r"Kb\d", answers) == ["Kb2", "Kb1", "Kb7", "Kb6", "Kb5"]


def test_the_opening_task_changes_every_week():
    other = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    games = [opening_slip(n, loss=9.0) for n in range(1, 4)] + [opening_slip(n, "h4", "d4", 7.0, other) for n in range(4, 7)]
    focus = Focus("mistake", "hanging")
    tasks = [section(written(games, focus, number), "Once this week") for number in (1, 2, 3)]
    assert "play Nf3 instead of a4" in tasks[0] and "play d4 instead of h4" in tasks[1] and tasks[2] == tasks[0]
    # The focus itself is a move to change, so that is the task in any week.
    focus = Focus("opening", fen=FEN, played="a4", better="Nf3")
    assert "play Nf3" in section(written(games, focus, 2), "Once this week")


def test_a_lesson_is_the_task_if_its_opening_is_played():
    task = section(written([caro_game(number=n) for n in range(10)], Focus("wins")), "Once this week")
    assert f"Caro-Kann Defense, {ADVANCE}" in task and "with Black" in task
    assert "1. e4 c6 2. d4 d5 3. e5 Bf5" in task and "g4" in task


def test_a_lesson_comes_after_the_costliest_move_to_change():
    games = [caro_game(number=n) for n in range(10)] + [opening_slip(n) for n in range(20, 23)]
    games += [opening_slip(n, "h4", "d4", 5.5, "8/8/8/8/8/8/k7/K7 w - - 0 4") for n in range(30, 33)]
    tasks = [section(written(games, Focus("wins"), number), "Once this week") for number in (1, 2, 3)]
    assert "instead of a4" in tasks[0] and "Caro-Kann" in tasks[1] and "instead of h4" in tasks[2]


def test_otherwise_the_latest_lost_game_is_replayed():
    games = [facts(number=1, player_result="resigned", end_time=1000), facts(number=2, player_result="resigned", end_time=3000),
             facts(number=3, player_result="resigned", end_time=2000), facts(number=4, end_time=4000)]
    task = section(written(games), "Once this week")
    assert "latest lost game" in task and "`gambit game https://www.chess.com/game/live/2`" in task
    task = section(written(games[3:]), "Once this week")
    assert "lost" not in task and "live/4`" in task


def test_without_a_focus_there_is_a_general_plan():
    text = written([slip(1, "missed_tactic"), facts(number=2)])
    assert "Nothing stands out" in text and "2 games" in text
    assert "training/mix" in text and "no puzzles for exactly this" not in text
    assert "[Board]" in section(text, "Your own positions")
    assert "Before each move, ask what your opponent can take." in section(text, "In every game")
    assert "Jan 2027" not in text and "## When the week ends" not in text and "run the same command again" in text


def test_without_a_focus_resigning_early_is_the_habit():
    games = [facts(number=n, player_result="resigned", final_win_chance=60.0) for n in range(5)]
    assert "Before you resign" in section(written(games), "In every game")


def test_without_games():
    text = written([], notices=["Offline."], time_class="blitz")
    assert "**Note:** Offline." in text and "no blitz games from the last 180 days" in text
    assert "Once this week" not in text and "training/mix" in text and "0 " not in text.replace("10 ", "").replace("180 ", "")


def test_a_single_position_is_not_for_every_day():
    assert "On one of the days, try your own position" in written([slip(1)], Focus("mistake", "hanging"))
    assert "Try one of your own positions" in written([slip(1), slip(2)], Focus("mistake", "hanging"))


def test_an_opening_move_is_counted_in_the_games_where_it_was_costly():
    counters = [FEN.replace("0 2", f"{n} {n + 3}") for n in range(8)]  # the same position, reached at different moves
    games = [opening_slip(n, fen=counters[n]) for n in range(5)] + [opening_slip(n, "Nf3", loss=0.0, fen=counters[n]) for n in (5, 6, 7)]
    text = section(written(games, Focus("opening", fen=counters[4], played="a4", better="Nf3")), "Your focus this week")
    assert "You reached this position in 8 games. In 5 of them you played a4" in text and "hint" not in text


def test_an_opening_position_is_seen_from_the_players_side():
    black = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1"
    start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    assert "?color=black)" in section(written([], Focus("opening", fen=black, played="f6", better="d5")), "Once this week")
    first = [opening_slip(n, "h4", "d4", fen=start) for n in range(3)]
    first = [facts(fact(**vars(g.moves[0]) | {"ply": 0, "move_number": 1}), number=n) for n, g in enumerate(first)]
    assert "Play d4 instead of h4 in [the starting position](" in written(first)


def test_a_position_repeated_at_another_move_number_is_the_same():
    same = [slip(n, loss=20.0 + n, fen=f"8/8/8/8/8/8/k7/K7 w - - {n} {n}") for n in range(1, 8)]
    answers = section(written(same), "Answers")
    assert "1. Kb7" in answers and "2." not in answers  # the costliest one is kept
    games = [opening_slip(n, loss=30.0, fen=FEN.replace("0 2", f"{n} {n + 3}")) for n in range(1, 4)]
    assert "## Answers" not in written(games, Focus("opening", fen=FEN, played="a4", better="Nf3"))
