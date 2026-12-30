"""Turn a game and its evaluations into facts about each player move."""

import io
from dataclasses import dataclass

import chess
import chess.pgn

from gambit_ai.chesscom import Game
from gambit_ai.scoring import PIECE_VALUES, is_pawn_break, material_gain, phase, win_chance
from gambit_ai.store import PositionEval


@dataclass(frozen=True)
class MoveFact:
    game: Game
    ply: int
    move_number: int
    played: str  # SAN
    best: str  # SAN
    best_uci: str
    win_before: float
    loss: float
    phase: str
    seconds_spent: float | None
    clock_left: float | None  # before the move
    best_gain: int
    reply_gain: int  # the best reply's gain minus what the move captured
    best_is_break: bool


@dataclass(frozen=True)
class GameFacts:
    game: Game
    moves: list[MoveFact]  # player moves only
    final_win_chance: float  # player's view


def derive(game: Game, evals: list[PositionEval]) -> GameFacts:
    """Facts for the player's moves, given one evaluation per position including the final one."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    player = chess.WHITE if game.player_is_white else chess.BLACK
    previous_clock, increment = _time_control(game.time_control)
    moves = []

    for ply, node in enumerate(parsed.mainline()):
        move = node.move
        if board.turn == player:
            position, after = evals[ply], evals[ply + 1]
            best = chess.Move.from_uci(position.best)
            win_before = win_chance(position.cp)
            # The evaluation after the move is from the opponent's view.
            loss = 0.0 if move == best else max(0.0, win_before - win_chance(-after.cp))

            clock = node.clock()
            seconds_spent = clock_left = None
            if clock is not None and previous_clock is not None:
                seconds_spent = previous_clock + increment - clock
                clock_left = previous_clock
            previous_clock = None if increment is None else clock

            reply_gain = 0
            if after.best is not None:
                replied = board.copy(stack=False)
                replied.push(move)
                reply_gain = material_gain(replied, chess.Move.from_uci(after.best)) - _captured_value(board, move)

            moves.append(
                MoveFact(
                    game=game,
                    ply=ply,
                    move_number=board.fullmove_number,
                    played=board.san(move),
                    best=board.san(best),
                    best_uci=position.best,
                    win_before=win_before,
                    loss=loss,
                    phase=phase(board),
                    seconds_spent=seconds_spent,
                    clock_left=clock_left,
                    best_gain=material_gain(board, best),
                    reply_gain=reply_gain,
                    best_is_break=is_pawn_break(board, best),
                )
            )
        board.push(move)

    final_cp = evals[-1].cp if board.turn == player else -evals[-1].cp
    return GameFacts(game, moves, win_chance(final_cp))


def _time_control(time_control: str) -> tuple[float | None, float | None]:
    """Base time and increment in seconds, both None for daily games such as '1/86400'."""
    if "/" in time_control:
        return None, None
    base, _, increment = time_control.partition("+")
    return float(base), float(increment or 0)


def _captured_value(board: chess.Board, move: chess.Move) -> int:
    if not board.is_capture(move):
        return 0
    return PIECE_VALUES[chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)]
