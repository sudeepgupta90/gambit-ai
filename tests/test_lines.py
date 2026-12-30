import chess

from gambit_ai.chesscom import Game
from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.lines import Line, common_line, find_leaks
from gambit_ai.openings import Opening


def played(number, moves, losses=None, white=True, result="win", best="a3"):
    """A game from its moves. `losses` maps the player's plies to win chance lost."""
    game = Game(
        id=f"https://www.chess.com/game/live/{number}", end_time=number, time_class="rapid", time_control="600",
        player_is_white=white, player_rating=1000, opponent_rating=1000, player_result=result, opening="x", pgn="",
    )
    board = chess.Board()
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
    assert (leak.moves, leak.reached, leak.costly, leak.average_loss) == ("1. e4 e5", 3, 2, 7.0)
    assert (leak.played, leak.played_count, leak.better) == ("Bc4", 2, "a3")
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


def test_common_line_follows_the_most_played_moves_while_five_games_remain():
    games = [played(n, "e4 e5 Nf3 Nc6 Bc4", result="win" if n < 3 else "resigned") for n in range(5)]
    games += [played(n, "e4 e5 Nf3 d6 d4") for n in range(5, 9)]
    assert common_line(games) == Line("1. e4 e5 2. Nf3 Nc6 3. Bc4", 5, 0.6)
    assert common_line(games[1:]) == Line("1. e4 e5 2. Nf3", 8, 0.75)


def test_common_line_stops_at_move_eight_and_needs_five_games():
    long = "Nf3 Nf6 Ng1 Ng8 " * 6
    assert common_line([played(n, long) for n in range(5)]).moves.endswith("8. Ng1 Ng8")
    assert common_line([played(n, long) for n in range(4)]) is None
