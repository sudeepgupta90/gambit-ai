import io

import chess
import chess.pgn
import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import derive
from gambit_ai.openings import Opening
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


def evals(game, cps={}, bests={}, lines={}, seconds={}, mates={}):
    """One evaluation per position. By default it is level and the best move is not the one played."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    result = []
    for ply, played in enumerate([*parsed.mainline_moves(), None]):
        other = next((move.uci() for move in board.legal_moves if move != played), None)
        line = lines.get(ply) or ((bests.get(ply, other),) if other else ())
        result.append(
            PositionEval(ply, 12, cps.get(ply, 0 if line else -10000), line[0] if line else None, line, mates.get(ply), seconds.get(ply, 0))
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


def test_the_opening_comes_from_the_positions():
    played = game("1. d4 c6 2. e4 d5 3. e5 h6")

    assert derive(played, evals(played)).opening == Opening("Caro-Kann Defense", "Advance Variation", 5)


def test_an_unlisted_opening_keeps_the_name_from_the_site():
    pgn = '[SetUp "1"]\n[FEN "7r/P7/1K6/8/8/8/8/6k1 w - - 0 1"]\n\n1. a8=Q *'
    odd = game("", pgn=pgn)

    assert derive(odd, evals(odd)).opening == Opening("Kings Pawn Opening", None, 0)


def test_the_position_before_the_move_is_kept():
    second = moves_of(game("1. e4 e5 2. Nf3"))[1]

    assert second.fen == "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"


@pytest.mark.parametrize("played, mates, kept", [
    ("Qh4", {3: 1, 4: 2}, False),  # a different queen move, and White is now the one mating
    ("Qg5", {3: 1, 4: -4}, True),  # a slower mate
    ("Qg5", {3: 1}, False),
    ("a6", {}, False),
])
def test_whether_a_mate_was_kept(played, mates, kept):
    # After 1. f3 e5 2. g4, Qh4 is mate; other moves are only pretending here.
    played = played if played != "Qh4" else "Qf6"
    mating = game(f"1. f3 e5 2. g4 {played}", player_is_white=False)

    assert moves_of(mating, mates=mates, bests={3: "d8h4"})[-1].mate_kept is kept


def test_delivering_mate_keeps_it():
    mate = game("1. f3 e5 2. g4 Qh4#", player_is_white=False)

    assert moves_of(mate, mates={3: 1}, bests={3: "d8h4"})[-1].mate_kept
    assert moves_of(mate, mates={3: 1}, bests={3: "d8g5"})[-1].mate_kept  # another way to mate


def test_moves_after_the_game_is_over_are_ignored():
    pgn = '[SetUp "1"]\n[FEN "7k/8/6K1/8/8/8/8/8 w - - 0 1"]\n\n1. Kf6 Kg8 *'
    odd = game("", pgn=pgn)
    over = [PositionEval(ply, 0, 0, None) for ply in range(3)]

    assert derive(odd, over).moves == []


def test_the_final_win_chance_is_from_where_the_game_ended():
    # Bare kings are a draw, but the file goes on for one more half-move, with a score for the other side.
    pgn = '[SetUp "1"]\n[FEN "7k/8/6K1/8/8/8/8/8 w - - 0 1"]\n\n1. Kf6 *'
    over = [PositionEval(0, 0, 0, None), PositionEval(1, 12, -900, None)]

    facts = derive(game("", pgn=pgn), over)
    assert (facts.final_win_chance, facts.players_turn) == (50, True)


def test_en_passant_can_be_followed():
    played = game("1. e4 a6 2. e5 d5 3. exd6 Nf6")

    assert [fact.played for fact in derive(played, evals(played)).opponent_moves] == ["a6", "d5", "Nf6"]


@pytest.mark.parametrize("before, after, expected", [(50, 150, 200), (10000, 0, 1000), (0, -40, 0), (-3000, 10000, 0)])
def test_centipawn_loss(before, after, expected):
    # `after` is scored for the opponent.
    [fact] = moves_of(game("1. e4"), cps={0: before, 1: after})

    assert fact.cp_loss == expected


def test_the_best_move_loses_no_centipawns():
    [fact] = moves_of(game("1. e4"), cps={1: 300}, bests={0: "e2e4"})

    assert fact.cp_loss == 0


def test_the_lead_of_the_best_move_over_the_second_best():
    [fact] = moves_of(game("1. e4"), cps={0: 300}, seconds={0: 0})
    assert fact.lead == pytest.approx(25.11, abs=0.01)
    [fact] = moves_of(game("1. e4"), seconds={0: None})
    assert fact.lead is None


def test_the_only_legal_move_leads_by_everything():
    # After 3. Qxf7+ taking the queen is the only legal move.
    played = game("1. e4 e5 2. Qh5 Nc6 3. Qxf7+ Kxf7", player_is_white=False)
    assert moves_of(played, lines={5: ("e8f7",)}, seconds={5: None})[-1].lead == 100


def test_a_move_keeps_the_best_play_before_and_after_it():
    first, *_ = moves_of(game("1. e4 e5"), lines={0: ("d2d4", "d7d5"), 1: ("c7c5", "g1f3")})
    assert (first.line, first.reply) == (("d2d4", "d7d5"), ("c7c5", "g1f3"))


def test_a_move_keeps_the_forced_mates_before_and_after_it():
    first, *_ = moves_of(game("1. e4 e5"), mates={0: 3, 1: -2})
    assert (first.mate, first.reply_mate) == (3, -2)
