from dataclasses import replace

import chess
import pytest

from gambit_ai.chesscom import Game
from gambit_ai.facts import MoveFact
from gambit_ai.sheet import render_sheet
from gambit_ai.tactics import Cause

FEN = "6k1/5ppp/8/3r4/8/8/3Q1PPP/6K1 w - - 0 24"  # each side can take the other's piece
GAME = Game(
    id="https://www.chess.com/game/live/7", end_time=1798600000, time_class="rapid", time_control="900+10",
    player_is_white=True, player_rating=919, opponent_rating=930, player_result="resigned", opening="x",
    pgn='[White "Alice"]\n[Black "Bob"]\n\n1. e4 *',
)


def sheet(settled=1, **overrides):
    fields = dict(
        game=GAME, ply=46, move_number=24, played="h3", best="Qxd5", best_uci="d2d5", win_before=95.0, loss=85.0,
        cp_loss=900, phase="endgame", seconds_spent=None, cause=Cause("missed_material"), chance=None,
        mate_kept=False, fen=FEN, line=("d2d5", "g7g6"), reply=("d5d2", "g1h2"), lead=85.0,
    )
    return render_sheet(MoveFact(**fields | overrides), settled)


def test_the_position_is_spelled_out():
    text = sheet()
    assert f"`{FEN}`" in text
    assert "White: Kg1, Qd2, pawns f2, g2, h2" in text
    assert "Black: Kg8, Rd5, pawns f7, g7, h7" in text
    assert "White to move. That is the player, rated 919." in text


def test_the_verdict_and_both_lines_with_their_material():
    text = sheet()
    assert "Played: 24. h3, a blunder. The player's win chance went from 95% to 10%." in text
    assert "Better: 24. Qxd5" in text
    assert "24. Qxd5 g6. At the end of this line the player has won 5 pawns' worth of material and is 9 pawns' worth ahead." in text
    assert "24. h3 Rxd2 25. Kh2. At the end of this line the player has lost 9 pawns' worth of material and is 5 pawns' worth behind." in text


def test_material_that_does_not_change():
    text = sheet(line=("g1f1", "g8f8"), best="Kf1", best_uci="g1f1", reply=("g8f8", "g1h2"))
    assert text.count("At the end of this line material is as it was.") == 2


def test_what_the_played_move_takes_counts():
    text = sheet(played="Qxd5", best="h3", best_uci="h2h3", line=("h2h3", "g7g6"), reply=("g7g6",))
    assert "24. Qxd5 g6. At the end of this line the player has won 5 pawns' worth of material and is 9 pawns' worth ahead." in text


def test_a_line_stops_at_its_last_quiet_moment():
    # Whether the last capture is answered is not known, so the line stops before the queen can be taken.
    text = sheet(line=("g1f1", "g8f8", "d2d5"), best="Kf1", best_uci="g1f1")
    assert "24. Kf1. At the end of this line material is as it was." in text


def test_a_line_that_ends_in_checkmate():
    text = sheet(fen="6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 24", best="Rd8#", best_uci="d1d8", line=("d1d8",), reply=("g8f8",))
    assert "24. Rd8#. The player gives checkmate." in text
    text = sheet(fen="3r2k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 24", best="h4", best_uci="h2h4", played="Kh1", line=("h2h4", "g7g6"), reply=("d8d1",))
    assert "24. Kh1 Rd1#. The player is checkmated." in text


def test_black_to_move():
    text = sheet(fen=FEN.replace(" w ", " b "), played="h6", best="Rxd2", best_uci="d5d2", line=("d5d2", "g1h1"), reply=("d2d5", "g7g6"))
    assert "Black to move. That is the player" in text
    assert "24... Rxd2 25. Kh1. At the end of this line the player has won 9 pawns' worth of material and is 5 pawns' worth ahead." in text
    assert "24... h6 25. Qxd5 g6. At the end of this line the player has lost 5 pawns' worth of material and is 9 pawns' worth behind." in text


def test_cause_and_theme_are_named():
    text = sheet()
    assert "Cause: Missed free material" in text
    assert "Theme: Loose pieces. A piece can be taken for nothing, or for less than it is worth." in text
    assert "Cause: Allowed a tactic (fork)" in sheet(cause=Cause("allowed_tactic", "fork"))


@pytest.mark.parametrize("key", ["no_material", "pawn"])
def test_a_cause_that_is_not_known_is_said_to_be_so(key):
    text = sheet(cause=Cause(key))
    assert "Cause: gambit could not name it. Say so, and do not guess one." in text
    assert "Theme:" not in text


def test_small_losses_have_no_cause():
    text = sheet(loss=6.0, cause=None)
    assert "an inaccuracy." in text
    assert "Cause: none looked for, because the move cost 6.0 points, less than 10." in text


def test_the_best_move_needs_no_better_one():
    text = sheet(played="Qxd5", loss=0.0, cause=None, reply=("g7g6",))
    assert "Played: 24. Qxd5, the best move." in text
    assert "Better:" not in text and "Cause:" not in text
    assert text.count("Best play") == 1


@pytest.mark.parametrize("settled, words", [
    (1, "easy to find: Stockfish has it from depth 1 on."),
    (2, "fairly hard to find: Stockfish settles on it at depth 2."),
    (8, "fairly hard to find: Stockfish settles on it at depth 8."),
    (9, "very hard to find: Stockfish settles on it at depth 9."),
    (None, "very hard to find: Stockfish has not settled on it by depth 12."),
])
def test_how_hard_the_best_move_was(settled, words):
    assert f"Qxd5 was {words}" in sheet(settled)


@pytest.mark.parametrize("lead", [9.9, None])
def test_a_move_that_others_come_close_to_is_not_rated(lead):
    text = sheet(None, lead=lead)
    assert "How hard Qxd5 was to find is not rated, because other moves may have been about as good." in text
    assert "hard to find" not in text


def test_an_only_move_is_not_rated():
    text = sheet(None, fen="7k/6Q1/8/8/8/8/8/K7 b - - 0 24", played="Kxg7", best="Kxg7", best_uci="h8g7", loss=0.0,
                 cause=None, line=("h8g7",), reply=("a1a2",))
    assert "It was the only legal move." in text and "to find" not in text


def test_nothing_personal_is_in_it():
    text = sheet()
    assert not any(word in text for word in ("Alice", "Bob", "http", "930"))


def test_it_ends_with_rules_for_the_explainer():
    rules = sheet().split("## Rules for explaining this move\n")[1]
    assert rules.count("\n1. ") + rules.count("\n2. ") + rules.count("\n5. ") == 3
    assert "Name no other moves" in rules


def test_one_pawn():
    text = sheet(fen="6k1/5ppp/8/3p4/8/8/3Q1PPP/6K1 w - - 0 24", reply=("g8f8", "g1h2"))
    assert "has won 1 pawn's worth of material and is 9 pawns' worth ahead." in text


def test_a_pawn_won_back_is_not_a_pawn_ahead():
    text = sheet(fen="3r2k1/5ppp/8/3p4/8/8/3R1PPP/6K1 w - - 0 24", best="h4", best_uci="h2h4", line=("h2h4", "g7g6", "d2d5", "g8g7"),
                 reply=("g8f8",))
    assert "has won 1 pawn's worth of material and is level." in text


def test_an_exchange_that_is_not_over_is_not_counted():
    # The rook can be taken back, and the line does not say what follows.
    text = sheet(fen="3r2k1/5ppp/8/3r4/8/8/3Q1PPP/6K1 w - - 0 24", line=("d2d5", "d8d5"))
    assert "24. Qxd5 Rxd5. The line stops in the middle of an exchange, so material is not counted." in text


@pytest.mark.parametrize("fields, words", [
    (dict(mate=4), "24. Qxd5 g6. From the start of this line, the player can force checkmate in 4 moves."),
    (dict(mate=-4), "24. Qxd5 g6. From the start of this line, the opponent can force checkmate in 4 moves."),
    (dict(reply_mate=5), "24. h3 Rxd2 25. Kh2. After 24. h3, the opponent can force checkmate in 5 moves."),
    (dict(reply_mate=-1), "24. h3 Rxd2 25. Kh2. After 24. h3, the player can force checkmate in 1 move."),
])
def test_a_forced_mate_is_named_even_if_the_line_does_not_reach_it(fields, words):
    assert words in sheet(**fields)


def test_a_move_as_good_as_the_best_has_no_better_one():
    text = sheet(played="Qa5", win_before=95.0, loss=0.2, cause=None, reply=("d5a5", "g1f1"))
    assert "Played: 24. Qa5, as good as Stockfish's choice." in text
    assert "Better" not in text and "Cause" not in text and "to find" not in text


def test_draws_are_named():
    stalemate = sheet(fen="7k/8/6K1/8/8/8/8/5Q2 w - - 0 24", best="Qf8#", best_uci="f1f8", line=("f1f8",), played="Qf7", reply=())
    assert "24. Qf7. That is stalemate, a draw." in stalemate
    back_and_forth = ("g8f8", "h1g1", "f8g8", "g1h1")
    repetition = sheet(played="Kh1", win_before=95.0, loss=45.0, reply=back_and_forth)
    assert "The line comes back to an earlier position: a draw by repetition." in repetition
    winning = sheet(played="Kh1", win_before=95.0, loss=5.0, cause=None, reply=back_and_forth)
    assert "draw" not in winning.split("## Rules")[0]


def test_the_reader_is_told_that_lines_stop_early():
    assert "The lines stop early" in sheet().split("## Rules")[1]


def game(moves):
    return replace(GAME, pgn=f"{moves} *")


def test_the_last_move_of_the_opponent_and_what_it_took():
    fen = "rnb1kbnr/ppp1pppp/8/3q4/8/8/PPPP1PPP/RNBQKBNR w KQkq - 0 3"
    text = sheet(game=game("1. e4 d5 2. exd5 Qxd5"), ply=4, fen=fen, best="Nc3", best_uci="b1c3", line=("b1c3",), reply=("d5e4",))
    assert "- The opponent's last move: 2... Qxd5, taking a pawn." in text
    assert "in check" not in text
    text = sheet(game=game("1. e4 d5"), ply=2, fen="rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                 best="exd5", best_uci="e4d5", line=("e4d5",), reply=("d5e4",))
    assert "- The opponent's last move: 1... d5." in text


def test_the_last_move_took_en_passant():
    fen = "rnbqkbnr/ppp1p1pp/3P1p2/8/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3"
    text = sheet(game=game("1. e4 f6 2. e5 d5 3. exd6"), ply=5, fen=fen, played="a6", best="exd6", best_uci="e7d6",
                 line=("e7d6",), reply=("d6e7",))
    assert "- The opponent's last move: 3. exd6, taking a pawn." in text


def test_the_first_move_of_a_game_follows_nothing():
    text = sheet(game=game("1. e4"), ply=0, fen=chess.STARTING_FEN, played="e4", best="e4", best_uci="e2e4", loss=0.0,
                 win_before=52.0, cause=None, line=("e2e4",), reply=("e7e5",))
    assert "last move" not in text


def test_a_check_and_the_only_legal_move():
    fen = "8/8/8/8/8/1k6/7r/K7 w - - 0 24"
    text = sheet(fen=fen, played="Kb1", best="Kb1", best_uci="a1b1", loss=0.0, win_before=2.0, cause=None, line=("a1b1",),
                 reply=("h2h1",))
    assert "Played: 24. Kb1, the only legal move." in text
    assert "best move" not in text.split("## Rules")[0]
    text = sheet(fen="4r1k1/8/8/8/8/8/3Q4/4K3 w - - 0 24", best="Kd1", best_uci="e1d1", played="Kf1", line=("e1d1",),
                 reply=("g8g7",))
    assert "The player is in check." in text


@pytest.mark.parametrize(
    "fen, words",
    [
        (FEN, "the player is 4 pawns' worth ahead"),
        ("6k1/5ppp/8/3r4/8/8/6PP/6K1 w - - 0 24", "the player is 6 pawns' worth behind"),
        ("6k1/5ppp/8/8/8/8/4PPPP/6K1 w - - 0 24", "the player is 1 pawn's worth ahead"),
        ("6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 24", "level"),
    ],
)
def test_the_material_before_the_move(fen, words):
    text = sheet(fen=fen, played="h3", best="Kf1", best_uci="g1f1", line=("g1f1",), reply=("g8f8",))
    assert f"- Material before the move: {words}." in text


def test_taking_back_with_the_wrong_piece_is_not_called_not_taking_back():
    fen = "6k1/8/2P1N3/3pn3/2R1p1p1/3r2P1/5PK1/4R3 b - - 0 42"
    moves = dict(fen=fen, best="Nxc4", best_uci="e5c4", line=("e5c4",), reply=("c6c7",), cause=Cause("missed_recapture"))
    assert "- Cause: Took back with the wrong piece" in sheet(played="dxc4", **moves)
    assert "- Cause: Did not take back" in sheet(played="Kh7", **moves)


def test_the_rules_say_what_may_be_read_from_the_board():
    rules = sheet().split("## Rules")[1]
    assert "which piece attacks, guards or blocks another" in rules
    assert "If the move was the best or as good" in rules
    assert "without naming a kind" in rules
    assert "not what happened in the game" in rules
