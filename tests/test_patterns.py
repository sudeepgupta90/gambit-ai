import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.patterns import find_chances, find_patterns, summarise
from gambit_ai.tactics import Cause


def game(number=1, **overrides):
    fields = dict(
        id=f"https://www.chess.com/game/live/{number}",
        end_time=1798600000,
        time_class="rapid",
        time_control="900+10",
        player_is_white=True,
        player_rating=1000,
        opponent_rating=1010,
        player_result="win",
        opening="Kings Pawn Opening",
        pgn="",
    )
    return Game(**fields | overrides)


def fact(**overrides):
    fields = dict(
        game=game(),
        ply=1,
        move_number=1,
        played="a3",
        best="e4",
        best_uci="e2e4",
        win_before=50.0,
        loss=0.0,
        phase="opening",
        seconds_spent=20.0,
        cause=None,
        chance=None,
    )
    return MoveFact(**fields | overrides)


def facts(*moves, opponent=(), final_win_chance=50.0, players_turn=False, **game_overrides):
    return GameFacts(game(**game_overrides), list(moves), list(opponent), final_win_chance, players_turn)


def mistake(key, loss=10.0, tactic=None, **overrides):
    return fact(loss=loss, cause=Cause(key, tactic), **overrides)


def patterns(*moves):
    ranked, rare = find_patterns([facts(*moves)])
    return {pattern.key: pattern for pattern in ranked + rare}


def test_titles():
    assert {key: p.title for key, p in patterns().items()} == {
        "allowed_mate": "Allowed a forced mate",
        "missed_mate": "Missed a forced mate",
        "hanging": "Left material hanging",
        "allowed_tactic": "Allowed a tactic",
        "missed_material": "Missed free material",
        "missed_tactic": "Missed a tactic",
        "missed_recapture": "Did not take back",
        "missed_break": "Missed pawn break",
    }


def test_counts_for_the_player_and_the_opponents():
    ranked, rare = find_patterns([
        facts(mistake("hanging"), fact(), opponent=[mistake("hanging"), mistake("hanging"), mistake("missed_break")])
    ])
    found = {p.key: (p.occurrences, p.opponents) for p in ranked + rare}
    assert (found["hanging"], found["missed_break"]) == ((1, 2), (0, 1))


def test_ranked_by_total_loss():
    ranked, _ = find_patterns([facts(*[mistake("hanging")] * 6, *[mistake("missed_tactic", 40.0)] * 5)])
    assert [(p.key, p.total_loss) for p in ranked] == [("missed_tactic", 200.0), ("hanging", 60.0)]


def test_rare_patterns_are_separate():
    ranked, rare = find_patterns([facts(*[mistake("hanging")] * 5, *[mistake("missed_tactic")] * 4)])
    assert [p.key for p in ranked] == ["hanging"]
    assert len(rare) == 7


def test_tactics_are_counted_by_name_most_common_first():
    names = [None, "pin", "fork", "fork", None, None]
    found = patterns(*[mistake("missed_tactic", tactic=name) for name in names])["missed_tactic"]
    assert found.tactics == [("fork", 2), ("pin", 1)]


def chances(*moves, opponent=()):
    return {c.kind: (c.found, c.missed, c.total) for c in find_chances([facts(*moves, opponent=opponent)])}


def test_chances_are_found_missed_or_in_between():
    assert chances(
        fact(chance="fork", best_uci="b5c7", loss=4.9),
        fact(chance="fork", best_uci="b5d6", loss=5.0),
        fact(chance="fork", best_uci="b5a7", loss=9.9),
        fact(chance="fork", best_uci="b5a3", loss=10.0),
    ) == {"fork": (1, 1, 4)}


def test_the_same_chance_on_consecutive_turns_counts_once():
    late = [fact(chance="fork", loss=12.0), fact(chance="fork", loss=0.0)]
    never = [fact(chance="fork", loss=12.0), fact(chance="fork", loss=2.0, best_uci="a1a2")]
    assert chances(*late) == {"fork": (1, 0, 1)}
    assert chances(*never) == {"fork": (1, 1, 2)}
    assert chances(late[0], fact(), late[1]) == {"fork": (1, 1, 2)}


def test_chances_include_the_opponents_and_the_most_common_kind_comes_first():
    [first, second] = find_chances([
        facts(fact(chance="mate"), opponent=[fact(chance="fork"), fact(chance="fork", loss=20.0, best_uci="a1a2")])
    ])
    assert (first.kind, first.total, first.opponents_found, first.opponents_total) == ("fork", 0, 1, 2)
    assert (second.kind, second.total, second.opponents_total) == ("mate", 1, 0)


def test_examples_are_the_three_largest_losses():
    moves = [mistake("hanging", loss) for loss in [11.0, 40.0, 20.0, 30.0]]
    assert [m.loss for m in patterns(*moves)["hanging"].examples] == [40.0, 30.0, 20.0]


def test_examples_prefer_different_games():
    def blunders(number, *losses):
        return GameFacts(game(number), [mistake("hanging", x, game=game(number)) for x in losses], [], 50.0, False)

    def examples(*games):
        ranked, rare = find_patterns(list(games))
        found = next(p for p in ranked + rare if p.key == "hanging")
        return [(m.game.id[-1], m.loss) for m in found.examples]

    assert examples(blunders(1, 50.0, 45.0, 40.0), blunders(2, 20.0), blunders(3, 15.0)) == [
        ("1", 50.0), ("2", 20.0), ("3", 15.0),
    ]
    # Too few games: fill up from the same one, still largest loss first.
    assert examples(blunders(1, 50.0, 45.0, 40.0), blunders(2, 20.0)) == [
        ("1", 50.0), ("1", 45.0), ("2", 20.0),
    ]


def test_winning_positions():
    context = summarise([
        facts(fact(win_before=80.0), player_result="agreed"),
        facts(fact(win_before=90.0), fact(win_before=20.0), player_result="win"),
        facts(fact(win_before=79.9), player_result="resigned"),
    ])
    assert (context.reached_winning, context.winning_not_won) == (2, 1)


def test_early_resignation():
    listed = facts(player_result="resigned", final_win_chance=35.0)
    context = summarise([
        listed,
        facts(player_result="resigned", final_win_chance=34.9),
        facts(player_result="checkmated", final_win_chance=35.0),
    ])
    assert context.resignations == 2
    assert context.early_resignations == [listed]


def test_phase_rates():
    context = summarise([facts(fact(loss=10.0), fact(loss=9.9), fact(loss=30.0, phase="endgame"))])
    assert [(r.label, r.mistakes, r.moves) for r in context.phases] == [
        ("opening", 1, 2), ("middlegame", 0, 0), ("endgame", 1, 1),
    ]


def test_time_buckets():
    moves = [fact(seconds_spent=s, loss=10.0) for s in [4.9, 5.0, 15.0, 30.0]] + [fact(seconds_spent=None)]
    context = summarise([facts(*moves)])
    assert [(r.label, r.mistakes, r.moves) for r in context.time_spent] == [
        ("under 5 s", 1, 1), ("5 to 15 s", 1, 1), ("15 to 30 s", 1, 1), ("30 s or more", 1, 1),
    ]


def test_openings_need_ten_games():
    wins = [facts() for _ in range(6)]
    draws = [facts(player_result="agreed") for _ in range(2)]
    losses = [facts(player_result="resigned")]
    assert summarise(wins + draws + losses).openings == []

    row = summarise(wins + draws + losses * 2).openings[0]
    assert (row.colour, row.family, row.games, row.score) == ("White", "Kings Pawn Opening", 10, 0.7)
    assert row.win_chance_move_11 is None


def test_openings_split_by_colour_and_average_move_11():
    white = [facts(fact(move_number=11, win_before=w)) for w in [40.0, 60.0]] + [facts(fact())] * 8
    black = [facts(player_is_white=False) for _ in range(10)]
    rows = summarise(white + black).openings
    assert [(r.colour, r.games, r.win_chance_move_11) for r in rows] == [("Black", 10, None), ("White", 10, 50.0)]


def test_no_games():
    ranked, rare = find_patterns([])
    assert ranked == [] and len(rare) == 8
    context = summarise([])
    assert (context.reached_winning, context.resignations, context.openings) == (0, 0, [])
    assert [r.moves for r in context.phases + context.time_spent] == [0] * 7


@pytest.mark.parametrize("players_turn, reached", [(True, 1), (False, 0)])
def test_a_winning_position_on_the_last_turn_counts(players_turn, reached):
    lost_on_time = facts(fact(), player_result="timeout", final_win_chance=95.0, players_turn=players_turn)
    context = summarise([lost_on_time])
    assert (context.reached_winning, context.winning_not_won) == (reached, reached)


def test_mistakes_without_a_named_cause_are_counted():
    context = summarise([facts(mistake("hanging"), mistake("pawn"), mistake("no_material"), mistake("no_material"), fact())])
    assert (context.mistakes, context.about_a_pawn, context.no_material) == (4, 1, 2)
