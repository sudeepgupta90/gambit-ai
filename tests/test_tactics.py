import chess
import pytest

from gambit_ai.store import PositionEval
from gambit_ai.tactics import LONG_MATE, Cause, chance, diagnose

FORK = "r3k3/8/8/1N6/8/8/8/6K1 w - - 0 1"
FORK_LINE = "b5c7 e8d7 c7a8 d7c6"


def evaluation(line="", cp=0, mate=None, second=None):
    """An evaluation with a line such as 'e2e4 e7e5'."""
    moves = tuple(line.split())
    return PositionEval(0, 16, cp, moves[0] if moves else None, moves, mate, second)


def cause(fen, move, best_line, reply_line, mate=None, reply_mate=None, taken=None, cp=0, reply_cp=0, second=None):
    """Diagnose `move`. The lines must be legal, so a typo cannot pass for a result."""
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(move)
    for start, line in ((board, best_line), (after, reply_line)):
        replay = start.copy()
        for uci in line.split():
            replay.push_uci(uci)
    before, after = evaluation(best_line, cp, mate, second), evaluation(reply_line, reply_cp, reply_mate)
    return diagnose(board, chess.Move.from_uci(move), before, after, taken)


@pytest.mark.parametrize("name, fen, line", [
    ("fork", FORK, FORK_LINE),
    ("skewer", "8/8/8/4k2q/8/8/8/R5K1 w - - 0 1", "a1a5 e5e6 a5h5 e6f6"),
    ("discovered attack", "3q2k1/7p/8/8/8/3B4/8/3R2K1 w - - 0 1", "d3h7 g8h7 d1d8 h7g6"),
    ("pin", "4k3/p3n3/8/3P4/8/8/8/4R1K1 w - - 0 1", "d5d6 a7a6 d6e7 a6a5"),
    ("promotion", "7k/8/P7/8/8/8/8/K7 w - - 0 1", "a6a7 h8g7 a7a8q g7f6"),
    # The first check only leads the knight to the fork.
    ("fork", "r7/4k3/8/8/8/2N5/8/6K1 w - - 0 1", "c3d5 e7d7 d5b6 d7c7 b6a8 c7b7"),
    ("trapped piece", "n7/7k/2K5/8/8/8/8/1R6 w - - 0 1", "b1b8 h7g7 b8a8 g7f6"),
    # The knight on f6 guards d5. It is taken in one case and driven away in the other.
    ("removing the defender", "6k1/6p1/5n2/3r4/8/2N5/8/5RK1 w - - 0 1", "f1f6 g7f6 c3d5 g8f7"),
    ("removing the defender", "6k1/8/5n2/3b4/6P1/8/8/3R2K1 w - - 0 1", "g4g5 f6h7 d1d5 h7f8"),
])
def test_missed_tactics_are_named(name, fen, line):
    board = chess.Board(fen)
    quiet = next(m for m in board.legal_moves if m.from_square == board.king(chess.WHITE))
    assert cause(fen, quiet.uci(), line, "") == Cause("missed_tactic", name)


def test_a_less_valuable_piece_in_front_is_not_a_skewer():
    # The knight on b7 was not forced to move off the line and give up the queen.
    fen = "1q4k1/1n6/8/3P4/8/8/8/R5K1 w - - 0 1"
    line = "a1b1 b7d6 b1b8 g8g7"
    assert cause(fen, "g1h1", line, "").tactic != "skewer"


def test_a_tactic_set_up_later_in_the_line_is_not_named():
    line = "g1f1 h7h6 " + FORK_LINE
    assert cause("r3k3/7p/8/1N6/8/8/8/6K1 w - - 0 1", "g1h1", line, "") == Cause("missed_tactic", None)


def test_a_piece_that_can_get_away_is_not_trapped():
    fen = "n7/7k/8/8/8/8/8/1R4K1 w - - 0 1"  # nothing guards c7
    assert cause(fen, "g1f1", "b1b8 h7g7 b8a8 g7f6", "") == Cause("missed_tactic", None)


def test_a_piece_with_a_second_defender_has_not_lost_its_defender():
    fen = "3r2k1/6p1/5n2/3q4/8/2N5/8/5RK1 w - - 0 1"  # the rook guards d5 too
    assert cause(fen, "g1h2", "f1f6 g7f6 c3d5 d8d5 g1f2", "") == Cause("missed_tactic", None)


def test_a_defender_that_leaves_by_itself_was_not_removed():
    fen = "6k1/8/5n2/3b4/8/8/P7/3R2K1 w - - 0 1"
    assert cause(fen, "g1f1", "a2a3 f6h7 d1d5 h7f8", "") == Cause("missed_tactic", None)


def test_newer_names_are_not_used_for_chances():
    line = "b1b8 h7g7 b8a8 g7f6"
    assert find("n7/7k/2K5/8/8/8/8/1R6 w - - 0 1", line, cp=500, second=0) == "other tactic"


def test_allowing_a_tactic():
    fen = "r3k3/7p/8/1N6/8/8/8/6K1 b - - 0 1"
    assert cause(fen, "h7h6", "e8d7 g1f2", FORK_LINE) == Cause("allowed_tactic", "fork")


def test_leaving_a_piece_undefended():
    fen = "3r2k1/8/8/8/3N4/4P3/8/6K1 w - - 0 1"
    assert cause(fen, "e3e4", "g1f2 g8f7", "d8d4 g1f2") == Cause("hanging")


def test_letting_a_pawn_promote_is_not_leaving_a_piece_hanging():
    fen = "8/6k1/8/8/8/8/K3p2R/8 w - - 0 1"
    assert cause(fen, "h2h3", "h2e2 g7g6", "e2e1q a2b2") == Cause("allowed_tactic", "promotion")


def test_a_pawn_that_takes_a_piece_and_promotes_took_what_was_hanging():
    fen = "8/6k1/8/8/8/8/K3p2R/3R4 w - - 0 1"
    assert cause(fen, "h2h3", "h2e2 g7g6", "e2d1q a2b2") == Cause("hanging")


def test_missing_a_free_piece():
    fen = "6k1/8/8/3n4/8/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1f1", "d1d5 g8f7", "d5f6 f1g1") == Cause("missed_material")


def test_a_free_piece_is_free_even_if_the_opponent_grabs_something_elsewhere():
    # White takes the knight on g4, and only then does Black take the pawn on f2.
    fen = "6k1/8/5q2/8/6n1/8/4QP2/2K5 w - - 0 1"
    assert cause(fen, "c1b1", "e2g4 g8h8 c1b1 f6f2 g4c8 h8g7", "g8h8") == Cause("missed_material")
    assert cause(fen, "c1b1", "e2g4 f6g7 g4g7 g8g7 f2f3", "g8h8") == Cause("missed_material")


def test_a_hanging_piece_is_hanging_even_if_the_player_grabs_something_elsewhere():
    fen = "6k1/8/5q2/8/6n1/8/4QP2/2K5 b - - 0 1"
    assert cause(fen, "g8h8", "f6g5 c1b1 g8h8", "e2g4 f6f2 g4c8 h8g7") == Cause("hanging")


def test_when_both_sides_of_the_choice_matter_the_larger_one_is_the_cause():
    # The move loses a knight, but the best move would have won a rook.
    fen = "3r2k1/8/8/8/3N3r/6P1/8/6K1 w - - 0 1"
    assert cause(fen, "g1f1", "g3h4 g8h8 d4e2", "d8d4 f1e1 g8g7") == Cause("missed_material")


def test_a_defended_pawn_is_not_a_target_for_a_king():
    fen = "7k/8/8/4p3/2np4/8/2K5/8 w - - 0 1"
    assert cause(fen, "c2b1", "c2d3 h8g8 d3c4 g8g7", "") == Cause("missed_tactic", None)


def test_defended_pieces_of_equal_value_are_not_fork_targets():
    fen = "7k/1p3p2/2n1n3/8/8/1N6/8/7K w - - 0 1"  # b7 and f7 defend the knights
    assert cause(fen, "h1g1", "b3d4 b7b5 d4c6 h8g8", "") == Cause("missed_tactic", None)


def test_a_fork_must_win_one_of_its_targets():
    # The knight hits the queen and the rook, but takes the defended knight instead.
    fen = "7k/1p6/2n5/1r3q2/8/1N6/8/7K w - - 0 1"
    assert cause(fen, "h1g1", "b3d4 h8g8 d4c6 g8h7", "") == Cause("missed_tactic", None)


def test_a_quiet_move_elsewhere_is_not_a_discovered_attack():
    fen = "6k1/8/8/3n4/8/8/P7/3R3K w - - 0 1"
    assert cause(fen, "h1g1", "a2a3 g8g7 d1d5 g7g6", "") == Cause("missed_tactic", None)


def test_a_pawn_on_each_side_of_the_choice_is_not_a_tactic():
    # The best move wins a pawn and the move played loses one.
    fen = "6k1/8/8/3p4/7r/7P/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1f1", "d1d5 h4h8 g1g2", "h4h3 f1g2 h3h8") == Cause("lost_pawn")


def test_a_capture_on_another_square_is_not_taking_back():
    fen = "6k1/8/8/3b4/8/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1h2", "d1d5 g8f7", "d5f7 h2g1", taken=("a1", 3)) == Cause("missed_material")


def test_a_piece_that_steps_into_the_line_is_not_a_discovered_attack():
    fen = "r5k1/8/8/8/8/3B4/6PP/3R2K1 w - - 0 1"
    assert cause(fen, "g1f1", "d3e4 a8d8 d1d8 g8f7", "") == Cause("missed_tactic", None)

def test_a_capture_that_is_answered_on_the_same_square_is_not_free():
    # Rxd5 exd5 and the queen then wins the rook on a8: material comes only later.
    fen = "r5k1/8/4p3/3n4/4Q3/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1h1", "d1d5 e6d5 e4d5 g8g7 d5a8 g7f6", "g8g7").key == "missed_tactic"


def test_material_that_was_lost_anyway_is_not_blamed_on_the_move():
    fen = "3r2k1/8/8/8/3N4/8/8/6K1 w - - 0 1"
    assert cause(fen, "g1h1", "g1f1 d8d4 f1e2", "d8d4 h1g2") == Cause("no_material")


def test_not_taking_back():
    # Black has just taken a knight on d5, and White can retake.
    fen = "3r2k1/8/8/3b4/8/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1h2", "d1d5 d8d5 g1f1", "d5f7 h2g1", taken=("d5", 3)).key == "no_material"
    fen = "6k1/8/8/3b4/8/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1h2", "d1d5 g8f7", "d5f7 h2g1", taken=("d5", 3)) == Cause("missed_recapture")
    assert cause(fen, "g1h2", "d1d5 g8f7", "d5f7 h2g1", taken=("d5", 1)) == Cause("missed_material")


def test_mates():
    fen = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    assert cause(fen, "g1f1", "a1a8", "h7h6", mate=1) == Cause("missed_mate")
    assert cause(fen, "g1f1", "a1a8", "h7h6", mate=1, reply_mate=-3).key != "missed_mate"  # still mating
    fen = "r5k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    assert cause(fen, "a1b1", "a1a8", "a8a1", reply_mate=2) == Cause("allowed_mate")


def test_missed_pawn_break():
    fen = "6k1/8/2p5/8/3P4/8/8/6K1 w - - 0 1"
    assert cause(fen, "g1f1", "d4d5 g8f7", "g8f7 f1e2") == Cause("missed_break")


ROOK_HITS_A2 = "6k1/8/8/8/r7/8/P4PPP/1R4K1 w - - 0 1"
ROOK_HITS_A7 = "6k1/p4ppp/8/8/R7/8/5PPP/6K1 w - - 0 1"


def test_losing_a_pawn():
    assert cause(ROOK_HITS_A2, "h2h3", "b1a1 g8g7", "a4a2 g1h2", reply_cp=150) == Cause("lost_pawn")


def test_missing_a_free_pawn():
    assert cause(ROOK_HITS_A7, "h2h3", "a4a7 g7g6", "a7a5 g1h2", cp=150) == Cause("missed_pawn")


def test_a_pawn_is_not_the_reason_when_far_more_was_lost():
    lost = ROOK_HITS_A2, "h2h3", "b1a1 g8g7", "a4a2 g1h2"
    assert cause(*lost, reply_cp=250) == Cause("lost_pawn")
    assert cause(*lost, reply_cp=251) == Cause("pawn")
    missed = ROOK_HITS_A7, "h2h3", "a4a7 g7g6", "a7a5 g1h2"
    assert cause(*missed, cp=450) == Cause("missed_pawn")
    assert cause(*missed, cp=451) == Cause("pawn")


def test_a_pawn_that_changes_hands_late_in_the_line_is_not_named():
    waiting = "g8h8 g1h1 h8g8 h1g1 "
    assert cause(ROOK_HITS_A2, "h2h3", "b1a1 g8g7", waiting + "a4a2 g1h2") == Cause("lost_pawn")
    assert cause(ROOK_HITS_A2, "h2h3", "b1a1 g8g7", waiting + "g8h8 g1h1 a4a2 h1g1") == Cause("pawn")


def test_a_pawn_that_the_best_move_loses_too_is_not_the_reason():
    fen = "6k1/8/8/8/r7/8/PP3PPP/6K1 w - - 0 1"
    assert cause(fen, "h2h3", "g1f1 a4a2 h2h3", "a4a2 g1h1 g8h8 h1g1 h8g8 g1h1 a2b2 h1g1") == Cause("pawn")


def test_giving_a_rook_for_a_knight_is_not_losing_a_pawn():
    # White takes the knight, loses the rook, and wins a pawn back.
    fen = "5k2/p7/8/2Np4/4n3/8/8/4R1K1 w - - 0 1"
    assert cause(fen, "e1e4", "g1g2 f8f7", "d5e4 g1g2 f8f7 c5e4 a7a6") == Cause("pawn")


def test_a_pawn_that_was_not_taken_back_is_lost():
    # Black has just taken a pawn on a5.
    fen = "6k1/8/8/r7/8/8/5PPP/R5K1 w - - 0 1"
    assert cause(fen.replace("r7", "p7"), "h2h3", "a1a5 g8g7", "a5a4 g1h2", taken=("a5", 1)) == Cause("lost_pawn")


def test_missing_an_en_passant_capture():
    fen = "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"
    assert cause(fen, "e1e2", "e5d6 e8f7 e1e2", "e8e7 e2e3") == Cause("missed_pawn")


TWO_ROOKS = "7r/p5k1/8/2p5/R1R4P/8/8/6K1 w - - 0 1"


def test_taking_the_wrong_pawn_is_not_missing_one():
    assert cause(TWO_ROOKS, "c4c5", "a4a7 g7g6 g1g2", "h8h4 g1g2") == Cause("pawn")


def test_a_pawn_that_is_won_for_good_only_late_in_the_line_is_not_named():
    line = "a4a7 g7g6 g1g2 h8h4 g2g3 h4h8 c4c5 g6f6"
    assert cause(TWO_ROOKS, "g1h1", line, "a7a6 h1g1") == Cause("pawn")


def test_a_quiet_move_that_wins_a_pawn_must_be_clearly_best():
    line = "a4a5 g8h8 a5d5 h8g8"
    fen = "6k1/5ppp/8/3p4/R7/8/5PPP/6K1 w - - 0 1"
    reply = "d5d4 g1h2"
    assert cause(fen, "h2h3", line, reply, cp=150, second=50) == Cause("missed_pawn")
    assert cause(fen, "h2h3", line, reply, cp=150, second=51) == Cause("pawn")
    assert cause(fen, "h2h3", line, reply, cp=150) == Cause("pawn")  # no other legal move to compare with
    assert cause(fen, "h2h3", line, reply, cp=201, second=0) == Cause("pawn")
    later = "g1h1 g8h8 a4a5 h8g8 a5d5 g8h8"
    assert cause(fen, "h2h3", later, reply, cp=150, second=0) == Cause("pawn")


def test_a_line_that_ends_in_the_middle_of_a_trade_is_read_to_the_last_quiet_point():
    # The line stops after Rxd5, before Black can take back.
    fen = "3r2k1/8/8/3n4/8/8/8/3R2K1 w - - 0 1"
    assert cause(fen, "g1f1", "d1d5", "g8f7 f1e2") == Cause("no_material")


def test_stalemating_a_lost_opponent_misses_the_material():
    fen = "7k/5K2/8/6Qp/8/8/8/8 w - - 0 1"
    result = cause(fen, "g5g6", "g5h5", "h5h4", mate=1)
    assert result == Cause("missed_mate")


def find(fen, line, **evaluation_fields):
    return chance(chess.Board(fen), evaluation(line, **evaluation_fields), None)


def test_a_chance_needs_one_clearly_best_move():
    assert find(FORK, FORK_LINE, cp=300, second=0) == "fork"
    assert find(FORK, FORK_LINE, cp=300, second=290) is None
    assert find(FORK, FORK_LINE, cp=300, second=None) is None  # the only legal move takes no skill


def test_a_chance_in_a_lost_position_does_not_count():
    assert find(FORK, FORK_LINE, cp=-300, second=-900) is None
    assert find(FORK, FORK_LINE, cp=-160, second=-900) == "fork"  # 36%, still playable
    assert find(FORK, FORK_LINE, cp=-180, second=-900) is None  # 34%


def test_kinds_of_chance():
    assert find("6k1/8/8/3n4/8/8/8/3R2K1 w - - 0 1", "d1d5 g8f7", cp=600, second=0) == "hanging piece"
    assert find("6k1/P7/8/8/8/8/8/K7 w - - 0 1", "a7a8q g8f7", cp=900, second=0) == "promotion"
    assert find("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", cp=10000, mate=1, second=10000) == "mate in 1"
    assert find("6k1/8/8/3p4/8/8/8/3R2K1 w - - 0 1", "d1d5 g8f7", cp=600, second=0) is None  # only a pawn


def test_long_mates_are_one_kind():
    assert find("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", cp=10000, mate=3) == "mate in 3"
    assert find("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", cp=10000, mate=4) == LONG_MATE
    assert find("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "a1a8", cp=10000, mate=9) == LONG_MATE


def test_taking_back_is_not_a_chance():
    board = chess.Board("6k1/8/8/3b4/8/8/8/3R2K1 w - - 0 1")
    assert chance(board, evaluation("d1d5 g8f7", cp=600, second=0), ("d5", 3)) is None
    assert chance(board, evaluation("d1d5 g8f7", cp=600, second=0), ("d5", 1)) == "hanging piece"
