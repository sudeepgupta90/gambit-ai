import chess

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import common_line, find_leaks
from gambit_ai.openings import Opening


def played(number, moves, losses=None, white=True, result="win", best="a3", start=chess.STARTING_FEN):
    """A game from its moves. `losses` maps the player's plies to win chance lost."""
    game = Game(
        id=f"https://www.chess.com/game/live/{number}", end_time=number, time_class="rapid", time_control="600",
        player_is_white=white, player_rating=1000, opponent_rating=1000, player_result=result, opening="x", pgn="",
    )
    board = chess.Board(start)
    sides = {True: [], False: []}
    for ply, san in enumerate(moves.split()):
        sides[board.turn].append(MoveFact(
            game=game, ply=ply, move_number=board.fullmove_number, played=san, best=best, best_uci="a2a3",
            win_before=50.0, loss=(losses or {}).get(ply, 0.0), cp_loss=0, phase="opening", seconds_spent=None,
            cause=None, chance=None, mate_kept=False, fen=board.fen(),
        ))
        board.push_san(san)
    return GameFacts(game, sides[white], sides[not white], 50.0, True, Opening("Italian Game", None, 1))


def test_a_costly_move_repeated_in_the_same_position_is_a_leak():
    games = [played(1, "e4 e5 Bc4", {2: 8.0}), played(2, "e4 e5 Bc4", {2: 6.0}), played(3, "e4 e5 Nf3")]
    [leak] = find_leaks(games)
    assert (leak.moves, leak.reached, leak.average_loss) == ("1. e4 e5", 3, 7.0)
    assert (leak.played, leak.costly, leak.better) == ("Bc4", 2, "a3")
    assert leak.white and leak.fen.startswith("rnbqkbnr/pppp1ppp/8/4p3/4P3")


def test_a_leak_needs_three_games_and_two_costly_moves():
    costly = {2: 8.0}
    assert find_leaks([played(1, "e4 e5 Bc4", costly), played(2, "e4 e5 Bc4", costly)]) == []
    assert find_leaks([played(1, "e4 e5 Bc4", costly), played(2, "e4 e5 Bc4"), played(3, "e4 e5 Bc4")]) == []
    assert find_leaks([played(n, "e4 e5 Bc4", {2: 4.9}) for n in range(3)]) == []


def test_different_move_orders_reach_the_same_position():
    games = [
        played(1, "d4 d5 c4 e6 Nc3", {4: 9.0}), played(2, "c4 e6 d4 d5 Nc3", {4: 9.0}), played(3, "d4 e6 c4 d5 Nf3"),
    ]
    [leak] = find_leaks(games)
    assert leak.reached == 3
    assert leak.moves == "1. d4 e6 2. c4 d5"  # as in the latest game


def test_the_same_board_with_colours_swapped_is_another_position():
    games = [played(n, "e4 e5 Nf3 Nc6", {3: 9.0}, white=n == 1) for n in range(1, 4)]
    assert find_leaks(games) == []


def test_only_the_first_twelve_moves_count():
    shuffle = "Nf3 Nf6 Ng1 Ng8 " * 6
    assert find_leaks([played(n, shuffle + "e4", {24: 9.0}) for n in range(3)]) == []
    leaks = find_leaks([played(n, shuffle + "e4", {22: 9.0}) for n in range(3)])
    assert len(leaks) == 1


def test_leaks_are_sorted_by_total_loss_and_limited_to_five():
    games = [played(n, "e4 e5 Bc4 Nf6 d3 Nc6 a4 d6 h3 Be7 Nc3 O-O", {p: 5.0 + p for p in range(0, 12, 2)}) for n in range(3)]
    assert [leak.average_loss for leak in find_leaks(games)] == [15.0, 13.0, 11.0, 9.0, 7.0]


def test_black_leaks_show_the_moves_up_to_blacks_turn():
    games = [played(n, "e4 e5 Nf3 f6", {3: 9.0}, white=False) for n in range(3)]
    [leak] = find_leaks(games)
    assert (leak.moves, leak.played, leak.white) == ("1. e4 e5 2. Nf3", "f6", False)


def test_only_the_games_where_the_move_was_costly_are_counted():
    games = [played(1, "e4 e5 Bc4", {2: 8.0}), played(2, "e4 e5 Bc4", {2: 5.0}), played(3, "e4 e5 Bc4", {2: 4.0})]
    [leak] = find_leaks(games)
    assert (leak.costly, leak.average_loss) == (2, 6.5)


def test_different_costly_moves_are_not_a_leak():
    games = [played(1, "e4 e5 Bc4", {2: 8.0}), played(2, "e4 e5 d3", {2: 8.0}), played(3, "e4 e5 Nf3")]
    assert find_leaks(games) == []


def test_a_position_repeated_within_a_game_counts_once():
    twice = "Nf3 Nf6 Ng1 Ng8 Nf3"
    both = {0: 9.0, 4: 7.0}
    assert find_leaks([played(n, twice, both) for n in range(2)]) == []  # reached in two games
    assert find_leaks([played(1, twice, both), played(2, twice), played(3, twice)]) == []  # costly in one
    [leak] = find_leaks([played(n, twice, both) for n in range(3)])
    assert (leak.reached, leak.costly, leak.average_loss) == (3, 3, 9.0)


def test_positions_with_different_castling_rights_are_not_the_same():
    moved_rook = "Nf3 Nf6 Rg1 Ng8 Rh1 Nf6 a4"
    games = [played(1, moved_rook, {6: 9.0}), played(2, "Nf3 Nf6 a4", {2: 9.0}), played(3, "Nf3 Nf6 a3")]
    assert find_leaks(games) == []


def test_positions_with_different_en_passant_rights_are_not_the_same():
    can_take, cannot = "e3 a6 e4 a5 e5 d5 a4", "e3 d6 e4 a5 e5 d5 a4"
    # Both reach the same board, but only the first has just moved its d-pawn two squares.
    boards = [played(1, moves).moves[-1].fen.split() for moves in (can_take, cannot)]
    assert boards[0][0] == boards[1][0] and (boards[0][3], boards[1][3]) == ("d6", "-")
    games = [played(1, can_take, {6: 9.0}), played(2, cannot, {6: 9.0}), played(3, can_take), played(4, cannot)]
    assert find_leaks(games) == []


def test_the_better_move_is_the_engines_choice_in_most_games():
    games = [played(n, "e4 e5 Bc4", {2: 8.0}, best="d4") for n in range(2)]
    games += [played(n, "e4 e5 Nf3", best="Nf3") for n in range(2, 5)]
    [leak] = find_leaks(games)
    assert (leak.played, leak.better) == ("Bc4", "Nf3")


def test_no_leak_without_a_steady_better_move():
    costly = {2: 8.0}
    split = [played(n, "e4 e5 Bc4", costly, best=best) for n, best in enumerate(["d4", "d4", "Nf3", "Nc3"])]
    assert find_leaks(split) == []  # exactly half is not most
    criticised = [played(n, "e4 e5 Bc4", costly, best="d4") for n in range(2)]
    criticised += [played(n, "e4 e5 Bc4", best="Bc4") for n in range(2, 5)]
    assert find_leaks(criticised) == []


def test_a_leak_with_a_larger_total_comes_first():
    games = [played(n, "e4 e5 Bc4", {2: 6.0}) for n in range(5)]
    games += [played(n, "d4 d5 Bg5", {2: 12.0} if n < 7 else {}) for n in range(5, 8)]
    assert [leak.average_loss for leak in find_leaks(games)] == [6.0, 12.0]


def test_a_position_is_listed_once_with_its_costliest_move():
    games = [played(n, "e4 e5 Bc4", {2: 6.0}) for n in range(3)]
    games += [played(n, "e4 e5 a4", {2: 12.0}) for n in range(3, 5)]
    [leak] = find_leaks(games)
    assert (leak.played, leak.costly) == ("a4", 2)


BLACK_FIRST = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def test_numbering_when_black_moves_first():
    games = [played(n, "e5 Nf3 f6", {2: 9.0}, white=False, start=BLACK_FIRST) for n in range(5)]
    assert common_line(games)[0] == "1... e5 2. Nf3 f6"
    [leak] = find_leaks(games)
    assert leak.moves == "1... e5 2. Nf3"


def test_common_line_is_the_longest_one_played_in_five_games():
    games = [played(n, "e4 e5 Nf3 Nc6 Bc4") for n in range(5)]
    games += [played(n, "e4 e5 Nf3 d6 d4") for n in range(5, 9)]
    assert common_line(games) == ("1. e4 e5 2. Nf3 Nc6 3. Bc4", games[:5])
    assert common_line(games[1:]) == ("1. e4 e5 2. Nf3", games[1:])


def test_common_line_does_not_follow_the_commonest_first_move():
    scattered = ["e4 e5 a3", "e4 c5 a3", "e4 e6 a3", "e4 c6 a3", "e4 d5 a3", "e4 d6 a3"]
    games = [played(n, moves) for n, moves in enumerate(scattered)]
    games += [played(n, "d4 d5 c4") for n in range(6, 11)]
    assert common_line(games) == ("1. d4 d5 2. c4", games[6:])


def test_common_line_is_the_most_played_of_its_length():
    games = [played(n, "e4 e5") for n in range(5)] + [played(n, "d4 d5") for n in range(5, 11)]
    assert common_line(games)[0] == "1. d4 d5"


def test_common_line_settles_ties_the_same_way_in_any_order():
    games = [played(n, "e4 e5") for n in range(5)] + [played(n, "d4 d5") for n in range(5, 10)]
    assert common_line(games)[0] == common_line(games[::-1])[0] == "1. d4 d5"


def test_common_line_keeps_different_starting_positions_apart():
    odd = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN1 w Qkq - 0 1"
    games = [played(n, "e4 e5", start=odd if n % 2 else chess.STARTING_FEN) for n in range(8)]
    assert common_line(games) is None


def test_common_line_stops_at_move_eight_and_needs_five_games():
    long = "Nf3 Nf6 Ng1 Ng8 " * 6
    assert common_line([played(n, long) for n in range(5)])[0].endswith("8. Ng1 Ng8")
    assert common_line([played(n, long) for n in range(4)]) is None
