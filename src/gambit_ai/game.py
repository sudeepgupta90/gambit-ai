"""Write a summary of one game as Markdown."""

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.markdown import table
from gambit_ai.patterns import TITLES, own_moves, quality
from gambit_ai.scoring import MISTAKE

INACCURACY = 5
BLUNDER = 20
DECISIVE = 3
RESULTS = {1: "won", 0.5: "drew", 0: "lost"}
PHASES = {"opening": "Opening", "middlegame": "Middlegame", "endgame": "Endgame"}


def render_game(facts: GameFacts, all_moves: bool) -> str:
    """Return what decided the game, the moves worth a look, and each player's quality by phase."""
    game = facts.game
    opening = ", ".join(filter(None, [facts.opening.family, facts.opening.variation]))
    colour = "White" if game.player_is_white else "Black"
    blocks = [
        f"# You ({game.player_rating}) against an opponent rated {game.opponent_rating}",
        f"You had {colour} and {RESULTS[game.score]}. {opening}.\n{game.id}",
        "## What decided it",
        _decided(facts.moves),
    ]
    if all_moves:
        shown = sorted(facts.moves + facts.opponent_moves, key=lambda m: m.ply)
    else:
        shown = [m for m in facts.moves if m.loss >= INACCURACY]
    if shown:
        blocks += [
            "## All moves" if all_moves else "## Moves worth a look",
            table(
                ["Move", "Label", "Win chance", "Centipawns lost", "Better", "Why"],
                [_row(move) for move in shown],
            ),
        ]
    phases = _phases(facts)
    if phases:
        blocks += [
            "## By phase",
            table(["Phase", "Your accuracy", "Opponent's", "Your mistakes", "Opponent's"], phases),
        ]
    return "\n\n".join(blocks) + "\n"


def label(move: MoveFact) -> str:
    """Grade a move by the win chance it lost."""
    if move.played == move.best:
        return "best"
    if move.loss >= BLUNDER:
        return "blunder"
    if move.loss >= MISTAKE:
        return "mistake"
    return "inaccuracy" if move.loss >= INACCURACY else "good"


def _decided(moves: list[MoveFact]) -> str:
    mistakes = [m for m in moves if m.loss >= MISTAKE]
    if not mistakes:
        return f"You made no mistakes that cost {MISTAKE} points of win chance or more."
    costliest = sorted(mistakes, key=lambda m: m.loss, reverse=True)[:DECISIVE]
    lines = []
    for move in sorted(costliest, key=lambda m: m.ply):
        why = _why(move)
        lines.append(
            f"- **{_name(move)}**: win chance {_change(move)}. Better was {move.best}." + (f" {why}." if why else "")
        )
    return "\n".join(lines)


def _row(move: MoveFact) -> str:
    better = "" if move.played == move.best else move.best
    cells = [_name(move), label(move), _change(move), str(move.cp_loss), better, _why(move)]
    return "|" + "|".join(f" {cell} " if cell else " " for cell in cells) + "|"


def _name(move: MoveFact) -> str:
    return f"{move.move_number}{'.' if move.ply % 2 == 0 else '...'} {move.played}"


def _change(move: MoveFact) -> str:
    return f"{move.win_before:.0f}% to {move.win_before - move.loss:.0f}%"


def _why(move: MoveFact) -> str:
    if move.cause is None or move.cause.key not in TITLES:
        return ""
    return TITLES[move.cause.key] + (f" ({move.cause.tactic})" if move.cause.tactic else "")


def _phases(facts: GameFacts) -> list[str]:
    rows = []
    for phase, title in PHASES.items():
        mine, theirs = (
            quality([m for m in own_moves(facts, moves) if m.phase == phase])
            for moves in (facts.moves, facts.opponent_moves)
        )
        if mine.moves and theirs.moves:
            rows.append(
                f"| {title} | {mine.accuracy:.0f} | {theirs.accuracy:.0f} "
                f"| {mine.mistakes} of {mine.moves} | {theirs.mistakes} of {theirs.moves} |"
            )
    return rows
