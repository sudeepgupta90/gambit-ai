"""Work out why a mistake was one, by following the engine's lines and counting material."""

import math
from dataclasses import dataclass

import chess

from gambit_ai.scoring import PIECE_VALUES, is_pawn_break, limit_cp, win_chance
from gambit_ai.store import PositionEval

MATERIAL = 2  # pawns' worth: ignores single pawns, but counts losing a rook for a minor piece
ONLY_MOVE_MARGIN = 10  # points of win chance by which the best move must beat the next one
PLAYABLE = 35  # win chance below which a chance no longer matters
PIECE = 3  # a knight or bishop, the least that is more than a pawn
LONG_MATE = "mate in 4 or more"
# The limits for naming a pawn come from checking examples by hand. Beyond them, the pawn was often not the reason.
PAWN_SOON = 5  # half-moves within which the pawn must change hands, because later moves in a line are guesses
LOST_PAWN_CP = 250  # losing more than this means that something else went wrong too
MISSED_PAWN_CP = 450  # winning a pawn usually brings more with it than losing one costs
QUIET_PAWN_CP = 200  # stricter when the best move does not take the pawn itself
QUIET_PAWN_MARGIN = 100  # and then the second-best move must be about a pawn worse

# The square and value of what the opponent has just captured, or None.
Taken = tuple[str, int] | None


@dataclass(frozen=True)
class Cause:
    key: str
    tactic: str | None = None


def diagnose(board: chess.Board, move: chess.Move, before: PositionEval, after: PositionEval, taken: Taken) -> Cause:
    """Return the main cause of a mistake made on `board`."""
    if after.mate is not None and after.mate > 0:
        return Cause("allowed_mate")
    # `after` is scored for the opponent, so a negative mate there means the player still mates.
    if before.mate is not None and before.mate > 0 and not (after.mate is not None and after.mate < 0):
        return Cause("missed_mate")

    replied = board.copy(stack=False)
    replied.push(move)
    start = material_balance(board, board.turn)
    best = [(ply, balance - start) for ply, balance in _quiet_points(board, before.line, board.turn)]
    actual = [(ply, balance - start) for ply, balance in _quiet_points(replied, after.line, board.turn)]
    kept, got = best[-1][1], actual[-1][1]

    if kept - got >= MATERIAL:
        if got <= -MATERIAL and -got >= kept:
            first = chess.Move.from_uci(after.line[0])
            if first.promotion and not replied.is_capture(first):  # nothing was there to be taken
                return Cause("allowed_tactic", "promotion")
            ply = next(ply for ply, balance in actual if balance <= -MATERIAL)
            if ply == 1 or _takes_freely(replied, after.line):
                return Cause("hanging")
            return Cause("allowed_tactic", _theme(replied, after.line, ply))
        if kept >= MATERIAL:
            if kept - _taken_back(before, taken) < MATERIAL:
                return Cause("missed_recapture")
            ply = next(ply for ply, balance in best if balance >= MATERIAL)
            if ply == 1 or _takes_freely(board, before.line):
                return Cause("missed_material")
            return Cause("missed_tactic", _theme(board, before.line, ply))
    if before.best is not None and is_pawn_break(board, chess.Move.from_uci(before.best)):
        return Cause("missed_break")
    if kept - got < 1:
        return Cause("no_material")
    return Cause(_pawn(board, move, before, after, best, actual, _taken_back(before, taken)) or "pawn")


def chance(board: chess.Board, evaluation: PositionEval, taken: Taken) -> str | None:
    """Name the chance to win material or mate that one move offers, or return None."""
    if evaluation.mate is not None and evaluation.mate > 0:
        return f"mate in {evaluation.mate}" if evaluation.mate <= 3 else LONG_MATE
    win = win_chance(evaluation.cp)
    if win < PLAYABLE:
        return None
    # Finding the only legal move takes no skill.
    if evaluation.second is None or win - win_chance(evaluation.second) < ONLY_MOVE_MARGIN:
        return None
    start = material_balance(board, board.turn)
    points = [(ply, balance - start) for ply, balance in _quiet_points(board, evaluation.line, board.turn)]
    if points[-1][1] - _taken_back(evaluation, taken) < MATERIAL:
        return None
    ply = next(ply for ply, balance in points if balance >= MATERIAL)
    tactic = _tactic(board, evaluation.line, ply)
    if tactic is None and (ply == 1 or _takes_freely(board, evaluation.line)):
        return "hanging piece"
    return tactic or "other tactic"


def _pawn(
    board: chess.Board,
    move: chess.Move,
    before: PositionEval,
    after: PositionEval,
    best: list[tuple[int, int]],
    actual: list[tuple[int, int]],
    taken_back: int,
) -> str | None:
    """Say whether a pawn was lost or not won, or return None if that is not clearly the reason."""
    cost = limit_cp(before.cp) + limit_cp(after.cp)
    # Taking back only restores the balance, so count from there.
    best = [(ply, balance - taken_back) for ply, balance in best]
    actual = [(ply, balance - taken_back) for ply, balance in actual]
    kept, got = best[-1][1], actual[-1][1]
    if got <= -1 and -got >= kept:
        swapped = any(0 < ply <= PAWN_SOON and balance <= -MATERIAL for ply, balance in actual)
        lost = _changed_hands([(ply, -balance) for ply, balance in actual]) <= PAWN_SOON
        return "lost_pawn" if cost <= LOST_PAWN_CP and kept >= 0 and lost and not swapped else None
    if kept < 1 or _takes_pawn(board, move):
        return None
    won = _changed_hands(best)
    if _takes_pawn(board, chess.Move.from_uci(before.best)):
        return "missed_pawn" if cost <= MISSED_PAWN_CP and won <= PAWN_SOON else None
    clear = before.second is not None and before.cp - before.second >= QUIET_PAWN_MARGIN
    return "missed_pawn" if cost <= QUIET_PAWN_CP and won <= PAWN_SOON - 2 and clear else None


def _changed_hands(points: list[tuple[int, int]]) -> float:
    """Half-moves after which the balance is at least a pawn up, and stays so to the end of the line."""
    since = math.inf
    for ply, balance in reversed(points):
        if ply == 0 or balance < 1:
            break
        since = ply
    return since


def _takes_pawn(board: chess.Board, move: chess.Move) -> bool:
    return board.is_en_passant(move) or board.piece_type_at(move.to_square) == chess.PAWN


def settle_material(board: chess.Board, line: tuple[str, ...]) -> tuple[int, int] | None:
    """Return the last quiet point of the line in half-moves, and the pawns' worth that the side to move wins by then.

    Return None if the line is in the middle of captures from its first move on.
    """
    first, rest = chess.Move.from_uci(line[0]), line[1:]
    after = board.copy(stack=False)
    after.push(first)
    plies, balance = _quiet_points(after, rest, board.turn)[-1]
    if plies == 0 and (after.is_capture(chess.Move.from_uci(rest[0])) if rest else board.is_capture(first)):
        return None
    return plies + 1, balance - material_balance(board, board.turn)


def material_balance(board: chess.Board, colour: chess.Color) -> int:
    """Material of `colour` minus that of the other side."""
    return sum(
        value * (len(board.pieces(piece, colour)) - len(board.pieces(piece, not colour)))
        for piece, value in PIECE_VALUES.items()
    )


def _quiet_points(board: chess.Board, line: tuple[str, ...], colour: chess.Color) -> list[tuple[int, int]]:
    """Half-moves played and balance, wherever the line is not in the middle of captures."""
    board = board.copy(stack=False)
    moves = [chess.Move.from_uci(uci) for uci in line]
    points = [(0, material_balance(board, colour))]
    for ply, move in enumerate(moves, start=1):
        captured = board.is_capture(move)
        board.push(move)
        # After the last move, nobody knows whether a capture would be answered.
        busy = board.is_capture(moves[ply]) if ply < len(moves) else captured
        if not busy:
            points.append((ply, material_balance(board, colour)))
    return points


def _taken_back(evaluation: PositionEval, taken: Taken) -> int:
    """Value the opponent has just taken, if the best move recaptures there."""
    if taken is None or evaluation.best is None:
        return 0
    square, value = taken
    return value if evaluation.best[2:4] == square else 0


def _takes_freely(board: chess.Board, line: tuple[str, ...]) -> bool:
    """Whether the line starts by taking something that is not taken back, whatever else gets captured."""
    first = chess.Move.from_uci(line[0])
    taken = board.piece_type_at(first.to_square)
    if taken is None or PIECE_VALUES[taken] < MATERIAL:
        return False
    return len(line) == 1 or line[1][2:4] != line[0][2:4]


def _tactic(board: chess.Board, line: tuple[str, ...], plies: int) -> str | None:
    """Name the tactic that the side to move starts at once and that has paid off after `plies`."""
    moves = [chess.Move.from_uci(uci) for uci in line[:plies]]
    if any(move.promotion for move in moves[:3:2]):
        return "promotion"
    if len(moves) < 3:
        return None
    first, reply, second = moves[:3]
    enemy = not board.turn
    threat = board.copy(stack=False)
    threat.push(first)
    answered = threat.copy(stack=False)
    answered.push(reply)
    won = answered.piece_type_at(second.to_square)
    if won is None or PIECE_VALUES[won] < PIECE or reply.to_square == second.to_square:
        return None  # nothing much was won, or it only stepped onto that square with the reply

    line_between = chess.SquareSet.between(second.from_square, second.to_square)
    if second.from_square == first.to_square:
        piece = threat.piece_type_at(first.to_square)
        # A king can only take what is undefended, so nothing is worth more than it.
        attacker = math.inf if piece == chess.KING else PIECE_VALUES[piece]
        targets = [
            square for square in threat.attacks(first.to_square) if _is_target(threat, square, enemy, attacker)
        ]
        if len(targets) >= 2 and second.to_square in targets:
            return "fork"
        front = threat.piece_type_at(reply.from_square)
        if reply.from_square in line_between and (
            front == chess.KING or PIECE_VALUES[front] >= PIECE_VALUES[won]
        ):
            return "skewer"
    elif first.from_square in line_between:
        return "discovered attack"
    if answered.is_pinned(enemy, second.to_square):
        return "pin"
    return None


def _theme(board: chess.Board, line: tuple[str, ...], plies: int) -> str | None:
    """Name the tactic as `_tactic` does, or else one that pays off later, after nothing but forcing moves."""
    if name := _tactic(board, line, plies):
        return name
    moves = [chess.Move.from_uci(uci) for uci in line]
    boards = [board]
    for move in moves:
        boards.append(boards[-1].copy(stack=False))
        boards[-1].push(move)
    last = _main_capture(boards, moves, plies)
    names = {
        _theme_of_move(boards, moves, start, last)
        for start in range(0, last, 2)
        if all(_is_forcing(boards[ply], moves[ply]) for ply in range(0, start, 2))
    }
    return next((name for name in ("fork", "removing the defender", "trapped piece") if name in names), None)


def _main_capture(boards: list[chess.Board], moves: list[chess.Move], plies: int) -> int:
    """Half-move at which the side to move first takes the most, or 0 if that is the first move or no piece."""
    best, gain = 0, MATERIAL - 1
    for ply in range(0, plies, 2):
        square = moves[ply].to_square
        won = _value(boards[ply], square)
        if won < PIECE:
            continue
        if ply + 1 < len(moves) and moves[ply + 1].to_square == square:
            won -= _value(boards[ply + 1], square)
        if ply and moves[ply - 1].to_square == square:
            won -= _value(boards[ply - 1], square)
        if won > gain:
            best, gain = ply, won
    return best


def _theme_of_move(boards: list[chess.Board], moves: list[chess.Move], start: int, last: int) -> str | None:
    """Name how the move at `start` prepares the capture at `last`."""
    before, after = boards[start], boards[start + 1]
    hit, capture = moves[start].to_square, moves[last]
    between = moves[start + 1:last]
    stayed = all(hit not in (move.from_square, move.to_square) for move in between)
    victim = capture.to_square
    for move in reversed(between[::2]):  # follow the piece back to where it stood
        if move.to_square == victim:
            victim = move.from_square

    if victim == capture.to_square:
        targets = [square for square in after.attacks(hit) if _threatens(after, hit, square)]
        if stayed and capture.from_square == hit and len(targets) >= 2 and victim in targets:
            return "fork"
        defenders = before.attackers(after.turn, victim)
        if (
            len(defenders) == 1
            and before.is_legal(chess.Move(capture.from_square, victim))
            and not boards[last].is_attacked_by(after.turn, victim)
        ):
            defender = defenders.pop()
            reply = moves[start + 1]
            chased = reply.from_square == defender and reply.to_square != hit and not after.is_check()
            attacked = defender in after.attacks(hit) and _threatens(after, hit, defender)
            if defender == hit or (chased and attacked):
                return "removing the defender"
    if _is_trapped(after, victim):
        return "trapped piece"
    return None


def _is_forcing(board: chess.Board, move: chess.Move) -> bool:
    """Whether the move is a check, a capture or a threat to take something."""
    if board.is_capture(move) or board.gives_check(move):
        return True
    after = board.copy(stack=False)
    after.push(move)
    return any(_threatens(after, move.to_square, square) for square in after.attacks(move.to_square))


def _is_trapped(board: chess.Board, square: chess.Square) -> bool:
    """Whether the piece on `square`, whose side is to move, is attacked and loses material wherever it goes."""
    if board.is_check() or board.is_pinned(board.turn, square) or _value(board, square) < PIECE:
        return False
    if not any(_threatens(board, attacker, square) for attacker in board.attackers(not board.turn, square)):
        return False
    for move in board.legal_moves:
        if move.from_square != square:
            continue
        moved = board.copy(stack=False)
        moved.push(move)
        defended = moved.is_attacked_by(board.turn, move.to_square)
        losses = [
            _value(moved, move.to_square) - (_value(moved, reply.from_square) if defended else 0)
            for reply in moved.legal_moves
            if reply.to_square == move.to_square
        ]
        if max(losses, default=0) - _value(board, move.to_square) < MATERIAL:
            return False
    return True


def _threatens(board: chess.Board, attacker: chess.Square, square: chess.Square) -> bool:
    """Whether the piece on `attacker`, which attacks `square`, could win something there."""
    piece = board.piece_at(attacker)
    # A king can only take what is undefended, so nothing is worth more than it.
    value = math.inf if piece.piece_type == chess.KING else PIECE_VALUES[piece.piece_type]
    return _is_target(board, square, not piece.color, value)


def _value(board: chess.Board, square: chess.Square) -> int:
    return PIECE_VALUES.get(board.piece_type_at(square), 0)


def _is_target(board: chess.Board, square: chess.Square, enemy: chess.Color, attacker: float) -> bool:
    """Whether attacking this square with a piece worth `attacker` is a real threat."""
    piece = board.piece_at(square)
    if piece is None or piece.color != enemy:
        return False
    value = PIECE_VALUES[piece.piece_type]
    undefended = value >= PIECE and not board.is_attacked_by(enemy, square)
    return piece.piece_type == chess.KING or value > attacker or undefended
