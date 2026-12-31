from dataclasses import replace
from functools import cache

import chess
import pytest

from gambit_ai import style
from gambit_ai.facts import GameFacts
from gambit_ai.openings import Opening
from gambit_ai.style import CASTLING, CHECKS, CLASSICAL, HYPERMODERN, PACE, ROMANTIC, TAKING, find_style
from test_report import fact, game, timestamp

TRADE = "r1bqkb1r/ppp2ppp/2n5/3p4/3Pn3/2N2N2/PPP2PPP/R1BQKB1R w KQkq - 0 14"  # Nxe4 dxe4 is an even trade
CHECK = "4k3/ppp2ppp/8/8/8/8/PPP2PPP/R5K1 w - - 0 14"  # Re1+ is a safe check


@pytest.fixture(autouse=True)
def only_look_once(monkeypatch):
    """The made-up games repeat two positions thousands of times."""
    monkeypatch.setattr(style, "_chances", cache(style._chances))


@cache
def turned(fen, san, white):
    """The same position and move, with the colours swapped for Black."""
    board = chess.Board(fen)
    move = board.parse_san(san)
    if not white:
        board = board.mirror()
        move = chess.Move(chess.square_mirror(move.from_square), chess.square_mirror(move.to_square))
    return board.fen(), board.san(move), move.uci()


def played(fen, san, white, best=None, **fields):
    position, move, uci = turned(fen, san, white)
    _, best, uci = turned(fen, best or san, white)
    defaults = dict(fen=position, played=move, best=best, best_uci=uci, lead=1.0, seconds_spent=None)
    return fact(**defaults | fields)


def side(white, took=0, checked=0, seconds=None, castled=None, **fields):
    """Ten chances to take and ten to give check, of which so many were used, in that order."""
    moves = [played(TRADE, "Nxe4" if n < took else "Be2", white, **fields) for n in range(10)]
    moves += [played(CHECK, "Re1+" if n < checked else "Rd1", white, **fields) for n in range(10)]
    if castled:
        moves.append(fact(played=castled, lead=50.0, seconds_spent=None))
    first = 20 if white else 23  # so far apart that no move answers another
    return [replace(m, ply=first + 6 * n, seconds_spent=seconds) for n, m in enumerate(moves)]


def games(count, mine, theirs, colours=(True, False)):
    made = []
    for number in range(count):
        white = colours[number % len(colours)]
        own = game(number, player_is_white=white, end_time=timestamp(1) + number)
        moves = [replace(m, game=own) for m in side(white, **mine)]
        made.append(GameFacts(own, moves, side(not white, **theirs), 50.0, False, Opening("Italian Game", None, 5)))
    return made


def leans(found):
    return {habit.key: habit.lean for habit in found.habits}


def test_a_hundred_games_are_needed():
    assert find_style(games(99, dict(took=2), dict(took=6))) is None
    assert find_style(games(100, dict(took=2), dict(took=6))) is not None


@pytest.mark.parametrize("mine, theirs, lean", [(2, 6, -1), (6, 2, 1), (4, 4, 0)])
def test_taking_and_checks_are_compared_with_the_opponents(mine, theirs, lean):
    found = find_style(games(100, dict(took=mine, checked=mine), dict(took=theirs, checked=theirs)))
    assert leans(found) == {TAKING: lean, CHECKS: lean}
    assert [(h.mine, h.theirs) for h in found.habits] == [(mine / 10, theirs / 10)] * 2


def test_a_small_difference_is_no_lean():
    many = games(100, dict(took=5), dict(took=6))
    assert leans(find_style(many))[TAKING] == -1  # exactly a fifth more
    fewer = [g if n % 4 else games(1, dict(took=6), dict(took=6))[0] for n, g in enumerate(many)]
    assert leans(find_style(fewer))[TAKING] == 0


def test_a_difference_that_luck_can_explain_is_no_lean():
    """The player takes 10 of 10 in one game and nothing in the next: the average says little."""
    wild = [
        games(4, dict(took=10 if n % 7 == 0 else 0), dict(took=10 if n % 5 == 0 else 0))[n % 4] for n in range(100)
    ]
    assert leans(find_style(wild))[TAKING] == 0


def test_a_habit_must_show_in_both_halves_of_the_games():
    early = games(50, dict(took=0), dict(took=9))
    late = [
        replace(g, game=replace(g.game, id=f"late {g.game.id}", end_time=timestamp(20)))
        for g in games(50, dict(took=4), dict(took=3))
    ]
    assert leans(find_style(early + late))[TAKING] == 0
    assert leans(find_style(late + early))[TAKING] == 0


@pytest.mark.parametrize("fields", [
    dict(loss=5.0), dict(lead=5.0), dict(lead=None), dict(win_before=24.0), dict(win_before=76.0),
])
def test_only_a_free_choice_counts(fields):
    assert find_style(games(100, dict(took=2, **fields), dict(took=6, **fields))).habits == []


def test_moves_of_a_named_opening_do_not_count():
    known = [replace(g, opening=Opening("Italian Game", None, 999)) for g in games(100, dict(took=2), dict(took=6))]
    assert find_style(known).habits == []


@pytest.mark.parametrize("move, habits", [("Nxe4", []), ("Bb5+", []), ("Be2", [TAKING, CHECKS])])
def test_an_answer_to_a_capture_or_a_check_is_no_free_choice(move, habits):
    answered = games(100, dict(took=2), dict(took=6))
    for g in answered:  # the opponent's moves now come right before the player's
        shift = -4 if g.game.player_is_white else 2
        g.opponent_moves[:] = [replace(m, ply=m.ply + shift, played=move) for m in g.opponent_moves]
    found = find_style(answered)
    assert [h.key for h in found.habits] == habits


def test_castling_to_the_queenside():
    mixed = games(50, dict(castled="O-O-O"), dict(castled="O-O")) + games(50, dict(castled="O-O"), dict(castled="O-O+"))
    [castling] = [h for h in find_style(mixed).habits if h.key == CASTLING]
    assert (castling.mine, castling.theirs) == (0.5, 0.0)


def test_pace_needs_clocks():
    found = find_style(games(100, dict(seconds=10.0), dict(seconds=20.0)))
    [pace] = [h for h in found.habits if h.key == PACE]
    assert (pace.mine, pace.theirs, pace.lean) == (10.0, 20.0, -1)
    assert PACE not in leans(find_style(games(100, {}, {})))
    assert PACE not in leans(find_style(games(100, dict(seconds=10.0), {})))


def test_one_very_long_think_counts_as_two_minutes():
    found = find_style(games(100, dict(seconds=900.0), dict(seconds=120.0)))
    assert leans(found)[PACE] == 0


@pytest.mark.parametrize("colour", [True, False])
def test_one_colour_alone_cannot_be_compared(colour):
    found = find_style(games(100, dict(took=2), dict(took=6), colours=(colour,)))
    assert found is not None and found.habits == [] and found.school is None and found.examples == []


def test_each_colour_counts_the_same():
    uneven = games(100, dict(took=2), dict(took=6), colours=(True, True, True, False))
    [taking] = [h for h in find_style(uneven).habits if h.key == TAKING]
    assert (taking.mine, taking.theirs) == pytest.approx((0.2, 0.6))


@pytest.mark.parametrize("mine, theirs, school", [
    (dict(took=2, checked=2), dict(took=6, checked=6), HYPERMODERN),
    (dict(took=6, checked=6), dict(took=2, checked=2), ROMANTIC),
    (dict(took=6, checked=2), dict(took=2, checked=6), CLASSICAL),
    (dict(took=2, checked=6), dict(took=6, checked=2), None),
    (dict(took=2, checked=4), dict(took=6, checked=4), None),
    (dict(took=4, checked=4), dict(took=4, checked=4), None),
])
def test_a_school_needs_two_clear_leans_that_fit(mine, theirs, school):
    assert find_style(games(100, mine, theirs)).school == school


def test_examples_of_leaving_things_alone():
    found = find_style(games(100, dict(took=2, checked=2), dict(took=6, checked=6)))
    trade, check = found.examples
    assert (trade.key, trade.other, trade.move.played) == (TAKING, "Nxe5", "Be7")  # the newest game is as Black
    assert (check.key, check.other, check.move.played) == (CHECKS, "Re8+", "Rd8")
    assert trade.move.game.end_time == timestamp(1) + 99


def test_examples_of_taking_and_checking_need_a_quiet_move_that_was_better():
    mine, theirs = dict(took=6, checked=6), dict(took=2, checked=2)
    assert find_style(games(100, mine, theirs)).examples == []  # the computer agreed with every move
    quiet = games(100, mine, theirs)
    for g in quiet:
        white = g.game.player_is_white
        better = {"Nx": turned(TRADE, "Be2", white), "Re": turned(CHECK, "Rd1", white)}
        g.moves[:] = [
            replace(m, best=better[m.played[:2]][1], best_uci=better[m.played[:2]][2], loss=1.0)
            if m.played[:2] in better else m
            for m in g.moves
        ]
    trade, check = find_style(quiet).examples
    assert (trade.move.played, trade.other) == ("Nxe5", "Be7")
    assert (check.move.played, check.other) == ("Re8+", "Rd8")


def test_the_order_of_the_games_makes_no_difference():
    made = games(100, dict(took=2, checked=2), dict(took=6, checked=6))
    assert find_style(made) == find_style(made[::-1])


def test_an_example_is_from_a_middlegame_if_there_is_one():
    made = games(100, dict(took=2), dict(took=6))
    for g in made[10:]:
        g.moves[:] = [replace(m, phase="opening") for m in g.moves]
    assert find_style(made).examples[0].move.game.end_time == timestamp(1) + 9
    for g in made:
        g.moves[:] = [replace(m, phase="opening") for m in g.moves]
    assert find_style(made).examples[0].move.game.end_time == timestamp(1) + 99


def test_no_example_is_no_problem():
    made = games(100, dict(took=2), dict(took=6))
    for g in made:  # the computer had another first choice each time
        g.moves[:] = [replace(m, best="Kf1") for m in g.moves]
    found = find_style(made)
    assert leans(found)[TAKING] == -1 and found.examples == []
