import pytest

from gambit_ai.openings import Opening
from gambit_ai.tactics import Cause
from gambit_ai.themes import find_themes
from test_report import fact, facts, game

KINGS = "4k3/8/8/8/8/8/3PP3/4K3 w - - 0 40"


def mistake(key, tactic=None, number=1, **fields):
    return fact(**{"game": game(number), "loss": 12.0, "cause": Cause(key, tactic)} | fields)


def in_games(count, key, tactic=None, opening=None, first=1, **fields):
    """One such mistake in each of `count` games."""
    made = [facts(mistake(key, tactic, n, **fields), number=n) for n in range(first, first + count)]
    if opening:
        made = [type(g)(g.game, g.moves, g.opponent_moves, g.final_win_chance, False, opening) for g in made]
    return made


def names(games):
    return [theme.name for theme in find_themes(games)]


@pytest.mark.parametrize("key, tactic, name", [
    ("missed_tactic", "fork", "Forks"),
    ("allowed_tactic", "trapped piece", "Trapped pieces"),
    ("hanging", None, "Loose pieces"),
    ("missed_material", None, "Loose pieces"),
    ("missed_mate", None, "Checkmate patterns"),
    ("allowed_mate", None, "Checkmate patterns"),
    ("missed_break", None, "Pawn breaks"),
])
def test_a_mistake_belongs_to_a_theme(key, tactic, name):
    assert names(in_games(10, key, tactic)) == [name]


@pytest.mark.parametrize("fields, name", [
    (dict(best="d4", played="Kf2", phase="middlegame"), "Centre pawn pushes"),
    (dict(best="Kf2", played="d3", phase="endgame"), "King play in the endgame"),
    (dict(best="d4", played="Kf2", phase="endgame"), "King play in the endgame"),
])
def test_a_quiet_mistake_is_named_by_the_moves(fields, name):
    assert names(in_games(10, "no_material", fen=KINGS, **fields)) == [name]


def test_a_king_move_before_the_endgame_or_a_push_in_it_is_no_theme():
    assert names(in_games(10, "no_material", fen=KINGS, best="Kf2", played="d3", phase="middlegame")) == []
    assert names(in_games(10, "pawn", fen=KINGS, best="d4", played="e3", phase="endgame")) == []


def test_a_tactic_without_a_name_is_no_theme():
    assert names(in_games(30, "missed_tactic")) == []


def test_rare_themes_are_left_out():
    assert names(in_games(9, "missed_tactic", "fork")) == []
    one_game = [facts(*[mistake("missed_tactic", "fork") for _ in range(10)])]
    assert names(one_game) == []


def test_the_theme_that_costs_most_comes_first():
    games = in_games(12, "missed_tactic", "fork", loss=11.0) + in_games(10, "missed_break", first=20, loss=30.0)
    assert names(games) == ["Pawn breaks", "Forks"]


def test_missed_allowed_and_opponents_are_counted():
    games = in_games(6, "missed_tactic", "fork") + in_games(4, "allowed_tactic", "fork", first=7)
    games.append(facts(number=30, opponent=[mistake("allowed_tactic", "fork", 30)]))
    [theme] = find_themes(games)
    assert (theme.missed, theme.allowed, theme.opponents) == (6, 4, 1)


def test_examples_are_the_costliest_from_different_games():
    games = in_games(10, "missed_break", loss=11.0)
    games[4].moves.append(mistake("missed_break", number=5, loss=60.0))
    games[4].moves.append(mistake("missed_break", number=5, loss=50.0))
    games[7].moves.append(mistake("missed_break", number=8, loss=40.0))
    [theme] = find_themes(games)
    assert [m.loss for m in theme.examples] == [60.0, 40.0, 11.0]
    assert len({m.game.id for m in theme.examples}) == 3


CARO, OTHER = Opening("Caro-Kann Defense", None, 2), Opening("Italian Game", None, 5)


def test_an_opening_is_named_only_if_the_theme_stands_out_in_it():
    often = in_games(12, "missed_break", opening=CARO)
    quiet = [facts(number=n) for n in range(100, 150)]
    [theme] = find_themes(often + quiet)
    assert (theme.opening, theme.opening_games, theme.opening_played) == (("Caro-Kann Defense", "White"), 12, 12)
    even = in_games(12, "missed_break", opening=CARO) + in_games(12, "missed_break", opening=OTHER, first=50)
    assert find_themes(even)[0].opening is None


def test_a_small_surplus_in_one_opening_can_be_luck():
    caro = in_games(8, "missed_break", opening=CARO) + [facts(number=n) for n in range(20, 24)]
    caro = [type(g)(g.game, g.moves, g.opponent_moves, g.final_win_chance, False, CARO) for g in caro]
    rest = in_games(118, "missed_break", first=100) + [facts(number=n) for n in range(300, 602)]
    assert find_themes(caro + rest)[0].opening is None
