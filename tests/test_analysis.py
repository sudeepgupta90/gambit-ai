import threading
from pathlib import Path
from unittest.mock import ANY

import chess
import chess.engine
import pytest

from gambit_ai.analysis import LINE_PLIES, MIN_PLIES, Engine, analyse_games, evaluate_game, ply_count, settings_key, settled_at
from gambit_ai.chesscom import Game
from gambit_ai.stockfish import find_stockfish
from gambit_ai.store import PositionEval, Store

STOCKFISH = find_stockfish(None, Path(__file__).parents[1])
ITALIAN = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d3 d6"
SICILIAN = "1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6"
QUEENS = "1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O"
LONG = ITALIAN + " 6. O-O O-O 7. Re1 a6 8. Bb3 Ba7 9. h3 h6 10. Nbd2 Re8"


def game(number=1, pgn=ITALIAN, player_is_white=True):
    return Game(
        id=f"https://www.chess.com/game/live/{number}",
        end_time=1798600000,
        time_class="rapid",
        time_control="900+10",
        player_is_white=player_is_white,
        player_rating=1000,
        opponent_rating=1010,
        player_result="win",
        opening="Italian Game",
        pgn=pgn,
    )


class FakeEngines:
    """Stands in for the Engine class; `score(board, depth)` decides every answer."""

    def __init__(self, score=lambda board, depth: (0, None)):
        self.score = score
        self.calls = []  # (board, depth)
        self.opened = 0
        self.closed = 0
        self.on_close = lambda: None

    def __call__(self, path):
        engines = self

        class Fake:
            name = "Fake 1"
            is_open = True

            def __enter__(self):
                engines.opened += 1
                return self

            def __exit__(self, *exc_info):
                if self.is_open:
                    self.is_open = False
                    engines.closed += 1
                    engines.on_close()

            def evaluate(self, board, depth):
                engines.calls.append((board.copy(), depth))
                return engines.score(board, depth)

        return Fake()

    def plies(self, depth):
        return [board.ply() for board, searched in self.calls if searched == depth]


def scores(table):
    """cp by (ply, depth); 0 everywhere else."""
    return lambda board, depth: (table.get((board.ply(), depth), 0), None)


def analyse(games, store, engines, **options):
    return analyse_games(games, store, "stockfish", options.pop("workers", 1), engine_factory=engines, **options)


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "gambit.db") as store:
        yield store


def test_settings_key():
    assert settings_key("Stockfish 19") == "Stockfish 19 12/16"


def test_ply_count():
    assert ply_count(game()) == MIN_PLIES


def test_only_costly_moves_are_searched_deeper():
    engines = FakeEngines(scores({(3, 12): 300, (4, 12): -300, (2, 16): 20, (3, 16): 250}))
    evals = evaluate_game(game(), engines("").evaluate)
    assert engines.plies(12) == list(range(11))
    assert engines.plies(16) == [2, 3]
    assert evals[2:4] == [PositionEval(2, 16, 20, None), PositionEval(3, 16, 250, None)]
    assert [e.depth for e in evals] == [12, 12, 16, 16] + [12] * 7


@pytest.mark.parametrize("player_is_white", [True, False])
def test_both_players_costly_moves_are_searched_deeper(player_is_white):
    # Black's first reply gives White +300, and White keeps it on the next move.
    engines = FakeEngines(scores({(2, 12): 300, (3, 12): -300}))
    evaluate_game(game(player_is_white=player_is_white), engines("").evaluate)
    assert engines.plies(16) == [1, 2]


@pytest.mark.parametrize("deep_best, second", [
    ("g1f3", 40),  # same best move: keep the quick search's second-best score
    ("f1c4", 90),  # the old best move is now the second-best
    ("b1c3", 60),  # and it cannot score more than the best
])
def test_the_second_best_score_comes_from_the_quick_search(deep_best, second):
    def evaluate(board, depth):
        if depth == 16:
            return {"g1f3": 95, "f1c4": 95, "b1c3": 60}[deep_best], deep_best, (deep_best,), None, None
        return {2: 90, 3: 300, 4: -300}.get(board.ply(), 0), "g1f3" if board.ply() == 2 else None, (), None, 40

    played = game(pgn="1. e4 e5 2. d4 exd4 3. c3 d5 4. cxd4 dxe4 5. Bc4 Nf6")
    assert evaluate_game(played, evaluate)[2].second == second


def test_playing_the_best_move_is_not_searched_deeper():
    def score(board, depth):
        if board.ply() < 3:
            return 0, "g1f3"  # 2. Nf3, after which Black stays on top
        return (300 if board.turn == chess.BLACK else -300), "g1f3"

    engines = FakeEngines(score)
    evaluate_game(game(), engines("").evaluate)
    assert engines.plies(16) == []


@pytest.mark.parametrize("pgn, final_cp", [
    ("1. f3 e5 2. g4 Qh4#", -10000),
    ('[SetUp "1"]\n[FEN "7k/8/5QK1/8/8/8/8/8 w - - 0 1"]\n\n1. Qf7', 0),
])
def test_finished_positions_do_not_use_the_engine(pgn, final_cp):
    engines = FakeEngines()
    evals = evaluate_game(game(pgn=pgn), engines("").evaluate)
    assert evals[-1] == PositionEval(len(evals) - 1, 0, final_cp, None)
    assert not any(board.is_game_over() for board, _ in engines.calls)


def test_games_are_stored_and_not_analysed_again(store):
    engines, progress = FakeEngines(), []
    games = [game(1), game(2, SICILIAN)]
    assert analyse(games, store, engines, workers=2, progress=lambda *p: progress.append(p)) == {}
    assert progress == [(1, 2), (2, 2)]
    assert len(store.evals(games[0].id, "Fake 1 12/16")) == 11
    assert engines.opened == engines.closed

    engines.calls.clear()
    progress.clear()
    assert analyse(games, store, engines, progress=lambda *p: progress.append(p)) == {}
    assert (engines.calls, progress) == ([], [])


def test_finished_games_are_kept_when_interrupted(store):
    def interrupt_second(board, depth):
        if board.move_stack[:2] == [chess.Move.from_uci("e2e4"), chess.Move.from_uci("c7c5")]:
            raise KeyboardInterrupt
        return 0, None

    games = [game(1), game(2, SICILIAN)]
    with pytest.raises(KeyboardInterrupt):
        analyse(games, store, FakeEngines(interrupt_second))
    assert store.evals(games[0].id, "Fake 1 12/16")
    assert store.evals(games[1].id, "Fake 1 12/16") is None

    engines = FakeEngines()
    analyse(games, store, engines)
    assert len(engines.calls) == 11
    assert store.evals(games[1].id, "Fake 1 12/16")


def test_interrupt_closes_running_engines_and_cancels_queued_games(store):
    searching, closed = threading.Event(), threading.Event()

    def block_queens(board, depth):
        if board.move_stack[:1] == [chess.Move.from_uci("d2d4")]:
            searching.set()
            assert closed.wait(5), "the running engine was never closed"
            raise chess.engine.EngineTerminatedError
        assert not closed.is_set(), "a queued game was started"
        return 0, None

    def on_close():
        if threading.current_thread() is threading.main_thread():
            closed.set()

    def interrupt(done, total):
        assert searching.wait(5)
        raise KeyboardInterrupt

    engines = FakeEngines(block_queens)
    engines.on_close = on_close
    games = [game(1), game(2, QUEENS), game(3, SICILIAN)]
    with pytest.raises(KeyboardInterrupt):
        analyse(games, store, engines, progress=interrupt)
    assert engines.opened == engines.closed == 3  # one for the name, two for games
    assert store.evals(games[0].id, "Fake 1 12/16")
    assert store.evals(games[2].id, "Fake 1 12/16") is None


def test_one_bad_game_does_not_stop_the_rest(store):
    def fail_sicilian(board, depth):
        if board.move_stack[1:2] == [chess.Move.from_uci("c7c5")]:
            raise chess.engine.EngineTerminatedError("boom")
        return 0, None

    games = [game(1), game(2, SICILIAN), game(3, QUEENS)]
    assert analyse(games, store, FakeEngines(fail_sicilian)) == {games[1].id: "boom"}
    assert [store.evals(g.id, "Fake 1 12/16") is not None for g in games] == [True, False, True]


@pytest.mark.parametrize("pgn", ["", "1. e4 e5 2. Ke3 Nc6"])
def test_unreplayable_games_fail(store, pgn):
    games = [game(1, pgn), game(2)]
    assert list(analyse(games, store, FakeEngines())) == [games[0].id]
    assert store.evals(games[0].id, "Fake 1 12/16") is None
    assert store.evals(games[1].id, "Fake 1 12/16")


def test_short_games_are_skipped(store):
    engines, progress = FakeEngines(), []
    short = game(pgn="1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d3")
    assert ply_count(short) == MIN_PLIES - 1
    assert analyse([short], store, engines, progress=lambda *p: progress.append(p)) == {}
    assert (engines.calls, progress) == ([], [])


needs_stockfish = pytest.mark.skipif(STOCKFISH is None, reason="no Stockfish binary")


@pytest.mark.engine
@needs_stockfish
def test_real_stockfish_is_repeatable():
    def evaluate():
        with Engine(str(STOCKFISH)) as engine:
            return evaluate_game(game(pgn=LONG), engine.evaluate)

    first = evaluate()
    assert len(first) == 21
    assert first == evaluate()


@pytest.mark.engine
@needs_stockfish
@pytest.mark.parametrize("fen, expected", [
    ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", (10000, "a1a8", ("a1a8",), 1, ANY)),  # mates
    ("7k/R7/8/8/8/8/8/1R4K1 b - - 0 1", (-10000, "h8g8", ("h8g8", "b1b8"), -1, None)),  # gets mated
    ("R5k1/5ppp/8/8/8/8/8/6K1 b - - 0 1", (-10000, None, (), None, None)),  # is mated
    ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", (0, None, (), None, None)),  # stalemate
    ("7k/8/6K1/8/8/8/8/8 b - - 0 1", (0, None, (), None, None)),  # bare kings
])
def test_real_stockfish_scores(fen, expected):
    with Engine(str(STOCKFISH)) as engine:
        assert engine.name.startswith("Stockfish")
        assert engine.evaluate(chess.Board(fen), 12) == expected


@pytest.mark.engine
@needs_stockfish
def test_interrupting_real_stockfish_does_not_hang(store):
    def interrupt(done, total):
        raise KeyboardInterrupt

    games = [game(1), game(2, LONG), game(3, QUEENS)]
    with pytest.raises(KeyboardInterrupt):
        analyse_games(games, store, str(STOCKFISH), 2, progress=interrupt)
    # Each engine's thread lasts as long as its process.
    for thread in threading.enumerate():
        if thread.name.startswith("SimpleEngine"):
            thread.join(5)
            assert not thread.is_alive()


@pytest.mark.engine
@needs_stockfish
def test_real_stockfish_gives_a_playable_line():
    with Engine(str(STOCKFISH)) as engine:
        cp, best, line, mate, second = engine.evaluate(chess.Board(), 12)
    assert mate is None and second <= cp and line[0] == best and 4 <= len(line) <= LINE_PLIES
    board = chess.Board()
    for move in line:
        board.push_uci(move)  # raises if illegal


@pytest.mark.engine
@needs_stockfish
def test_real_stockfish_scores_the_second_best_move():
    # Only Qxd5 wins the queen; the next best move keeps the game level.
    with Engine(str(STOCKFISH)) as engine:
        cp, best, _, _, second = engine.evaluate(chess.Board("6k1/5ppp/8/3q4/8/8/3Q1PPP/6K1 w - - 0 1"), 12)
    assert best == "d2d5" and cp > 500 > second


@pytest.mark.parametrize("best_moves, best, settled", [
    ({1: "a", 2: "a", 3: "a"}, "a", 1),
    ({1: "a", 2: "b", 3: "a"}, "a", 3),
    ({1: "b", 2: "a", 3: "a"}, "a", 2),
    ({1: "a", 2: "a", 3: "b"}, "a", None),
    ({}, "a", None),
])
def test_the_depth_from_which_the_best_move_stays(best_moves, best, settled):
    assert settled_at(best_moves, best) == settled


@pytest.mark.skipif(STOCKFISH is None, reason="needs Stockfish")
def test_settling_does_not_depend_on_earlier_searches():
    board = chess.Board("3r1rk1/pp3pbp/6p1/Q1p1q3/2P1P3/1P1p2P1/P4PBP/3RR1K1 b - - 0 20")
    with Engine(str(STOCKFISH)) as engine:
        engine.evaluate(board, 14)
        after_a_deep_search = engine.settles_at(board, "d3d2")
    with Engine(str(STOCKFISH)) as engine:
        alone = engine.settles_at(board, "d3d2")
    assert alone == after_a_deep_search
    assert alone > 5  # with a memory of the deep search it would be found almost at once


# At depth 16 the position after 2. Nf3 looks better for Black, which makes the good 2... Nc6 look costly.
RIPPLE = {(2, 12): 300, (3, 16): 300, (4, 16): -300}


def test_a_deeper_score_never_stands_next_to_a_quick_one_at_a_costly_move():
    engines = FakeEngines(scores(RIPPLE))
    evals = evaluate_game(game(), engines("").evaluate)
    assert engines.plies(16) == [1, 2, 3, 4]
    assert evals[4].cp == -300  # so Black's move, from +300 to -(-300), lost nothing


def test_stored_games_get_the_deeper_searches_they_lack(store):
    played = game()
    whole = evaluate_game(played, FakeEngines(scores(RIPPLE))("").evaluate)
    lacking = [PositionEval(4, 12, 0, None) if e.ply == 4 else e for e in whole]
    store.save_evals(played.id, "Fake 1 12/16", lacking)

    engines = FakeEngines(scores(RIPPLE))
    analyse([played], store, engines)
    assert [(board.ply(), depth) for board, depth in engines.calls] == [(4, 16)]
    assert store.evals(played.id, "Fake 1 12/16") == whole

    engines.calls.clear()
    analyse([played], store, engines)
    assert engines.calls == []
