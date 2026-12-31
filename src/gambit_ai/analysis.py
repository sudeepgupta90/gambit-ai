"""Evaluate games with Stockfish."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace

import chess
import chess.engine
import chess.pgn

from gambit_ai.chesscom import Game
from gambit_ai.scoring import win_chance
from gambit_ai.store import PositionEval, Store

DEPTH = 12
DEEP_DEPTH = 16
COSTLY_LOSS = 5  # points of win chance that earn a move a deeper look
MIN_PLIES = 10
MATE_CP = 10000
LINE_PLIES = 12  # half-moves kept of the engine's best line
OPTIONS = {"Threads": 1, "Hash": 64}
SETTLE_DEPTH = 12  # Stockfish rarely changes its mind later about a clearly best move


class Engine:
    """A Stockfish process. Use one per game, so that each starts with a clean hash."""

    def __init__(self, path: str):
        self.engine = chess.engine.SimpleEngine.popen_uci(path)
        try:
            self.engine.configure(OPTIONS)
            self.name = self.engine.id["name"]
        except BaseException:
            self.engine.close()
            raise

    def __enter__(self) -> "Engine":
        return self

    def __exit__(self, *exc_info) -> None:
        # Kills the process without waiting for a search, and is safe to call from another thread.
        self.engine.close()

    def evaluate(
        self, board: chess.Board, depth: int
    ) -> tuple[int, str | None, tuple[str, ...], int | None, int | None]:
        """Return the fields of a PositionEval after its depth."""
        cp = _final_cp(board)
        if cp is not None:
            return cp, None, (), None, None
        # A new `game` makes python-chess send ucinewgame.
        # The second-best move nearly doubles the time, so only the quick search looks for it.
        multipv = 2 if depth == DEPTH else 1
        best, *others = self.engine.analyse(
            board, chess.engine.Limit(depth=depth), multipv=multipv, game=self
        )
        score = best["score"].relative
        line = tuple(move.uci() for move in best.get("pv", [])[:LINE_PLIES])
        second = _cp(others[0]["score"].relative) if others else None
        return _cp(score), line[0] if line else None, line, score.mate(), second


    def settles_at(self, board: chess.Board, best: str) -> int | None:
        """Return the depth from which the engine keeps this move, a measure of how hard it is to find."""
        best_moves = {}
        limit = chess.engine.Limit(depth=SETTLE_DEPTH)
        # Whatever the engine remembers of a deeper search would make the move look easy, hence a new `game`.
        with self.engine.analysis(board, limit, game=object()) as search:
            for info in search:
                if info.get("pv") and "depth" in info and not info.get("lowerbound") and not info.get("upperbound"):
                    best_moves[info["depth"]] = info["pv"][0].uci()
        return settled_at(best_moves, best)


def settled_at(best_moves: dict[int, str], best: str) -> int | None:
    """Return the first depth from which `best` stays the best move, or None if it is not the last one."""
    settled = None
    for depth in sorted(best_moves, reverse=True):
        if best_moves[depth] != best:
            break
        settled = depth
    return settled


def settings_key(engine_name: str) -> str:
    return f"{engine_name} {DEPTH}/{DEEP_DEPTH}"


def ply_count(game: Game) -> int:
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    return 0 if parsed is None else sum(1 for _ in parsed.mainline_moves())


def evaluate_game(game: Game, evaluate, evals: list[PositionEval] | None = None) -> list[PositionEval]:
    """Evaluate every position, then look deeper around both players' costly moves.

    With `evals` from an earlier run, only look deeper where that is still needed.
    """
    parsed = _parse(game)
    board = parsed.board()
    positions = [board.copy()]
    moves = list(parsed.mainline_moves())
    for move in moves:
        board.push(move)
        positions.append(board.copy())

    def search(ply: int, depth: int) -> PositionEval:
        cp = _final_cp(positions[ply])
        if cp is not None:
            return PositionEval(ply, 0, cp, None)
        return PositionEval(ply, depth, *evaluate(positions[ply], depth))

    evals = list(evals) if evals else [search(ply, DEPTH) for ply in range(len(positions))]

    # A deeper score can make the move before or after it look costly, so repeat until nothing new turns up.
    while costly := _quick_around_costly(moves, evals):
        for ply in sorted(costly):
            quick, deep = evals[ply], search(ply, DEEP_DEPTH)
            if quick.second is not None:
                second = quick.second if deep.best == quick.best else quick.cp
                deep = replace(deep, second=min(second, deep.cp))
            evals[ply] = deep
    return evals


def _quick_around_costly(moves: list[chess.Move], evals: list[PositionEval]) -> set[int]:
    """Return the positions before and after costly moves that only had the quick search."""
    costly = set()
    for ply, move in enumerate(moves):
        if move.uci() == evals[ply].best:
            continue
        # The position after the move is scored for the opponent, hence the minus.
        if win_chance(evals[ply].cp) - win_chance(-evals[ply + 1].cp) >= COSTLY_LOSS:
            costly |= {ply, ply + 1}
    return {ply for ply in costly if evals[ply].depth == DEPTH}


def analyse_games(
    games: list[Game],
    store: Store,
    engine_path: str,
    workers: int,
    progress=lambda done, total: None,
    engine_factory=Engine,
) -> dict[str, str]:
    """Evaluate and store the games that need it. Return the games that failed: ID and reason."""
    running = set()
    stopping = threading.Event()

    def engine_name() -> str:
        with engine_factory(engine_path) as engine:
            return engine.name

    def analyse(game: Game, evals: list[PositionEval] | None) -> list[PositionEval]:
        with engine_factory(engine_path) as engine:
            running.add(engine)
            try:
                if stopping.is_set():  # interrupted while this engine was starting
                    raise chess.engine.EngineError("interrupted")
                return evaluate_game(game, engine.evaluate, evals)
            finally:
                running.discard(engine)

    pool = ThreadPoolExecutor(max_workers=workers)
    pending = {}
    failed = {}
    try:
        # Even this engine starts in the pool: Ctrl-C while starting one here would leave it open.
        settings = settings_key(pool.submit(engine_name).result())
        stored = ((game, store.evals(game.id, settings)) for game in games)
        todo = [(game, evals) for game, evals in stored if _needs_analysis(game, evals)]
        pending = {pool.submit(analyse, game, evals): game for game, evals in todo}
        for done, future in enumerate(as_completed(list(pending)), start=1):
            game = pending[future]
            try:
                store.save_evals(game.id, settings, future.result())
            except (chess.engine.EngineError, TimeoutError, ValueError) as error:
                failed[game.id] = str(error) or type(error).__name__
            del pending[future]
            progress(done, len(todo))
    except BaseException:
        stopping.set()
        pool.shutdown(wait=False, cancel_futures=True)
        for engine in running.copy():
            engine.__exit__(None, None, None)
        pool.shutdown()
        # Keep the games that finished but had not been saved yet.
        for future, game in pending.items():
            if not future.cancelled() and future.exception() is None:
                store.save_evals(game.id, settings, future.result())
        raise
    finally:
        pool.shutdown()
    return failed


def _cp(score: chess.engine.Score) -> int:
    if score.is_mate():
        return MATE_CP if score > chess.engine.Cp(0) else -MATE_CP
    return score.score()


def _final_cp(board: chess.Board) -> int | None:
    """Score of a finished position for the side to move, or None if play goes on."""
    outcome = board.outcome()
    if outcome is None:
        return None
    return 0 if outcome.winner is None else -MATE_CP


def _parse(game: Game) -> chess.pgn.Game:
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    if parsed is None or parsed.errors:
        raise ValueError(f"Cannot replay the PGN of {game.id}")
    return parsed


def _needs_analysis(game: Game, evals: list[PositionEval] | None) -> bool:
    """Long enough, or unreadable, which the analysis then reports as a failure.

    A game with evaluations needs more only if an earlier version left out a deeper search.
    """
    try:
        moves = list(_parse(game).mainline_moves())
    except ValueError:
        return True
    return bool(_quick_around_costly(moves, evals)) if evals else len(moves) >= MIN_PLIES
