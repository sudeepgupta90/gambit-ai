"""Write down everything gambit knows about one move, for a language model that explains it."""

import io

import chess
import chess.pgn

from gambit_ai.analysis import SETTLE_DEPTH
from gambit_ai.facts import MoveFact
from gambit_ai.game import INACCURACY, label
from gambit_ai.patterns import PAWN_TITLES, TITLES
from gambit_ai.scoring import MISTAKE
from gambit_ai.tactics import ONLY_MOVE_MARGIN, material_balance, settle_material
from gambit_ai.themes import MEANINGS, theme_of

# Of 865 positions with one clearly best move, players rated 660 to 1020 found it in 67% if Stockfish had it from
# depth 1 on, in about 40% from depths 2 to 8, and in 24% beyond that.
HARDER, HARD = 2, 9  # depths
RULES = f"""## Rules for explaining this move

1. Say only what the facts above support. Name no other moves, lines or threats, and do not judge the position yourself.
   You may say which piece attacks, guards or blocks another, after checking it square by square in the list of pieces.
   Do not say that a reply is forced or a piece the only one, unless the facts say so.
   The lines are best play for both sides, not what happened in the game.
   The lines stop early. What comes after them is not known, so do not call the material at their end final.
2. Ask the player once what they were thinking, before you show the better move. If they just want the answer, give it.
3. Then explain in a few short sentences, in words that suit their rating: the reason, the better move and the theme.
4. If the cause is not named above, say that gambit could not name it. Do not fill the gap.
   If it is a tactic without naming a kind, describe the moves and leave it at that.
5. If the move was the best or as good, say so and what it does. Do not look for a problem.
6. Do not promise rating points. A move that cost less than {MISTAKE} points of win chance is no reason to change much."""


def render_sheet(move: MoveFact, settled: int | None) -> str:
    """Return the facts and the rules for explaining them, without names or links.

    `settled` is the search depth from which Stockfish keeps the best move, or None if it does not get there.
    """
    board = chess.Board(move.fen)
    before, after = move.win_before, move.win_before - move.loss
    grade = label(move)
    if board.legal_moves.count() == 1:
        verdict = "the only legal move."
    elif grade == "best":
        verdict = "the best move."
    elif f"{before:.0f}" == f"{after:.0f}":
        verdict = "as good as Stockfish's choice."
        grade = "equal"
    else:
        verdict = _verdict(grade, move)
    facts = [
        f"Position (FEN): `{move.fen}`",
        *(f"{name}: {_pieces(board, colour)}" for name, colour in (("White", chess.WHITE), ("Black", chess.BLACK))),
        *_last_move(move),
        f"{'White' if board.turn else 'Black'} to move. That is the player, rated {move.game.player_rating}."
        + (" The player is in check." if board.is_check() else ""),
        f"Material before the move: {_material(material_balance(board, board.turn))}.",
        f"Phase: {move.phase}",
        f"Played: {_numbered(board, move.played)}, {verdict}",
    ]
    played = (board.parse_san(move.played).uci(), *move.reply)
    if move.reply_mate:
        side, moves = ("opponent" if move.reply_mate > 0 else "player"), abs(move.reply_mate)
        mate = f"After {_numbered(board, move.played)}, {_mate(side, moves)}"
    else:
        mate = None
    line_played = f"Best play after the move played: {_line(move, played, after, mate)}"
    if grade in ("best", "equal"):
        facts.append(line_played)
    else:
        mate = f"From the start of this line, {_mate('player' if move.mate > 0 else 'opponent', abs(move.mate))}" if move.mate else None
        facts += [
            f"Better: {_numbered(board, move.best)}",
            f"Best play after the better move: {_line(move, move.line or (move.best_uci,), before, mate)}",
            line_played,
            *_why(move),
        ]
    if grade != "equal":
        facts.append(_difficulty(board, move, settled))
    return "# Facts about one move, from gambit and Stockfish\n\n" + "\n".join(f"- {f}" for f in facts) + f"\n\n{RULES}\n"


def _pieces(board: chess.Board, colour: chess.Color) -> str:
    pieces = [
        chess.piece_symbol(kind).upper() + chess.square_name(square)
        for kind in (chess.KING, chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)
        for square in board.pieces(kind, colour)
    ]
    pawns = [chess.square_name(square) for square in board.pieces(chess.PAWN, colour)]
    if pawns:
        pieces.append(f"pawn{'' if len(pawns) == 1 else 's'} {', '.join(pawns)}")
    return ", ".join(pieces)


def _last_move(move: MoveFact) -> list[str]:
    """Say what the opponent has just played, if there was a move before."""
    game = chess.pgn.read_game(io.StringIO(move.game.pgn))
    moves = list(game.mainline_moves())[: move.ply]
    if not moves or len(moves) < move.ply:
        return []
    board = game.board()
    for step in moves[:-1]:
        board.push(step)
    last, taken = moves[-1], ""
    if board.is_capture(last):
        piece = chess.PAWN if board.is_en_passant(last) else board.piece_type_at(last.to_square)
        taken = f", taking a {chess.piece_name(piece)}"
    return [f"The opponent's last move: {_numbered(board, board.san(last))}{taken}."]


def _worth(pawns: int) -> str:
    return "1 pawn's worth" if abs(pawns) == 1 else f"{abs(pawns)} pawns' worth"


def _material(balance: int) -> str:
    return f"the player is {_worth(balance)} {'ahead' if balance > 0 else 'behind'}" if balance else "level"


def _numbered(board: chess.Board, san: str) -> str:
    return f"{board.fullmove_number}{'.' if board.turn else '...'} {san}"


def _verdict(grade: str, move: MoveFact) -> str:
    article = "an" if grade == "inaccuracy" else "a"
    noun = grade if move.loss >= INACCURACY else f"{grade} move"
    return (
        f"{article} {noun}. The player's win chance went from {move.win_before:.0f}% "
        f"to {move.win_before - move.loss:.0f}%."
    )


def _mate(side: str, moves: int) -> str:
    return f"the {side} can force checkmate in {moves} move{'' if moves == 1 else 's'}."


def _line(move: MoveFact, line: tuple[str, ...], win: float, mate: str | None) -> str:
    """Return the moves and where they lead. `win` is the player's win chance, `mate` a sentence on a forced mate."""
    board = chess.Board(move.fen)
    moves = [chess.Move.from_uci(uci) for uci in line]
    after = board.copy(stack=False)
    for step in moves:
        after.push(step)
    shown = moves
    if after.is_checkmate():
        result = f"The player {'is checkmated' if after.turn == board.turn else 'gives checkmate'}."
    elif after.is_stalemate():
        result = "That is stalemate, a draw."
    elif after.is_insufficient_material():
        result = "Neither side has enough left to give checkmate: a draw."
    elif mate:
        result = mate
    elif abs(win - 50) < 0.01 and _repeats(move, moves):
        result = "The line comes back to an earlier position: a draw by repetition."
    elif (settled := settle_material(board, line)) is None:
        result = "The line stops in the middle of an exchange, so material is not counted."
    else:
        plies, change = settled
        shown = moves[:plies]
        if change:
            done = "won" if change > 0 else "lost"
            now = _material(material_balance(board, board.turn) + change).removeprefix("the player is ")
            result = f"At the end of this line the player has {done} {_worth(change)} of material and is {now}."
        else:
            result = "At the end of this line material is as it was."
    return f"{board.variation_san(shown)}. {result}"


def _repeats(move: MoveFact, line: list[chess.Move]) -> bool:
    """Whether the line comes back to a position that was on the board before, in the game or in the line."""
    game = chess.pgn.read_game(io.StringIO(move.game.pgn))
    board, seen = game.board(), set()
    for step in list(game.mainline_moves())[: move.ply]:
        seen.add(board.epd())
        board.push(step)
    board = chess.Board(move.fen)
    for step in line:
        seen.add(board.epd())
        board.push(step)
        if board.epd() in seen:
            return True
    return False


def _why(move: MoveFact) -> list[str]:
    if move.cause is None:
        return [f"Cause: none looked for, because the move cost {move.loss:.1f} points, less than {MISTAKE}."]
    title = (TITLES | PAWN_TITLES).get(move.cause.key)
    if move.cause.key == "missed_recapture":
        board = chess.Board(move.fen)
        same_square = board.parse_san(move.played).to_square == board.parse_san(move.best).to_square
        title = "Took back with the wrong piece" if same_square else "Did not take back"
    if title is None:
        lines = ["Cause: gambit could not name it. Say so, and do not guess one."]
    else:
        lines = [f"Cause: {title}" + (f" ({move.cause.tactic})" if move.cause.tactic else "")]
    if theme := theme_of(move):
        lines.append(f"Theme: {theme}. {MEANINGS[theme]}")
    return lines


def _difficulty(board: chess.Board, move: MoveFact, settled: int | None) -> str:
    best = move.best
    if board.legal_moves.count() == 1:
        return "It was the only legal move."
    if move.lead is None or move.lead < ONLY_MOVE_MARGIN:
        return f"How hard {best} was to find is not rated, because other moves may have been about as good."
    if settled is None:
        return f"{best} was very hard to find: Stockfish has not settled on it by depth {SETTLE_DEPTH}."
    if settled < HARDER:
        return f"{best} was easy to find: Stockfish has it from depth 1 on."
    return f"{best} was {'fairly hard' if settled < HARD else 'very hard'} to find: Stockfish settles on it at depth {settled}."
