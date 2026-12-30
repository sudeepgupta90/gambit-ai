import re
from datetime import date, timedelta

import pytest
from test_learning import thrown
from test_paths import ADVANCE, plan as caro_game
from test_report import fact, facts

from gambit_ai.focus import Change, Chosen, Focus, Week
from gambit_ai.patterns import TITLES
from gambit_ai.plan import render_plan
from gambit_ai.tactics import Cause
from gambit_ai.week import find, start_week, this_week

START = date(2026, 12, 31)
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
# Puzzle themes that exist on Lichess.
OPENING = Focus("opening", change=Change(FEN, "a4", "Nf3", "1. e4 e5"))
LICHESS = {"mix", "advantage", "defensiveMove", "hangingPiece", "mate", "opening"}


def written(games, focus=None, number=1, notices=(), time_class="all"):
    found = find(games)
    before = Week(Focus("wins"), START, number - 1) if number > 1 else None
    week = start_week(found, focus, before, START) if focus else this_week(found, before, START, new=True)
    return shown(found, week, notices, time_class)


def shown(found, week, notices=(), time_class="all"):
    return render_plan(found, week, 180, list(notices), "Alice", time_class)


def section(text, heading):
    return text.split(f"## {heading}")[1].split("\n## ")[0]


def slip(number, key="hanging", loss=20.0, tactic=None, end_time=1, **overrides):
    """A game with one mistake of this kind, in a position of its own."""
    fields = dict(loss=loss, cause=Cause(key, tactic), fen=f"8/8/8/8/8/8/{number % 7 + 1}k/K7 w - - 0 {number}", best=f"Kb{number}")
    game = facts(number=number, player_result="resigned", end_time=end_time).game
    return facts(fact(**fields | overrides | {"game": game}), number=number, player_result="resigned", end_time=end_time)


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
    assert "this one cost you the most winning chances" in focus and "hint" not in focus and "%" not in focus


def test_the_costliest_mistake_is_explained_as_such_and_few_games_are_a_hint():
    games = [slip(n) for n in range(1, 6)] + [slip(n, "missed_break", 11.0) for n in range(6, 11)]
    focus = section(written(games), "Your focus this week")
    assert "You did this 5 times in 10 games. Your opponents did not do it at all." in focus
    assert "Of the 8 kinds of mistake that a plan can work on, this one cost you" in focus and "only 10 games" in focus
    # A focus kept from an earlier day may cost less by now.
    assert "cost you the most" not in section(written(games, Focus("mistake", "missed_break")), "Your focus this week")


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
    games = [opening_slip(n) for n in range(1, 6)]
    text = written(games)
    focus = section(text, "Your focus this week")
    assert "**Play Nf3 instead of a4 in " in focus and "You reached this position in 5 games" in focus
    assert "In 5 of them you played a4" in focus and "hint" not in focus
    assert "to go by" not in focus and "training/opening" in text
    assert "Repeat it until you know it" in section(text, "Once this week")
    assert "Take your time" in section(text, "In every game")


def test_an_opening_focus_without_games_shows_the_position_but_no_numbers():
    focus = OPENING
    for games in ([], [facts()], [opening_slip(n, better="Nc3") for n in range(1, 4)]):
        text = section(written(games, focus), "Your focus this week")
        assert "**Play Nf3 instead of a4 in [the position after 1. e4 e5](https://lichess.org/editor/rnbqkbnr" in text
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
    other = facts(number=2).game
    lost = [thrown(fact(ply=99, loss=30.0, cause=Cause("hanging"), best="Kb1", fen="8/8/8/8/8/8/k7/K7 w - - 0 1")),
            thrown(fact(ply=99, game=other, loss=50.0, cause=Cause("pawn"), best="Kb2", fen="8/8/8/8/8/k7/8/K7 w - - 0 1"))]
    won = facts(fact(ply=98, win_before=90.0, loss=60.0, best="Kb3", cause=Cause("hanging")))
    answers = section(written([*lost, won], Focus("wins", "hanging")), "Answers")
    assert "1. Kb1" in answers and "2. Kb2" in answers and "Kb3" not in answers


def test_positions_for_an_opening_come_from_the_first_moves_without_the_one_shown():
    games = [opening_slip(n, loss=12.0) for n in range(1, 4)]
    games += [opening_slip(4, "h4", "Nc3", 15.0, "8/8/8/8/8/8/k7/K7 w - - 0 4"), slip(5, best="Kb5", move_number=11)]
    games += [opening_slip(6, "h3", "Bf4", 9.0, "8/8/8/8/8/k7/8/K7 w - - 0 4")]
    answers = section(written(games, OPENING), "Answers")
    assert "1. Nc3 (you played h4)" in answers and "2." not in answers


def test_the_move_to_change_is_not_also_asked():
    games = [opening_slip(n, loss=30.0) for n in range(1, 4)]
    games = [facts(fact(**vars(g.moves[0]) | {"cause": Cause("hanging")}), number=n) for n, g in enumerate(games)]
    text = written(games, Focus("mistake", "hanging"))
    task = section(text, "Once this week")
    assert "play Nf3 instead of a4" in task and "That is only 3 games, so take it as a hint." in task
    assert "## Your own positions" not in text and "## Answers" not in text
    assert "## Every day, about 15 minutes" in text and "own positions" not in text


def answers_of(found, week):
    return re.findall(r"Kb\d+", section(shown(found, week), "Answers"))


def test_a_later_week_brings_the_costliest_positions_not_seen_yet():
    found = find([slip(n, loss=20.0 + n, fen=f"8/8/8/8/8/8/8/K6k w - {n} 0 1") for n in range(1, 8)])
    first = start_week(found, Focus("mistake", "hanging"), None, START)
    assert answers_of(found, first) == ["Kb7", "Kb6", "Kb5", "Kb4", "Kb3"]
    more = find([*found.games, slip(8, loss=60.0, fen="8/8/8/8/8/8/8/K6k w - 8 0 1")])
    second = start_week(more, Focus("mistake", "hanging"), first, START)
    assert answers_of(more, second) == ["Kb8", "Kb2", "Kb1"]
    third = start_week(more, Focus("mistake", "hanging"), second, START)  # all are used, so start again
    assert answers_of(more, third) == ["Kb8", "Kb7", "Kb6", "Kb5", "Kb4"]
    fourth = start_week(more, Focus("mistake", "hanging"), third, START)
    assert answers_of(more, fourth) == ["Kb3", "Kb2", "Kb1"]


def test_positions_are_remembered_whatever_the_focus():
    games = [slip(n, loss=20.0 + n, move_number=9) for n in range(1, 8)]
    found = find(games)
    first = start_week(found, Focus("mistake", "hanging"), None, START)
    second = start_week(found, OPENING, first, START)
    assert answers_of(found, second) == ["Kb2", "Kb1"]
    # The same position in another game was seen as well.
    twin = find([*games, slip(9, loss=90.0, move_number=9, fen=games[6].moves[0].fen)])
    assert answers_of(twin, start_week(twin, OPENING, first, START)) == ["Kb2", "Kb1"]


def test_starting_again_with_one_focus_does_not_forget_the_others():
    found = find([slip(1), slip(2, "missed_break")])
    week = None
    for key in ("hanging", "missed_break", "hanging"):
        week = start_week(found, Focus("mistake", key), week, START)
    assert len(week.seen) == 2


def test_nothing_but_the_numbers_changes_during_the_week():
    old = [slip(n, loss=20.0 + n, end_time=n) for n in range(1, 41)]
    old += [opening_slip(n, end_time=n) for n in range(41, 44)]
    new = [slip(n, loss=70.0, fen=f"8/8/8/8/8/8/8/K6k w - {n} 0 1", end_time=n) for n in range(50, 60)]
    new += [opening_slip(n, "h4", "Nc3", 60.0, "8/8/8/8/8/8/k7/K7 w - - 0 4", end_time=n) for n in range(60, 66)]
    found, more = find(old), find(old + new)
    week = this_week(found, None, START)
    assert this_week(more, week, START + timedelta(days=4)) == week
    before, after = (re.sub(r"\d+ (games|times)", "", shown(f, week)) for f in (found, more))
    assert before == after


def test_a_position_that_is_not_loaded_any_more_is_left_out():
    found = find([slip(n, loss=20.0 + n) for n in range(1, 8)])
    week = start_week(found, Focus("mistake", "hanging"), None, START)
    fewer = find([g for g in found.games if g.game.id[-1] in "1267"])
    assert answers_of(fewer, week) == ["Kb7", "Kb6"]


def test_a_task_outlives_its_games():
    games = [opening_slip(n) for n in range(1, 4)]
    week = start_week(find(games), Focus("wins"), None, START)
    task = section(shown(find([]), week), "Once this week")
    assert "In [the position after " in task and "play Nf3 instead of a4" in task and "You reached" not in task
    week = start_week(find([facts(number=7, player_result="resigned")]), Focus("wins"), None, START)
    assert "live/7`" in section(shown(find([]), week), "Once this week")


@pytest.mark.parametrize("kept, lead, is_shown", [
    (79.0, 5.0, True), (80.0, 50.0, False), (50.0, 4.9, False), (50.0, None, False), (50.0, 100.0, True),
])
def test_only_positions_with_a_clear_answer_are_shown(kept, lead, is_shown):
    games = [slip(1, win_before=99.0, loss=99.0 - kept, lead=lead)]
    for focus in (Focus("mistake", "hanging"), Focus("wins", "hanging"), OPENING):
        early = [slip(1, win_before=99.0, loss=99.0 - kept, lead=lead, move_number=5)]
        assert ("## Answers" in written(early if focus == OPENING else games, focus)) == is_shown


def test_an_unclear_position_does_not_hide_a_clear_one_of_the_same_game():
    unclear = fact(loss=60.0, cause=Cause("hanging"), best="Kb1", lead=1.0, ply=2)
    clear = fact(loss=30.0, cause=Cause("hanging"), best="Kb2", fen="8/8/8/8/8/8/k7/K7 w - - 0 1", ply=4)
    assert "1. Kb2" in section(written([facts(unclear, clear)], Focus("mistake", "hanging")), "Answers")


def test_the_focus_stays_for_seven_days():
    found = find([slip(n) for n in range(1, 6)])
    wins = Week(Focus("wins"), START, 1)
    for days in range(7):
        assert this_week(found, wins, START + timedelta(days=days)) is wins
    after = this_week(found, wins, START + timedelta(days=7))
    assert (after.focus, after.started, after.number) == (Focus("mistake", "hanging"), START + timedelta(days=7), 2)
    # A start in the future means that a clock was wrong.
    assert this_week(found, wins, START - timedelta(days=1)).number == 2


def test_a_new_choice_can_be_asked_for():
    found = find([slip(n) for n in range(1, 6)])
    wins = Week(Focus("wins"), START, 1)
    assert this_week(found, wins, START, new=True).focus == Focus("mistake", "hanging")
    # With nothing to choose, the running week goes on.
    assert this_week(find([]), wins, START, new=True) is wins
    assert this_week(find([]), wins, START + timedelta(days=7)).focus is None


def test_the_opening_task_changes_every_week():
    other = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    games = [opening_slip(n, loss=9.0) for n in range(1, 4)] + [opening_slip(n, "h4", "d4", 7.0, other) for n in range(4, 7)]
    focus = Focus("mistake", "hanging")
    tasks = [section(written(games, focus, number), "Once this week") for number in (1, 2, 3)]
    assert "play Nf3 instead of a4" in tasks[0] and "play d4 instead of h4" in tasks[1] and tasks[2] == tasks[0]
    # The focus itself is a move to change, so that is the task in any week.
    focus = OPENING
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
    assert "Replay a game you lost" in task and "`gambit game https://www.chess.com/game/live/2`" in task
    task = section(written(games[3:]), "Once this week")
    assert "lost" not in task and "live/4`" in task
    draw = facts(number=5, player_result="agreed", end_time=5000)
    assert "live/2`" in section(written([*games, draw]), "Once this week")
    assert "lost" not in section(written([games[3], draw]), "Once this week")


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
    text = section(written(games, Focus("opening", change=Change(counters[4], "a4", "Nf3", "1. e4 e5"))), "Your focus this week")
    assert "You reached this position in 8 games. In 5 of them you played a4" in text and "hint" not in text


def test_an_opening_position_is_seen_from_the_players_side():
    black = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1"
    start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    assert "?color=black)" in section(written([], Focus("opening", change=Change(black, "f6", "d5", "1. d4"))), "Once this week")
    first = [opening_slip(n, "h4", "d4", fen=start) for n in range(3)]
    first = [facts(fact(**vars(g.moves[0]) | {"ply": 0, "move_number": 1}), number=n) for n, g in enumerate(first)]
    assert "In [the starting position](" in section(written(first), "Once this week")


def test_a_position_repeated_at_another_move_number_is_the_same():
    same = [slip(n, loss=20.0 + n, fen=f"8/8/8/8/8/8/k7/K7 w - - {n} {n}") for n in range(1, 8)]
    answers = section(written(same), "Answers")
    assert "1. Kb7" in answers and "2." not in answers  # the costliest one is kept
    games = [opening_slip(n, loss=30.0, fen=FEN.replace("0 2", f"{n} {n + 3}")) for n in range(1, 4)]
    assert "## Answers" not in written(games, OPENING)


def test_the_reader_knows_that_the_answers_are_the_computers():
    text = written([slip(n) for n in range(1, 6)])
    question = section(text, "Your own positions")
    assert "Your move here left something your opponent could take. Find a better one." in question
    assert "The answers, at the end, are the computer's moves." in question
    assert "Sometimes another move is good too." in section(text, "Answers")


def test_puzzles_from_the_other_side_are_explained():
    for key, reason in (("hanging", "see what your opponent can take from you"), ("allowed_mate", "see one coming")):
        for kind in ("mistake", "wins"):
            assert reason in section(written([slip(1, key)], Focus(kind, key)), "Every day")
    assert "coming" not in written([slip(1, "missed_mate")], Focus("mistake", "missed_mate"))


def test_the_general_plan_asks_for_the_costliest_missed_wins():
    games = [slip(1, "missed_mate", 20.0), slip(2, "hanging", 60.0), slip(3, "missed_material", 40.0), slip(4, "missed_tactic", 30.0)]
    answers = section(written(games), "Answers")
    assert re.findall(r"Kb\d", answers) == ["Kb3", "Kb4", "Kb1"]


def test_the_same_move_in_another_position_does_not_count():
    elsewhere = [opening_slip(n, fen="8/8/8/8/8/8/k7/K7 w - - 0 4") for n in range(1, 7)]
    assert "You reached" not in written(elsewhere, OPENING)


def test_each_week_adds_its_focus_to_the_history():
    found = find([slip(n) for n in range(5)])
    first = start_week(found, Focus("wins"), None, START)
    assert first.history == (Chosen(Focus("wins"), START),)
    second = start_week(found, OPENING, first, START + timedelta(days=9))
    assert second.history == (*first.history, Chosen(OPENING, START + timedelta(days=9)))


def test_a_focus_replaced_on_its_first_day_is_not_history():
    found = find([slip(n) for n in range(5)])
    first = start_week(found, Focus("wins"), None, START)
    second = start_week(found, OPENING, first, START + timedelta(days=2))
    third = start_week(found, Focus("mistake", "hanging"), second, START + timedelta(days=2))
    assert third.history == (*first.history, Chosen(Focus("mistake", "hanging"), START + timedelta(days=2)))


def test_a_general_plan_is_not_history():
    first = start_week(find([]), Focus("wins"), None, START)
    assert start_week(find([]), None, first, START + timedelta(days=9)).history == first.history
