import json
from datetime import date, timedelta

import pytest
from test_learning import after_ten, fact, facts, thrown

from gambit_ai.focus import Focus, Week, choose_focus, load_week, save_week, this_week
from gambit_ai.learning import EarlyResignations, FineOpenings, OpeningMove, SlowOpening, find_points
from gambit_ai.lines import Leak, find_leaks
from gambit_ai.patterns import find_chances, find_patterns, summarise

START = date(2026, 12, 31)
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
HANGING = Focus("mistake", "hanging")
OPENING = Focus("opening", fen=FEN, played="a4", better="Nf3")
WEEK = Week(HANGING, START, 1)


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
    leak = Leak("", FEN, True, 9, "a4", 5, 8.0, "Nf3")
    never = [EarlyResignations(50, 60, facts()), FineOpenings(40, 60, 9, 9, None), SlowOpening(30, None, None)]
    assert choose_focus([*never, OpeningMove(5, leak)], []) == OPENING
    assert choose_focus(never, []) is None


def test_without_such_a_point_the_costliest_cause_is_the_focus():
    games = [facts(fact("hanging", 30.0), fact("missed_break", 20.0), opponent=[fact("hanging")])] * 5
    assert choose(games) == HANGING
    assert choose(games[:4]) is None
    assert choose(after_ten(70.0, 10)) is None


def test_the_focus_stays_for_seven_days():
    other = Focus("wins")
    for days in range(7):
        assert this_week(WEEK, other, START + timedelta(days=days)) == WEEK
    after = START + timedelta(days=7)
    assert this_week(WEEK, other, after) == Week(other, after, 2)
    assert this_week(WEEK, HANGING, after) == Week(HANGING, after, 2)


def test_a_stored_focus_stays_even_if_nothing_would_be_chosen_now():
    assert this_week(WEEK, None, START) == WEEK
    assert this_week(WEEK, None, START + timedelta(days=7)) is None


def test_a_new_choice_can_be_asked_for():
    assert this_week(WEEK, Focus("wins"), START, new=True) == Week(Focus("wins"), START, 2)
    assert this_week(WEEK, None, START, new=True) is None


def test_the_first_week():
    assert this_week(None, HANGING, START) == WEEK
    assert this_week(None, None, START) is None


def test_a_start_in_the_future_is_not_trusted():
    assert this_week(WEEK, Focus("wins"), START - timedelta(days=1)).focus == Focus("wins")


def test_the_last_day():
    assert WEEK.last_day == date(2027, 1, 6)


@pytest.mark.parametrize("focus", [HANGING, Focus("wins", "missed_mate"), Focus("wins"), OPENING])
def test_a_week_is_stored_and_read_back(tmp_path, focus):
    path = tmp_path / "plans" / "alice.json"
    save_week(path, Week(focus, START, 3))
    assert load_week(path) == Week(focus, START, 3)
    assert [file.name for file in path.parent.iterdir()] == ["alice.json"]


def test_storing_nothing_forgets_the_focus(tmp_path):
    path = tmp_path / "alice.json"
    save_week(path, None)
    save_week(path, WEEK)
    save_week(path, None)
    assert load_week(path) is None and not path.exists()


def test_a_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "alice.json"
    save_week(path, WEEK)

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    with pytest.raises(OSError):
        save_week(path, Week(Focus("wins"), START, 2))
    assert load_week(path) == WEEK


GOOD = {"version": 1, "started": "2026-12-31", "number": 1, "focus": {"kind": "mistake", "cause": "hanging"}}


def opening(**fields):
    return {"focus": {"kind": "opening", "fen": FEN, "played": "a4", "better": "Nf3"} | fields}


@pytest.mark.parametrize("change", [
    {}, opening(),
])
def test_a_good_file_is_read(tmp_path, change):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps(GOOD | change))
    assert load_week(path)


@pytest.mark.parametrize("change", [
    {"version": 0}, {"version": None}, {"started": "soon"}, {"started": None}, {"started": 20261231},
    {"number": 0}, {"number": "1"}, {"number": True}, {"focus": None}, {"focus": "hanging"}, {"focus": {}},
    {"focus": {"kind": "mistake"}}, {"focus": {"kind": "mistake", "cause": "gone"}},
    {"focus": {"kind": "mistake", "cause": ["hanging"]}}, {"focus": {"kind": "wins", "cause": "gone"}},
    {"focus": {"kind": "sleep"}}, {"focus": {"kind": "mistake", "cause": "hanging", "more": 1}},
    opening(fen="nonsense"), opening(fen=None), opening(fen=5), opening(played="Qh8"), opening(better=""),
    opening(better=None),
])
def test_a_file_that_makes_no_sense_is_ignored(tmp_path, change):
    path = tmp_path / "alice.json"
    path.write_text(json.dumps(GOOD | change))
    assert load_week(path) is None


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 100_000])
def test_a_damaged_file_is_ignored(tmp_path, content):
    path = tmp_path / "alice.json"
    path.write_bytes(content)
    assert load_week(path) is None


def test_a_missing_or_unreadable_file_is_ignored(tmp_path):
    assert load_week(tmp_path / "alice.json") is None
    assert load_week(tmp_path) is None
