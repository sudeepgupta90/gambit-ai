import io

import chess
import chess.pgn
import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import derive
from gambit_ai.store import PositionEval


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


def evals(game, cps={}, bests={}):
    """One evaluation per position. By default it is level and the best move is not the one played."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    result = []
    for ply, played in enumerate([*parsed.mainline_moves(), None]):
        other = next((move.uci() for move in board.legal_moves if move != played), None)
        result.append(PositionEval(ply, 12, cps.get(ply, 0), bests.get(ply, other)))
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


def test_hanging_queen():
    played = game("1. e4 e5 2. Qh5 Nc6 3. Qxe5+")

    facts = moves_of(played, bests={5: "c6e5"})

    assert facts[2].played == "Qxe5+"
    assert facts[2].reply_gain == 8


def test_best_capture():
    played = game("1. e4 e5 2. Qh5 Nf6 3. a3 a6", player_is_white=False)

    fact = moves_of(played, bests={5: "f6h5"})[-1]

    assert (fact.best, fact.best_uci, fact.best_gain, fact.best_is_break) == ("Nxh5", "f6h5", 9, False)


def test_best_pawn_break():
    fact = moves_of(game("1. d4 d5 2. a3"), bests={2: "c2c4"})[-1]

    assert (fact.best, fact.best_gain, fact.best_is_break) == ("c4", 0, True)


def test_no_reply_after_the_game_ends():
    mate = game("1. f3 e5 2. g4 Qh4#", player_is_white=False)

    assert moves_of(mate)[-1].reply_gain == 0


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


def test_recapturing_in_an_even_trade_wins_nothing():
    trade = game("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 Nf6", player_is_white=False)

    assert moves_of(trade, bests={7: "d7c6"})[-1].best_gain == 0


def test_recapturing_after_a_bad_capture_wins_the_difference():
    grab = game("1. e4 e5 2. Qh5 Nc6 3. Qxe5+ Be7", player_is_white=False)

    assert moves_of(grab, bests={5: "c6e5"})[-1].best_gain == 8


def test_capturing_elsewhere_after_a_capture_counts_in_full():
    fact = moves_of(game("1. e4 d5 2. Qh5 dxe4 3. a3"), bests={4: "h5h7"})[-1]

    assert fact.best_gain == 1 - 9  # Qxh7 takes a pawn and Rxh7 takes the queen


def test_losing_a_new_queen_costs_only_the_pawn():
    pgn = '[SetUp "1"]\n[FEN "7r/P7/1K6/8/8/8/8/6k1 w - - 0 1"]\n\n1. a8=Q *'
    promotion = game("", pgn=pgn)

    [fact] = moves_of(promotion, bests={1: "h8a8"})

    assert fact.reply_gain == 1


@pytest.mark.parametrize("player_is_white, players_turn", [(True, False), (False, True)])
def test_whose_turn_it_is_at_the_end(player_is_white, players_turn):
    played = game("1. e4", player_is_white=player_is_white)

    assert derive(played, evals(played)).players_turn == players_turn
