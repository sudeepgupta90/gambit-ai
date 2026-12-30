import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.learning import (
    EarlyResignations,
    FineOpenings,
    OpeningMove,
    SlowOpening,
    WeakSpot,
    WinsGivenAway,
    beyond_luck,
    find_points,
)
from gambit_ai.lines import find_leaks
from gambit_ai.openings import Opening
from gambit_ai.patterns import find_chances, find_patterns, summarise
from gambit_ai.tactics import Cause


def game(number=1, result="win", white=True):
    return Game(
        id=f"https://www.chess.com/game/live/{number}", end_time=1, time_class="rapid", time_control="600",
        player_is_white=white, player_rating=1000, opponent_rating=1000, player_result=result, opening="x", pgn="",
    )


def fact(cause=None, loss=0.0, **overrides):
    fields = dict(
        game=game(), ply=27, move_number=14, played="Qd2", best="d5", best_uci="d4d5", win_before=50.0,
        loss=loss or (20.0 if cause else 0.0), cp_loss=0, phase="middlegame", seconds_spent=None,
        cause=Cause(cause) if cause else None, chance=None, mate_kept=False, fen="8/8/8/8/8/8/8/8 w - - 0 14",
    )
    return MoveFact(**fields | overrides)


def facts(
    *moves, opponent=(), result="win", white=True, family="Italian Game", final=50.0, players_turn=False, number=1
):
    played = game(number, result, white)
    return GameFacts(played, list(moves), list(opponent), final, players_turn, Opening(family, None, 5))


def points(games, kind):
    ranked, _ = find_patterns(games)
    found = find_points(games, summarise(games), ranked, find_chances(games), find_leaks(games))
    return [point for point in found if isinstance(point, kind)]


def test_the_sign_test():
    assert beyond_luck(7, 0) and not beyond_luck(6, 0)  # 1 in 128 and 1 in 64
    assert beyond_luck(15, 4) and not beyond_luck(14, 5)
    assert not beyond_luck(0, 0) and not beyond_luck(0, 20)


def test_a_weak_spot_is_a_mistake_made_more_often_than_the_opponents_make_it():
    games = [facts(fact("hanging"))] * 20 + [facts(opponent=[fact("hanging")])] * 5
    [spot] = points(games, WeakSpot)
    assert (spot.pattern.key, spot.pattern.occurrences, spot.pattern.opponents, spot.games) == ("hanging", 20, 5, 20)
    assert spot.chances is None
    assert points(games + [facts(opponent=[fact("hanging")])] * 7, WeakSpot) == []  # 20 games against 12


def test_a_weak_spot_needs_twenty_cases():
    assert points([facts(fact("hanging"))] * 19, WeakSpot) == []


def test_many_mistakes_in_a_few_games_are_not_a_weak_spot():
    assert points([facts(*[fact("hanging")] * 10)] * 3, WeakSpot) == []


def test_the_weak_spot_with_the_widest_margin_is_chosen():
    games = [facts(fact("hanging"), fact("missed_break"))] * 25 + [facts(fact("missed_break"))] * 5
    [spot] = points(games, WeakSpot)
    assert spot.pattern.key == "missed_break"


def test_missing_more_because_of_more_chances_is_not_a_weak_spot():
    missed, found = fact("missed_tactic", chance="fork"), fact(chance="fork")
    # Opponents miss 5 of 25. The player misses 25, first of 50 and then of 125.
    theirs = [facts(opponent=[missed])] * 5 + [facts(opponent=[found])] * 20
    [spot] = points([facts(missed)] * 25 + [facts(found)] * 25 + theirs, WeakSpot)
    assert (spot.chances.found, spot.chances.total) == (25, 50)
    assert (spot.chances.opponents_found, spot.chances.opponents_total) == (20, 25)
    assert points([facts(missed)] * 25 + [facts(found)] * 100 + theirs, WeakSpot) == []
    # With hardly any chances for the opponents, there is nothing to compare with.
    assert points([facts(missed)] * 25 + [facts(found)] * 25 + theirs[:10], WeakSpot) == []


def test_hanging_pieces_and_mates_are_not_counted_as_chances_for_a_tactic():
    missed = fact("missed_tactic", chance="other tactic")
    other = [facts(fact(chance=kind), opponent=[fact(chance=kind)]) for kind in ("hanging piece", "mate in 1")] * 20
    theirs = [facts(opponent=[fact(chance="fork")])] * 20
    [spot] = points([facts(missed)] * 25 + other + theirs, WeakSpot)
    assert (spot.chances.total, spot.chances.opponents_total) == (25, 20)


def thrown(*moves, win_before=85.0):
    return facts(fact(win_before=90.0, cause="missed_mate", loss=95.0), fact(win_before=win_before), *moves, result="resigned")


def test_wins_given_away_name_the_costliest_mistake_since_the_last_winning_position():
    worst = fact("hanging", 50.0, win_before=75.0)
    games = [thrown(fact("missed_tactic", 30.0, win_before=70.0), worst)] * 5
    games += [facts(fact(win_before=90.0))] * 5
    [point] = points(games, WinsGivenAway)
    assert (point.reached, point.games, point.cause, point.cause_games) == (10, 5, "hanging", 5)
    assert point.example == worst


def test_wins_given_away_compare_with_the_opponents():
    games = [thrown()] * 5
    games += [facts(opponent=[fact(win_before=80.0)], result="resigned")] * 2 + [facts(opponent=[fact(win_before=80.0)])]
    games += [facts(result="win", final=20.0), facts(final=20.0, players_turn=True)]
    [point] = points(games, WinsGivenAway)
    assert (point.opponents_reached, point.opponents_not_won) == (4, 2)


def test_wins_given_away_without_a_named_or_repeated_cause():
    [point] = points([thrown(fact("pawn"))] * 4 + [thrown(fact("hanging", 30.0))], WinsGivenAway)
    assert (point.cause, point.cause_games, point.example.loss) == (None, 0, 30.0)
    [point] = points([thrown()] * 5, WinsGivenAway)
    assert point.example is None


def test_wins_given_away_need_five_games_and_one_in_ten():
    assert points([thrown()] * 4, WinsGivenAway) == []
    assert points([thrown()] * 5 + [facts(fact(win_before=90.0))] * 45, WinsGivenAway) != []
    assert points([thrown()] * 5 + [facts(fact(win_before=90.0))] * 46, WinsGivenAway) == []


def test_early_resignations_need_five_games_and_one_in_ten():
    early, late = facts(result="resigned", final=60.0), facts(result="resigned", final=5.0)
    [point] = points([early] * 5 + [late] * 45, EarlyResignations)
    assert (point.games, point.resigned, point.example) == (5, 50, early)
    assert points([early] * 5 + [late] * 46, EarlyResignations) == []
    assert points([early] * 4, EarlyResignations) == []


def after_ten(win_before, count, **overrides):
    return [facts(fact(move_number=11, win_before=win_before), **overrides) for _ in range(count)]


def test_an_opening_that_scores_less_than_the_others_when_ahead():
    slip = fact(loss=40.0)
    caro = dict(family="Caro-Kann Defense", white=False)
    games = after_ten(70.0, 30) + after_ten(70.0, 5, **caro)
    games += [facts(fact(move_number=11, win_before=70.0), slip, result="resigned", **caro)] * 15
    [point] = points(games, SlowOpening)
    assert (point.row.name, point.games, point.example) == ("Caro-Kann Defense", 20, slip)
    assert points(games, FineOpenings) == []


def test_a_slow_opening_needs_ten_games_ahead_on_both_sides():
    caro = dict(family="Caro-Kann Defense", white=False, result="resigned")
    assert points(after_ten(70.0, 30) + after_ten(70.0, 9, **caro) + after_ten(50.0, 9, **caro), SlowOpening) == []
    assert points(after_ten(70.0, 9) + after_ten(70.0, 20, **caro), SlowOpening) == []


def test_the_slowest_of_several_openings_must_stand_out_clearly():
    # 41% against 63% is beyond luck for one opening, but not for the worst of all of them.
    caro = dict(family="Caro-Kann Defense", white=False)
    games = after_ten(70.0, 12, **caro) + after_ten(70.0, 17, **caro, result="resigned")
    games += after_ten(70.0, 87) + after_ten(70.0, 51, result="resigned")
    assert points(games, SlowOpening) == []


def test_openings_are_fine_when_the_player_mostly_comes_out_ahead():
    slip = fact(loss=40.0)
    lost = [facts(fact(move_number=11, win_before=70.0), slip, result="resigned")] * 5
    [point] = points(after_ten(70.0, 10) + lost + after_ten(50.0, 9) + after_ten(30.0, 4), FineOpenings)
    assert (point.ahead, point.level, point.behind, point.games, point.example) == (15, 9, 4, 5, slip)
    assert points(after_ten(70.0, 9) + lost + after_ten(30.0, 5), FineOpenings) == []  # 14 against 5
    assert points(after_ten(70.0, 20) + lost[:4], FineOpenings) == []  # nothing much lost later


def test_the_costliest_opening_move_to_change():
    slip = fact(loss=8.0, ply=0, move_number=1, best="e4", played="a4")
    [point] = points([facts(slip, number=n) for n in range(3)], OpeningMove)
    assert (point.games, point.leak.played, point.leak.better) == (3, "a4", "e4")


def test_points_resting_on_the_most_games_come_first():
    games = [thrown()] * 6 + [facts(result="resigned", final=60.0)] * 8
    found = find_points(games, summarise(games), [], [], [])
    assert [(type(point), point.games) for point in found] == [(EarlyResignations, 14), (WinsGivenAway, 6)]


@pytest.mark.parametrize("games", [[], [facts()]])
def test_no_points_without_evidence(games):
    assert points(games, object) == []
