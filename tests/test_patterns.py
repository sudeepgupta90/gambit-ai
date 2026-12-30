import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.patterns import find_patterns, summarise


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
        best_gain=0,
        reply_gain=0,
        best_is_break=False,
    )
    return MoveFact(**fields | overrides)


def facts(*moves, final_win_chance=50.0, players_turn=False, **game_overrides):
    return GameFacts(game(**game_overrides), list(moves), final_win_chance, players_turn)


def patterns(*moves):
    ranked, rare = find_patterns([facts(*moves)])
    return {pattern.key: pattern for pattern in ranked + rare}


def test_titles():
    assert {key: p.title for key, p in patterns().items()} == {
        "hanging": "Left material hanging",
        "missed_material": "Missed winning material",
        "missed_break": "Missed pawn break",
    }


@pytest.mark.parametrize("key, gain", [("hanging", "reply_gain"), ("missed_material", "best_gain")])
def test_thresholds_are_inclusive(key, gain):
    assert patterns(fact(loss=10.0, **{gain: 2}))[key].occurrences == 1
    assert patterns(fact(loss=9.9, **{gain: 2}))[key].occurrences == 0
    assert patterns(fact(loss=10.0, **{gain: 1}))[key].occurrences == 0


def test_break_threshold_is_inclusive():
    assert patterns(fact(loss=5.0, best_is_break=True))["missed_break"].occurrences == 1
    assert patterns(fact(loss=4.9, best_is_break=True))["missed_break"].occurrences == 0


def test_opportunities():
    found = patterns(fact(), fact(best_gain=2), fact(best_gain=1))
    assert found["hanging"].opportunities == 3
    assert found["missed_material"].opportunities == 1


def test_same_break_missed_in_a_row_counts_once():
    moves = [fact(ply=ply, loss=loss, best_is_break=True) for ply, loss in [(1, 2.0), (3, 12.0), (5, 6.0)]]
    found = patterns(*moves)["missed_break"]
    assert (found.occurrences, found.opportunities, found.total_loss) == (1, 1, 12.0)
    assert found.examples == [moves[1]]


def test_same_break_after_a_gap_counts_again():
    missed = fact(loss=6.0, best_is_break=True)
    found = patterns(missed, fact(best_uci="a2a3"), missed)["missed_break"]
    assert (found.occurrences, found.opportunities) == (2, 2)


def test_different_break_next_turn_counts_again():
    found = patterns(
        fact(loss=6.0, best_is_break=True),
        fact(loss=6.0, best_is_break=True, best_uci="d2d4"),
    )["missed_break"]
    assert (found.occurrences, found.opportunities) == (2, 2)


def test_same_break_in_two_games_counts_twice():
    missed = fact(loss=6.0, best_is_break=True)
    ranked, rare = find_patterns([facts(missed), facts(missed)])
    assert {p.key: p.occurrences for p in rare}["missed_break"] == 2


def test_taking_the_break_is_an_opportunity_only():
    found = patterns(fact(best_is_break=True))["missed_break"]
    assert (found.occurrences, found.opportunities) == (0, 1)


def test_ranked_by_total_loss():
    large = [fact(loss=40.0, best_gain=2) for _ in range(5)]
    small = [fact(loss=10.0, reply_gain=2) for _ in range(6)]
    ranked, _ = find_patterns([facts(*small, *large)])
    assert [(p.key, p.total_loss) for p in ranked] == [("missed_material", 200.0), ("hanging", 60.0)]


def test_rare_patterns_are_separate():
    moves = [fact(loss=10.0, reply_gain=2) for _ in range(4)] + [fact(loss=10.0, best_gain=2)] * 5
    ranked, rare = find_patterns([facts(*moves)])
    assert [p.key for p in ranked] == ["missed_material"]
    assert {p.key for p in rare} == {"hanging", "missed_break"}


def test_overlap_is_allowed():
    found = patterns(fact(loss=10.0, reply_gain=2, best_gain=2))
    assert found["hanging"].occurrences == found["missed_material"].occurrences == 1


def test_examples_are_the_three_largest_losses():
    moves = [fact(loss=loss, reply_gain=2) for loss in [11.0, 40.0, 20.0, 30.0]]
    assert [m.loss for m in patterns(*moves)["hanging"].examples] == [40.0, 30.0, 20.0]


def test_examples_prefer_different_games():
    def blunders(number, *losses):
        return GameFacts(game(number), [fact(game=game(number), loss=x, reply_gain=2) for x in losses], 50.0, players_turn=False)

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
    assert ranked == [] and len(rare) == 3
    context = summarise([])
    assert (context.reached_winning, context.resignations, context.openings) == (0, 0, [])
    assert [r.moves for r in context.phases + context.time_spent] == [0] * 7


@pytest.mark.parametrize("players_turn, reached", [(True, 1), (False, 0)])
def test_a_winning_position_on_the_last_turn_counts(players_turn, reached):
    lost_on_time = facts(fact(), player_result="timeout", final_win_chance=95.0, players_turn=players_turn)
    context = summarise([lost_on_time])
    assert (context.reached_winning, context.winning_not_won) == (reached, reached)


def test_how_many_mistakes_the_patterns_cover():
    context = summarise([facts(
        fact(loss=10.0, reply_gain=2, best_gain=2),
        fact(loss=10.0, best_is_break=True),
        fact(loss=10.0),
        fact(loss=9.9, reply_gain=2),
    )])
    assert (context.mistakes, context.covered_mistakes) == (3, 2)
