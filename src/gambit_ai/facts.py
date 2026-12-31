"""Turn a game and its evaluations into facts about each move."""

import io
from dataclasses import dataclass

import chess
import chess.pgn

from gambit_ai.chesscom import Game
from gambit_ai.openings import Opening, find_opening
from gambit_ai.scoring import MISTAKE, PIECE_VALUES, limit_cp, phase, win_chance
from gambit_ai.store import PositionEval
from gambit_ai.tactics import Cause, chance, diagnose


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
    cp_loss: int  # centipawns, counting at most 1000 for either side
    phase: str
    seconds_spent: float | None
    cause: Cause | None  # for mistakes only
    chance: str | None  # the chance to win material or mate that the position offered
    mate_kept: bool  # there was a forced mate, and the move kept one
    fen: str  # the position before the move
    lead: float | None = None  # points of win chance by which the best move beats the second best, if known
    line: tuple[str, ...] = ()  # the best play from here, UCI
    reply: tuple[str, ...] = ()  # the best play after the move played
    mate: int | None = None  # moves to a forced mate from here; negative if the player gets mated
    reply_mate: int | None = None  # the same after the move played, from the opponent's view


@dataclass(frozen=True)
class GameFacts:
    game: Game
    moves: list[MoveFact]  # the player's
    opponent_moves: list[MoveFact]
    final_win_chance: float  # player's view
    players_turn: bool  # in the final position
    opening: Opening


def derive(game: Game, evals: list[PositionEval]) -> GameFacts:
    """Facts for both players' moves, given one evaluation per position including the final one."""
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    board = parsed.board()
    player = chess.WHITE if game.player_is_white else chess.BLACK
    base, increment = _time_control(game.time_control)
    clocks = {chess.WHITE: base, chess.BLACK: base}
    moves = {chess.WHITE: [], chess.BLACK: []}
    positions = [board.copy(stack=False)]
    taken = None

    for ply, node in enumerate(parsed.mainline()):
        move, mover = node.move, board.turn
        position, after = evals[ply], evals[ply + 1]
        if position.best is None:  # the game was already over, but the file goes on
            break
        best = chess.Move.from_uci(position.best)
        win_before = win_chance(position.cp)
        # The evaluation after the move is from the other side's view.
        loss = 0.0 if move == best else max(0.0, win_before - win_chance(-after.cp))

        clock = node.clock()
        seconds_spent = None
        if clock is not None and clocks[mover] is not None:
            seconds_spent = round(clocks[mover] + increment - clock, 1)
            if seconds_spent < 0:  # the opponent added time
                seconds_spent = None
        clocks[mover] = None if increment is None else clock

        moves[mover].append(
            MoveFact(
                game=game,
                ply=ply,
                move_number=board.fullmove_number,
                played=board.san(move),
                best=board.san(best),
                best_uci=position.best,
                win_before=win_before,
                loss=loss,
                cp_loss=0 if move == best else max(0, limit_cp(position.cp) + limit_cp(after.cp)),
                phase=phase(board),
                seconds_spent=seconds_spent,
                cause=diagnose(board, move, position, after, taken) if loss >= MISTAKE else None,
                chance=chance(board, position, taken),
                mate_kept=_mate_kept(move, position, after),
                fen=board.fen(),
                lead=_lead(board, position),
                line=position.line,
                reply=after.line,
                mate=position.mate,
                reply_mate=after.mate,
            )
        )
        captured = _captured_value(board, move)
        taken = (chess.square_name(move.to_square), captured) if captured else None
        board.push(move)
        positions.append(board.copy(stack=False))

    players_turn = board.turn == player
    final = evals[len(positions) - 1]  # not the last one if the file goes on after the end of the game
    final_cp = final.cp if players_turn else -final.cp
    opening = find_opening(positions) or Opening(game.opening, None, 0)
    return GameFacts(game, moves[player], moves[not player], win_chance(final_cp), players_turn, opening)


def _lead(board: chess.Board, position: PositionEval) -> float | None:
    if board.legal_moves.count() == 1:
        return 100.0
    return None if position.second is None else win_chance(position.cp) - win_chance(position.second)


def _mate_kept(move: chess.Move, before: PositionEval, after: PositionEval) -> bool:
    if before.mate is None or before.mate <= 0:
        return False
    checkmate = after.best is None and after.cp < 0
    still_mating = after.mate is not None and after.mate < 0
    return checkmate or still_mating or move.uci() == before.best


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
