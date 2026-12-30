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
    best_gain: int  # less what the opponent just took, if the best move recaptures
    reply_gain: int  # the best reply's gain minus what the move captured
    best_is_break: bool


@dataclass(frozen=True)
class GameFacts:
    game: Game
    moves: list[MoveFact]  # player moves only
    final_win_chance: float  # player's view
    players_turn: bool  # in the final position


def derive(game: Game, evals: list[PositionEval]) -> GameFacts:
    """Facts for the player's moves, given one evaluation per position including the final one."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    player = chess.WHITE if game.player_is_white else chess.BLACK
    previous_clock, increment = _time_control(game.time_control)
    moves = []
    last_square, last_captured = None, 0

    for ply, node in enumerate(parsed.mainline()):
        move = node.move
        if board.turn == player:
            position, after = evals[ply], evals[ply + 1]
            best = chess.Move.from_uci(position.best)
            win_before = win_chance(position.cp)
            # The evaluation after the move is from the opponent's view.
            loss = 0.0 if move == best else max(0.0, win_before - win_chance(-after.cp))

            clock = node.clock()
            seconds_spent = None
            if clock is not None and previous_clock is not None:
                seconds_spent = round(previous_clock + increment - clock, 1)
                if seconds_spent < 0:  # the opponent added time
                    seconds_spent = None
            previous_clock = None if increment is None else clock

            best_gain = material_gain(board, best)
            if best.to_square == last_square:
                best_gain -= last_captured

            reply_gain = 0
            if after.best is not None:
                replied = board.copy(stack=False)
                replied.push(move)
                reply = chess.Move.from_uci(after.best)
                reply_gain = material_gain(replied, reply) - _captured_value(board, move)
                if move.promotion and reply.to_square == move.to_square:
                    # Only the pawn was lost, not the piece it had just become.
                    reply_gain -= PIECE_VALUES[move.promotion] - PIECE_VALUES[chess.PAWN]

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
                    best_gain=best_gain,
                    reply_gain=reply_gain,
                    best_is_break=is_pawn_break(board, best),
                )
            )
        last_square, last_captured = move.to_square, _captured_value(board, move)
        board.push(move)

    players_turn = board.turn == player
    final_cp = evals[-1].cp if players_turn else -evals[-1].cp
    return GameFacts(game, moves, win_chance(final_cp), players_turn)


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
