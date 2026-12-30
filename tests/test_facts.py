import io

import chess
import chess.pgn
import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import derive
from gambit_ai.store import PositionEval
from gambit_ai.tactics import Cause


def game(moves, **overrides):
    fields = dict(
        id="https://www.chess.com/game/live/1",
        end_time=1798600000,
        time_class="rapid",
        time_control="900+10",
        player_is_white=True,
        player_rating=1000,
        opponent_rating=1010,
        player_result="win",
        opening="Kings Pawn Opening",
        pgn=f"{moves} *",
    )
    return Game(**fields | overrides)


def evals(game, cps={}, bests={}, lines={}, seconds={}):
    """One evaluation per position. By default it is level and the best move is not the one played."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    result = []
    for ply, played in enumerate([*parsed.mainline_moves(), None]):
        other = next((move.uci() for move in board.legal_moves if move != played), None)
        line = lines.get(ply) or ((bests.get(ply, other),) if other else ())
        result.append(
            PositionEval(ply, 12, cps.get(ply, 0), line[0] if line else None, line, None, seconds.get(ply, 0))
        )
        if played:
            board.push(played)
    return result


def moves_of(game, **kwargs):
    return derive(game, evals(game, **kwargs)).moves


@pytest.mark.parametrize("player_is_white, ply", [(True, 0), (False, 1)])
def test_loss_is_from_the_players_view(player_is_white, ply):
    played = game("1. e4 e5", player_is_white=player_is_white)

    [fact] = moves_of(played, cps={ply + 1: 300})

    assert fact.ply == ply
    assert fact.win_before == 50
    assert fact.loss == pytest.approx(25.11, abs=0.01)


def test_improving_moves_lose_nothing():
    [fact] = moves_of(game("1. e4"), cps={1: -300})

    assert fact.loss == 0


def test_playing_the_best_move_loses_nothing():
    [fact] = moves_of(game("1. e4"), cps={1: 300}, bests={0: "e2e4"})

    assert fact.loss == 0


def test_time_spent_includes_the_increment():
    played = game("1. e4 {[%clk 0:15:05]} e5 {[%clk 0:14:00]} 2. Nf3 {[%clk 0:15:00]}")

    first, second = moves_of(played)

    assert (first.seconds_spent, second.seconds_spent) == (5, 15)


def test_time_control_without_increment():
    [fact] = moves_of(game("1. e4 {[%clk 0:09:53.5]}", time_control="600"))

    assert fact.seconds_spent == 6.5


def test_missing_clock_blanks_only_the_moves_that_depend_on_it():
    played = game("1. e4 e5 2. Nf3 {[%clk 0:15:00]} Nc6 3. Bc4 {[%clk 0:14:50]}")

    times = [fact.seconds_spent for fact in moves_of(played)]

    assert times == [None, None, 20]


def test_games_without_clocks():
    facts = moves_of(game("1. e4 e5 2. Nf3"))

    assert [f.seconds_spent for f in facts] == [None, None]
    assert [(f.played, f.move_number, f.phase) for f in facts] == [("e4", 1, "opening"), ("Nf3", 2, "opening")]


def test_daily_time_control():
    [fact] = moves_of(game("1. e4 {[%clk 23:00:00]}", time_control="1/86400"))

    assert fact.seconds_spent is None


def test_mistakes_have_a_cause_and_other_moves_do_not():
    played = game("1. e4 e5 2. Qh5 Nc6 3. Qxe5+ Nxe5")
    lines = {4: ("h5d1", "g8f6"), 5: ("c6e5", "d2d4", "a7a6")}

    *_, fine, mistake = derive(played, evals(played, cps={5: 900}, lines=lines)).moves

    assert fine.cause is None
    assert mistake.cause == Cause("hanging")


def test_not_recapturing_has_its_own_cause():
    trade = game("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 Nf6", player_is_white=False)

    facts = derive(trade, evals(trade, cps={8: 900}, lines={7: ("d7c6", "a2a3"), 8: ("b1c3",)}))

    assert facts.moves[-1].cause == Cause("missed_recapture")


def test_chances_are_recorded_for_both_players():
    played = game("1. e4 e5 2. Qh5 Nc6 3. Qxe5+ Nge7", player_is_white=False)
    lines = {5: ("c6e5", "d2d4", "a7a6")}

    facts = derive(played, evals(played, cps={5: 900}, lines=lines, seconds={5: -100}))

    assert facts.moves[-1].chance == "hanging piece"
    assert [m.chance for m in facts.opponent_moves] == [None, None, None]


def test_opponent_moves_are_from_the_opponents_view():
    played = game("1. e4 e5 2. Nf3", player_is_white=True)

    [reply] = derive(played, evals(played, cps={2: 300})).opponent_moves

    assert (reply.played, reply.win_before) == ("e5", 50)
    assert reply.loss == pytest.approx(25.11, abs=0.01)


def test_each_player_has_their_own_clock():
    played = game("1. e4 {[%clk 0:15:05]} e5 {[%clk 0:14:00]} 2. Nf3 {[%clk 0:15:00]} Nc6 {[%clk 0:13:50]}")

    assert [m.seconds_spent for m in derive(played, evals(played)).opponent_moves] == [70, 20]


def test_player_as_black_gets_black_moves():
    facts = moves_of(game("1. e4 e5 2. Nf3 Nc6", player_is_white=False))

    assert [fact.played for fact in facts] == ["e5", "Nc6"]


@pytest.mark.parametrize("player_is_white, expected", [(True, 24.89), (False, 75.11)])
def test_final_win_chance_is_from_the_players_view(player_is_white, expected):
    played = game("1. e4", player_is_white=player_is_white)

    facts = derive(played, evals(played, cps={1: 300}))  # Black to move, and ahead

    assert facts.game == played
    assert facts.final_win_chance == pytest.approx(expected, abs=0.01)


def test_time_added_by_the_opponent_is_unknown_not_negative():
    played = game("1. e4 {[%clk 0:15:05]} e5 2. Nf3 {[%clk 0:15:30]}")

    assert [fact.seconds_spent for fact in moves_of(played)] == [5, None]


@pytest.mark.parametrize("player_is_white, players_turn", [(True, False), (False, True)])
def test_whose_turn_it_is_at_the_end(player_is_white, players_turn):
    played = game("1. e4", player_is_white=player_is_white)

    assert derive(played, evals(played)).players_turn == players_turn
