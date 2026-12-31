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


def prefer(made, trade, check):
    """Let the computer slightly prefer other moves to the quiet or the forcing ones that the player chose."""
    for g in made:
        white = g.game.player_is_white
        better = {turned(TRADE, a, white)[1]: turned(TRADE, b, white) for a, b in [trade]}
        better |= {turned(CHECK, a, white)[1]: turned(CHECK, b, white) for a, b in [check]}
        g.moves[:] = [
            replace(m, best=better[m.played][1], best_uci=better[m.played][2], loss=1.0) if m.played in better else m
            for m in g.moves
        ]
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
    made = games(100, dict(took=2, checked=2), dict(took=6, checked=6))
    assert find_style(made).examples == []  # the quiet moves were the computer's choice, so nothing was left out
    trade, check = find_style(prefer(made, ("Be2", "Nxe4"), ("Rd1", "Re1+"))).examples
    assert (trade.key, trade.other, trade.move.played) == (TAKING, "Nxe5", "Be7")  # the newest game is as Black
    assert (check.key, check.other, check.move.played) == (CHECKS, "Re8+", "Rd8")
    assert trade.move.game.end_time == timestamp(1) + 99


@pytest.mark.parametrize("fen, best, played, left", [
    (TRADE, "Nxe4", "Be2", "Nxe4"),
    (TRADE, "Nxe4", "Bb5", "Nxe4"),
    (TRADE, "Nxe4", "Nxd5", None),  # not a quiet move
    (TRADE, "Be2", "Bd3", None),  # the computer did not want to trade
    ("4k3/8/8/3n4/8/2N5/8/4K3 w - - 0 14", "Nxd5", "Kd2", None),  # nothing takes back: that wins a knight
    ("4k3/8/4p3/3r4/8/2N5/8/4K3 w - - 0 14", "Nxd5", "Kd2", None),  # a knight for a rook
    ("4k3/8/4p3/3p4/4P3/8/8/4K3 w - - 0 14", "exd5", "Kd2", None),  # only pawns
])
def test_which_trades_were_left_out(fen, best, played, left):
    assert style._trade_left(fact(fen=fen, best=best, played=played)) == left


@pytest.mark.parametrize("fen, best, played, left", [
    (CHECK, "Re1+", "Rd1", "Re1+"),
    (CHECK, "Rd1", "Rb1", None),
    ("4k3/ppp2ppp/8/8/8/8/PPP2PPP/R5K1 w - - 0 14", "Re1+", "Ra1+", None),  # not a quiet move
    ("4k3/8/8/8/4p3/8/8/4RK2 w - - 0 14", "Rxe4+", "Kf2", None),  # that is a capture too
])
def test_which_checks_were_left_out(fen, best, played, left):
    assert style._check_left(fact(fen=fen, best=best, played=played)) == left


@pytest.mark.parametrize("fen, san, net", [
    (TRADE, "Nxe4", 0),
    (TRADE, "Nxd5", -2),  # a knight for a pawn
    ("4k3/8/2p5/3p4/8/8/3R4/4K3 w - - 0 14", "Rxd5", -4),
    ("4k3/8/2p5/3p4/8/8/8/3RK3 w - - 0 14", "Rxd5", -4),
    ("4k3/8/8/3p4/8/8/8/3RK3 w - - 0 14", "Rxd5", 1),
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 14", "exd6", 1),
    ("3rk3/8/8/3p4/8/8/3R4/3RK3 w - - 0 14", "Rxd5", 1),  # two attackers and one guard
    (CHECK, "Re1+", 0),
    ("4k3/8/8/8/8/3n4/8/R5K1 w - - 0 14", "Re1+", -5),
])
def test_what_an_exchange_on_one_square_wins(fen, san, net):
    board = chess.Board(fen)
    assert style._net(board, board.parse_san(san)) == net


@pytest.mark.parametrize("fen, chances", [
    (TRADE, (True, False)),
    (CHECK, (False, True)),
    ("4k3/8/2p5/3p4/8/8/3R4/4K3 w - - 0 14", (False, True)),  # Rxd5 loses the rook, Re2+ is safe
    ("4k3/8/8/8/8/3n4/8/R5K1 w - - 0 14", (False, True)),  # Ra8+ is safe, Re1+ is not
    ("4k3/2n5/8/8/8/3n4/8/R5K1 w - - 0 14", (False, False)),  # both checks lose the rook
])
def test_a_chance_must_not_lose_material(fen, chances):
    assert style._chances(fen) == chances


def test_examples_of_taking_and_checking_need_a_quiet_move_that_was_better():
    made = games(100, dict(took=6, checked=6), dict(took=2, checked=2))
    assert find_style(made).examples == []  # the computer agreed with every move
    trade, check = find_style(prefer(made, ("Nxe4", "Be2"), ("Re1+", "Rd1"))).examples
    assert (trade.move.played, trade.other) == ("Nxe5", "Be7")
    assert (check.move.played, check.other) == ("Re8+", "Rd8")


@pytest.mark.parametrize("fields", [dict(loss=5.0), dict(lead=5.0)])
def test_examples_are_free_choices(fields):
    made = prefer(games(100, dict(took=2), dict(took=6)), ("Be2", "Nxe4"), ("Rd1", "Re1+"))
    newest = made[-1]
    newest.moves[:] = [replace(m, **fields) for m in newest.moves]
    assert find_style(made).examples[0].move.game.end_time == timestamp(1) + 98


def by_colour(count, white, black):
    """Games in which the player and the opponents take so often with White, and so often with Black."""
    made = []
    for number, g in enumerate(games(count, {}, {})):
        mine, theirs = (white[0], black[1]) if g.game.player_is_white else (black[0], white[1])
        made.append(games(number % 2 + 1, dict(took=mine), dict(took=theirs))[number % 2])
        made[-1] = replace(made[-1], game=g.game, moves=[replace(m, game=g.game) for m in made[-1].moves])
    return made


def test_a_habit_must_show_with_both_colours():
    [taking] = [h for h in find_style(by_colour(100, (1, 7), (6, 5))).habits if h.key == TAKING]
    assert taking.lean == 0
    assert taking.colours == (pytest.approx((0.1, 0.7)), pytest.approx((0.6, 0.5)))
    [taking] = [h for h in find_style(by_colour(100, (1, 7), (4, 5))).habits if h.key == TAKING]
    assert (taking.lean, taking.colours) == (-1, None)
    [taking] = [h for h in find_style(by_colour(100, (4, 4), (4, 4))).habits if h.key == TAKING]
    assert (taking.lean, taking.colours) == (0, None)


def test_a_tiny_difference_in_one_half_is_not_enough():
    early = games(100, dict(took=1), dict(took=7))
    swings = [games(2, dict(took=n), dict(took=n))[i] for n in (1, 7) * 25 for i in (0, 1)]  # so luck has a part
    late = games(1, dict(took=0), dict(took=1)) + swings[1:]
    late = [replace(g, game=replace(g.game, id=f"late {n}", end_time=timestamp(20) + n)) for n, g in enumerate(late)]
    assert leans(find_style(early + late))[TAKING] == 0


@pytest.mark.parametrize("late, only_early", [((4, 4), True), ((1, 1), False), ((0, 7), True)])
def test_whether_a_habit_lasts_after_the_first_ten_moves(late, only_early):
    made = games(100, dict(took=1), dict(took=4))
    for g in made:
        g.moves[:] = [replace(m, move_number=8) for m in g.moves]
        g.opponent_moves[:] = [replace(m, move_number=8) for m in g.opponent_moves]
    after = [games(4, dict(took=late[n // 2 % 2]), dict(took=4))[n % 4] for n in range(100)]
    for g, more in zip(made, after, strict=True):
        g.moves[len(g.moves):] = [replace(m, ply=m.ply + 300, move_number=20, game=g.game) for m in more.moves]
        g.opponent_moves[len(g.opponent_moves):] = [replace(m, ply=m.ply + 300, move_number=20) for m in more.opponent_moves]
    [taking] = [h for h in find_style(made).habits if h.key == TAKING]
    assert (taking.lean, taking.only_early) == (-1, only_early)


def test_the_error_of_a_comparison():
    """Each of the four cells has 0 and 4 of 10: average 0.2, variance 8 / 20 ** 2."""
    made = games(4, {}, {}, colours=(True, True, False, False))
    counts = [({TAKING: (n, 10)}, {TAKING: (n, 10)}) for n in (0, 4, 0, 4)]
    assert style._compare(TAKING, made, counts, 20) == pytest.approx((0.2, 0.2, (4 * 8 / 400 / 4) ** 0.5))
    assert style._compare(TAKING, made, counts, 21) is None
    assert style._compare(TAKING, made, counts, 20, (True,)) == pytest.approx((0.2, 0.2, (2 * 8 / 400) ** 0.5))


@pytest.mark.parametrize("error, lean", [(0.0666, -1), (0.0667, 0)])
def test_three_standard_errors_make_a_lean(monkeypatch, error, lean):
    monkeypatch.setattr(style, "_compare", lambda *args: (0.2, 0.4, error))
    assert set(leans(find_style(games(100, {}, {}))).values()) == {lean}


@pytest.mark.parametrize("castled, shown", [(20, True), (19, False)])
def test_twenty_cases_are_needed_for_each_side_and_colour(castled, shown):
    made = games(100, {}, {})
    left = {True: castled, False: 50}
    for g in made:
        white = g.game.player_is_white
        if left[white]:
            left[white] -= 1
            g.moves.append(fact(played="O-O", game=g.game, ply=900, lead=50.0, seconds_spent=None))
        g.opponent_moves.append(fact(played="O-O", ply=901, lead=50.0, seconds_spent=None))
    assert (CASTLING in leans(find_style(made))) == shown


def test_mate_is_a_check_and_queenside_castling_can_give_one():
    assert style._checks("Qh7#") and style._checks("O-O-O+") and not style._checks("Qh7")
    given = games(100, dict(castled="O-O-O+"), dict(castled="O-O"))
    [castling] = [h for h in find_style(given).habits if h.key == CASTLING]
    assert (castling.mine, castling.lean) == (1.0, 1)


def test_the_order_of_the_games_makes_no_difference():
    made = games(100, dict(took=2, checked=2), dict(took=6, checked=6))
    assert find_style(made) == find_style(made[::-1])


def test_an_example_is_from_a_middlegame_if_there_is_one():
    made = prefer(games(100, dict(took=2), dict(took=6)), ("Be2", "Nxe4"), ("Rd1", "Re1+"))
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
