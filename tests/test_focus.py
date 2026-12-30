import json
import os
from datetime import date

import pytest
from test_learning import after_ten, fact, facts, thrown

from gambit_ai.focus import Change, Chosen, Focus, Learn, Replay, Week, choose_focus, load_week, save_week
from gambit_ai.learning import EarlyResignations, FineOpenings, OpeningMove, SlowOpening, find_points
from gambit_ai.lines import Leak, find_leaks
from gambit_ai.patterns import find_chances, find_patterns, summarise

START = date(2026, 12, 31)
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
HANGING = Focus("mistake", "hanging")
CHANGE = Change(FEN, "a4", "Nf3", "1. e4 e5")
OPENING = Focus("opening", change=CHANGE)
LESSON = Learn("Black", "Caro-Kann Defense", "Advance Variation")
WEEK = Week(HANGING, START, 1, history=(Chosen(HANGING, START),))


def choose(games):
    ranked, _ = find_patterns(games)
    return choose_focus(find_points(games, summarise(games), ranked, find_chances(games), find_leaks(games)), ranked)


def test_a_weak_spot_becomes_the_focus():
    # Missed pawn breaks cost more in total, but only leaving things hanging is a weak spot.
    games = [facts(fact("hanging"), fact("missed_break", 60.0), opponent=[fact("missed_break")])] * 20
    assert choose(games) == HANGING


def test_wins_given_away_become_the_focus_with_their_cause():
    assert choose([thrown(fact("hanging", 30.0))] * 5) == Focus("wins", "hanging")
    assert choose([thrown(fact("pawn"))] * 5) == Focus("wins", None)


def test_an_opening_move_becomes_the_focus():
    leak = Leak("1. e4 e5", FEN, True, 9, "a4", 5, 8.0, "Nf3")
    assert choose_focus([OpeningMove(5, leak)], []) == OPENING


def test_the_best_supported_point_that_can_be_trained_wins():
    leak = Leak("1. e4 e5", FEN, True, 9, "a4", 5, 8.0, "Nf3")
    never = [EarlyResignations(50, 60, facts()), FineOpenings(40, 60, 9, 9, None), SlowOpening(30, None, None)]
    assert choose_focus([*never, OpeningMove(5, leak)], []) == OPENING
    assert choose_focus(never, []) is None


def test_an_opening_move_needs_five_costly_games():
    ranked, _ = find_patterns([facts(fact("hanging"))] * 5)
    for costly, expected in ((4, HANGING), (5, OPENING)):
        leak = Leak("1. e4 e5", FEN, True, 9, "a4", costly, 20.0, "Nf3")
        assert choose_focus([OpeningMove(costly, leak)], ranked) == expected


def test_without_such_a_point_the_costliest_cause_is_the_focus():
    games = [facts(fact("hanging", 30.0), fact("missed_break", 20.0), opponent=[fact("hanging")])] * 5
    assert choose(games) == HANGING
    assert choose(games[:4]) is None
    assert choose(after_ten(70.0, 10)) is None


def test_the_last_day():
    assert WEEK.last_day == date(2027, 1, 6)


@pytest.mark.parametrize("focus", [HANGING, Focus("wins", "missed_mate"), Focus("wins"), OPENING])
@pytest.mark.parametrize("task", [None, CHANGE, LESSON, Replay("https://www.chess.com/game/live/1", True)])
def test_a_week_is_stored_and_read_back(tmp_path, focus, task):
    path = tmp_path / "plans" / "alice.json"
    history = (Chosen(Focus("wins"), date(2026, 12, 24)), Chosen(focus, START))
    week = Week(focus, START, 3, task, (("a", 4), ("b", 7)), (("c", 1), ("a", 4), ("b", 7)), history)
    save_week(path, week)
    assert load_week(path) == week
    assert [file.name for file in path.parent.iterdir()] == ["alice.json"]


def test_a_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "alice.json"
    save_week(path, WEEK)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(OSError):
        save_week(path, Week(Focus("wins"), START, 2))
    assert load_week(path) == WEEK
    assert [file.name for file in tmp_path.iterdir()] == ["alice.json"]


def test_two_runs_at_once_do_not_disturb_each_other(tmp_path, monkeypatch):
    path, replace = tmp_path / "alice.json", os.replace

    def interrupted(source, target):
        monkeypatch.setattr("os.replace", replace)
        save_week(path, Week(Focus("wins"), START, 2))  # the other run, while this one is about to finish
        replace(source, target)

    monkeypatch.setattr("os.replace", interrupted)
    save_week(path, WEEK)
    assert load_week(path) == WEEK


def test_a_file_from_before_the_history_keeps_its_week(tmp_path):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps({name: value for name, value in GOOD.items() if name != "history"} | {"version": 2}))
    places = (("a", 4),)
    assert load_week(path) == Week(HANGING, START, 1, None, places, places, (Chosen(HANGING, START),))


GOOD = {
    "version": 3, "history": [{"focus": {"kind": "mistake", "cause": "hanging"}, "started": "2026-12-31"}], "started": "2026-12-31", "number": 1, "task": None, "positions": [["a", 4]], "seen": [["a", 4]],
    "focus": {"kind": "mistake", "cause": "hanging", "change": None},
}
MOVE = {"fen": FEN, "played": "a4", "better": "Nf3", "moves": "1. e4 e5"}


def opening(**fields):
    return {"focus": {"kind": "opening", "cause": None, "change": MOVE | fields}}


def task(kind, **fields):
    return {"task": {"kind": kind} | fields}


@pytest.mark.parametrize("change", [
    {}, opening(), task("change", **MOVE), task("replay", game="a", lost=False),
    task("learn", colour="Black", family="Caro-Kann Defense", variation="Advance Variation"),
])
def test_a_good_file_is_read(tmp_path, change):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps(GOOD | change))
    assert load_week(path)


@pytest.mark.parametrize("change", [
    {"version": 1}, {"version": 4}, {"version": None}, {"started": "soon"}, {"started": None}, {"started": 20261231},
    {"number": 0}, {"number": "1"}, {"number": True}, {"focus": None}, {"focus": "hanging"}, {"focus": {}},
    {"focus": {"kind": "mistake"}}, {"focus": {"kind": "mistake", "cause": "gone"}},
    {"focus": {"kind": "mistake", "cause": ["hanging"]}}, {"focus": {"kind": "wins", "cause": "gone"}},
    {"focus": {"kind": "sleep"}}, {"focus": {"kind": "mistake", "cause": "hanging", "more": 1}},
    {"focus": {"kind": "opening"}},
    opening(fen="nonsense"), opening(fen=None), opening(fen=5), opening(played="Qh8"), opening(better=""),
    opening(better=None), opening(moves=None),
    {"positions": None}, {"positions": [["a"]]}, {"positions": [["a", "4"]]}, {"positions": [[1, 4]]}, {"seen": 5},
    {"seen": [4]}, task("sleep"), task("change", fen=FEN), task("change", **MOVE | {"played": "Qh8"}),
    task("replay", game=5, lost=True), task("replay", game="a", lost="yes"),
    task("learn", colour="Black", family="Caro-Kann Defense", variation="Gone"),
])
def test_a_file_that_makes_no_sense_is_ignored(tmp_path, change):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps(GOOD | change))
    assert load_week(path) is None


@pytest.mark.parametrize("bad", [
    5, None, {}, {"focus": {"kind": "sleep"}, "started": "2026-12-24"}, {"focus": {"kind": "wins"}, "started": "soon"},
    {"focus": {"kind": "mistake", "cause": "gone"}, "started": "2026-12-24"}, {"focus": {"kind": "wins"}},
])
def test_an_unknown_entry_does_not_cost_the_history(tmp_path, bad):
    path = tmp_path / "alice.json"
    earlier = {"focus": {"kind": "wins"}, "started": "2026-12-17"}
    path.write_text(json.dumps(GOOD | {"history": [earlier, bad, *GOOD["history"]]}))
    assert load_week(path).history == (Chosen(Focus("wins"), date(2026, 12, 17)), Chosen(HANGING, START))


@pytest.mark.parametrize("history", [None, 5, [], [5]])
def test_without_any_history_the_running_week_is_the_history(tmp_path, history):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps(GOOD | {"history": history}))
    assert load_week(path).history == (Chosen(HANGING, START),)


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 100_000])
def test_a_damaged_file_is_ignored(tmp_path, content):
    path = tmp_path / "alice.json"
    path.write_bytes(content)
    assert load_week(path) is None


def test_a_missing_or_unreadable_file_is_ignored(tmp_path):
    assert load_week(tmp_path / "alice.json") is None
    assert load_week(tmp_path) is None
