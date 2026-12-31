import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.openings import Opening
from gambit_ai.patterns import after_opening, find_chances, find_patterns, find_pawns, pick_practice, summarise
from gambit_ai.scoring import accuracy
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
        cp_loss=0,
        phase="opening",
        seconds_spent=20.0,
        cause=None,
        chance=None,
        mate_kept=False,
        fen="8/8/8/8/8/8/8/8 w - - 0 1",
    )
    return MoveFact(**fields | overrides)


ITALIAN = Opening("Italian Game", None, 5)


def facts(*moves, opponent=(), final_win_chance=50.0, players_turn=False, opening=ITALIAN, **game_overrides):
    return GameFacts(
        game(**game_overrides), list(moves), list(opponent), final_win_chance, players_turn, opening
    )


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
        "missed_recapture": "Did not take back, or took back wrongly",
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


def mate(length, kept=True, played="Qg5", **overrides):
    return fact(chance=f"mate in {length}", mate_kept=kept, played=played, **overrides)


def test_a_mating_attack_counts_once_under_its_first_length():
    attack = [mate(3, best_uci="a1a2"), mate(2, best_uci="a2a3"), mate(1, best_uci="a3a4", played="Qa4#")]
    assert chances(*attack) == {"mate in 3": (1, 0, 1)}
    assert chances(*attack[:2], mate(1, kept=False)) == {"mate in 3": (0, 1, 1)}
    assert chances(attack[0], fact(), attack[2]) == {"mate in 3": (1, 0, 1), "mate in 1": (1, 0, 1)}


def test_a_mate_given_up_is_missed_even_if_the_next_move_allows_another():
    assert chances(mate(3, kept=False), mate(2), mate(1, played="Qa4#")) == {"mate in 3": (0, 1, 1)}


def test_a_slower_win_does_not_find_a_mate_in_one():
    slower = [mate(1), mate(1, best_uci="a1a2", played="Qa2#")]
    assert chances(*slower) == {"mate in 1": (0, 1, 1)}


def test_a_repeated_chance_is_missed_if_any_turn_was_costly():
    turns = [fact(chance="fork", loss=12.0), fact(chance="fork", loss=6.0)]
    assert chances(*turns) == {"fork": (0, 1, 1)}


def test_mates_are_listed_shortest_first_after_the_other_kinds():
    kinds = ["mate in 3", "mate in 1", "mate in 4 or more", "fork"]
    games = [facts(fact(chance=kind)) for kind in kinds + kinds[:3]]
    assert [c.kind for c in find_chances(games)] == [
        "fork", "mate in 1", "mate in 3", "mate in 4 or more",
    ]


def test_the_same_chance_on_consecutive_turns_counts_once():
    late = [fact(chance="fork", loss=12.0), fact(chance="fork", loss=0.0)]
    never = [fact(chance="fork", loss=12.0), fact(chance="fork", loss=2.0, best_uci="a1a2")]
    assert chances(*late) == {"fork": (1, 0, 1)}
    assert chances(*never) == {"fork": (1, 1, 2)}
    assert chances(late[0], fact(), late[1]) == {"fork": (1, 1, 2)}


def test_chances_include_the_opponents_and_the_most_common_kind_comes_first():
    [first, second] = find_chances([
        facts(fact(chance="mate in 2", mate_kept=True), opponent=[fact(chance="fork"), fact(chance="fork", loss=20.0, best_uci="a1a2")])
    ])
    assert (first.kind, first.total, first.opponents_found, first.opponents_total) == ("fork", 0, 1, 2)
    assert (second.kind, second.total, second.opponents_total) == ("mate in 2", 1, 0)


def test_examples_are_the_three_largest_losses():
    moves = [mistake("hanging", loss) for loss in [11.0, 40.0, 20.0, 30.0]]
    assert [m.loss for m in patterns(*moves)["hanging"].examples] == [40.0, 30.0, 20.0]


def test_examples_prefer_different_games():
    def blunders(number, *losses):
        return GameFacts(game(number), [mistake("hanging", x, game=game(number)) for x in losses], [], 50.0, False, ITALIAN)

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


def test_a_mate_counts_as_found_only_if_it_was_kept():
    # Both moves still win easily, so neither loses any win chance.
    assert chances(
        mate(2), fact(), mate(2, kept=False)
    ) == {"mate in 2": (1, 1, 2)}


def test_phases_compare_accuracy_and_mistakes():
    context = summarise([facts(
        fact(ply=20, loss=10.0), fact(ply=22), fact(ply=60, loss=30.0, phase="endgame"),
        opponent=[fact(ply=21)],
    )])
    opening, middlegame, endgame = context.phases
    assert (opening.label, opening.mine.mistakes, opening.mine.moves) == ("opening", 1, 2)
    assert opening.mine.accuracy == pytest.approx((100 + accuracy(10)) / 2)
    assert (opening.opponents.mistakes, opening.opponents.moves, opening.opponents.accuracy) == (0, 1, 100)
    assert (middlegame.mine.moves, middlegame.mine.accuracy) == (0, None)
    assert endgame.mine.mistakes == 1


def test_book_moves_are_left_out_of_accuracy():
    # Five half-moves are book, so the move from ply 4 is the last book move.
    context = summarise([facts(fact(ply=4, loss=20.0), fact(ply=6, loss=20.0))])
    assert context.phases[0].mine.moves == 1


def test_scores_by_colour():
    white = [facts()] * 6 + [facts(player_result="resigned")] * 2
    black = [facts(player_is_white=False, player_result="agreed")]
    rows = summarise(white + black).colours
    assert [(r.label, r.games, r.score) for r in rows] == [("White", 8, 0.75), ("Black", 1, 0.5)]
    # 95% range, pulled towards 50% so that a few wins in a row do not look certain.
    assert rows[0].margin == pytest.approx(1.96 * (2 / 3 * 1 / 3 / 12) ** 0.5)


def caro(variation=None, count=1, **overrides):
    opening = Opening("Caro-Kann Defense", variation, 5)
    return [facts(player_is_white=False, opening=opening, **overrides) for _ in range(count)]


def test_openings_need_ten_games():
    assert summarise(caro(count=9)).openings == []
    [row] = summarise(caro(count=10)).openings
    assert (row.colour, row.name, row.score.games, row.score.score) == ("Black", "Caro-Kann Defense", 10, 1)
    assert (row.ahead.games, row.level, row.behind, row.ended, row.variations) == (0, 0, 0, 10, [])


def test_variations_need_ten_games_too():
    games = caro("Advance Variation", 12) + caro("Exchange Variation", 9) + caro(None, 11)
    [row] = summarise(games).openings
    assert row.score.games == 32
    assert [(v.name, v.score.games) for v in row.variations] == [("Advance Variation", 12)]


def test_the_repeated_line_is_worked_out_for_openings_but_not_for_variations():
    first = fact(ply=0, played="e4", fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    opening = Opening("Caro-Kann Defense", "Advance Variation", 5)
    games = [facts(first, opening=opening, player_result="win" if n else "resigned") for n in range(10)]
    [row] = summarise(games).openings
    assert (row.detail.line.label, row.detail.line.games, row.detail.line.score) == ("1. e4", 10, 0.9)
    assert row.detail.line.margin == row.score.margin
    assert row.variations[0].detail is None


def test_openings_are_split_by_colour_and_most_played_first():
    rows = summarise([facts()] * 10 + [facts(player_is_white=False)] * 11).openings
    assert [(r.colour, r.score.games) for r in rows] == [("Black", 11), ("White", 10)]


def at_move_11(win_before, *later, count=1, **overrides):
    return [facts(fact(move_number=11, win_before=win_before), *later, **overrides) for _ in range(count)]


def test_the_position_after_the_opening():
    assert after_opening(facts(fact(move_number=10), fact(move_number=11, win_before=61.0))) == 61.0
    assert after_opening(facts(fact(move_number=10))) is None


def test_how_the_opening_went():
    games = [
        *at_move_11(60.0, count=2), *at_move_11(60.0, player_result="resigned"),
        *at_move_11(59.9), *at_move_11(40.0), *at_move_11(39.9), *[facts() for _ in range(4)],
    ]
    [row] = summarise(games).openings
    assert (row.ahead.games, row.level, row.behind, row.ended) == (3, 2, 1, 4)
    assert row.ahead.score == pytest.approx(2 / 3)


def test_an_opening_is_compared_with_the_other_games_that_were_ahead():
    games = at_move_11(70.0, count=10) + at_move_11(70.0, count=4, player_is_white=False, player_result="agreed")
    [row] = summarise(games + at_move_11(50.0, count=3, player_is_white=False)).openings
    assert (row.detail.others_ahead.games, row.detail.others_ahead.score) == (4, 0.5)


def test_the_costliest_kind_of_mistake_after_the_opening():
    early = mistake("missed_mate", 90.0, move_number=10)
    late = [mistake("hanging", 20.0, move_number=11), mistake("missed_tactic", 30.0, move_number=20)]
    elsewhere = facts(late[0], early, player_is_white=False)
    [row] = summarise([facts(early, *late) for _ in range(10)] + [elsewhere]).openings
    habit = row.detail.habit
    assert (habit.key, habit.occurrences, habit.examples[0]) == ("missed_tactic", 10, late[1])
    assert row.detail.habit_in_all_games == 10

    [row] = summarise([facts(late[0]) for _ in range(10)] + [elsewhere]).openings
    assert (row.detail.habit.occurrences, row.detail.habit_in_all_games) == (10, 11)
    [row] = summarise([facts(early) for _ in range(10)]).openings
    assert row.detail.habit is None


def test_practice_takes_the_costliest_missed_wins_one_per_game():
    def one(number, *moves):
        return GameFacts(game(number), list(moves), [], 50.0, False, ITALIAN)

    games = [
        one(1, mistake("missed_tactic", 30.0, game=game(1)), mistake("missed_mate", 40.0, game=game(1))),
        one(2, mistake("missed_material", 20.0, game=game(2))),
        one(3, mistake("hanging", 90.0, game=game(3))),
        *[one(n, mistake("missed_tactic", 10.0 + n, game=game(n))) for n in range(4, 9)],
    ]
    assert [m.loss for m in pick_practice(games)] == [40.0, 20.0, 18.0, 17.0, 16.0]


def test_no_games():
    ranked, rare = find_patterns([])
    assert ranked == [] and len(rare) == 8
    context = summarise([])
    assert (context.reached_winning, context.resignations, context.openings) == (0, 0, [])
    assert [r.mine.moves for r in context.phases] == [0] * 3
    assert [r.games for r in context.colours] == [0, 0]


@pytest.mark.parametrize("players_turn, reached", [(True, 1), (False, 0)])
def test_a_winning_position_on_the_last_turn_counts(players_turn, reached):
    lost_on_time = facts(fact(), player_result="timeout", final_win_chance=95.0, players_turn=players_turn)
    context = summarise([lost_on_time])
    assert (context.reached_winning, context.winning_not_won) == (reached, reached)


def test_mistakes_without_a_named_cause_are_counted():
    context = summarise([facts(mistake("hanging"), mistake("pawn"), mistake("no_material"), mistake("no_material"), fact())])
    assert (context.mistakes, context.about_a_pawn, context.no_material) == (4, 1, 2)


def test_pawns_are_counted_apart_from_the_patterns_worth_ranking():
    games = [facts(*[mistake("lost_pawn", 20.0)] * 6, mistake("hanging"), opponent=[mistake("missed_pawn")])]
    ranked, rare = find_patterns(games)
    assert not {"lost_pawn", "missed_pawn"} & {p.key for p in ranked + rare}
    lost, missed = find_pawns(games)
    assert (lost.title, lost.occurrences, lost.opponents, lost.total_loss) == ("Lost a pawn", 6, 0, 120.0)
    assert (missed.title, missed.occurrences, missed.opponents) == ("Missed winning a pawn", 0, 1)
