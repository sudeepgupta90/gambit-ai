"""Write a summary of one game as Markdown."""

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.markdown import table
from gambit_ai.patterns import EARLY_RESIGNATION, PAWN_TITLES, TITLES, own_moves, quality
from gambit_ai.scoring import MISTAKE

INACCURACY = 5
BLUNDER = 15  # as in Lichess
DECISIVE = 3
RESULTS = {1: "won", 0.5: "drew", 0: "lost"}
ENDINGS = {"resigned": "you resigned", "timeout": "you lost on time", "abandoned": "you left the game"}
NO_MISTAKES = f"made no mistakes that cost {MISTAKE} points of win chance or more."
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
        *_decided(facts),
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


def _decided(facts: GameFacts) -> list[str]:
    """Return the mistakes of the side that did not win, after saying so if its position was still playable."""
    won = facts.game.score == 1
    mine, theirs = _costliest(facts.moves), _costliest(facts.opponent_moves)
    blocks = []
    if won and 100 - facts.final_win_chance >= EARLY_RESIGNATION:
        blocks.append(
            "Your opponent's position was not lost yet: the game ended with their win chance at "
            f"{100 - facts.final_win_chance:.0f}%."
        )
    if facts.game.score == 0 and facts.final_win_chance >= EARLY_RESIGNATION:
        ending = ENDINGS.get(facts.game.player_result, "the game ended")
        blocks.append(
            f"Your position was not lost yet: {ending} with your win chance at {facts.final_win_chance:.0f}%."
        )
    if not mine and not theirs:
        return [*blocks, f"Neither of you made a mistake that cost {MISTAKE} points of win chance or more."]
    if won and theirs:
        blocks += [f"Your opponent's costliest {_mistakes(theirs)}:", _list(theirs, "their win chance")]
    elif won:
        blocks.append(f"Your opponent {NO_MISTAKES}")
    if mine:
        heading = f"Your costliest {_mistakes(mine)}:"
        if won:
            heading = "You also slipped here:" if theirs else "You slipped here:"
        blocks += [heading, _list(mine, "win chance")]
    else:
        blocks.append(f"You {NO_MISTAKES}")
    return blocks


def _costliest(moves: list[MoveFact]) -> list[MoveFact]:
    """Return the costliest mistakes in playing order."""
    mistakes = sorted((m for m in moves if m.loss >= MISTAKE), key=lambda m: m.loss, reverse=True)
    return sorted(mistakes[:DECISIVE], key=lambda m: m.ply)


def _mistakes(moves: list[MoveFact]) -> str:
    return "mistake" if len(moves) == 1 else "mistakes"


def _list(mistakes: list[MoveFact], measure: str) -> str:
    lines = []
    for move in mistakes:
        why = _why(move)
        lines.append(
            f"- **{_name(move)}**: {measure} {_change(move)}. Better was {move.best}." + (f" {why}." if why else "")
        )
    return "\n".join(lines)


def _row(move: MoveFact) -> str:
    better = "" if move.played == move.best else move.best
    cells = [_name(move), label(move), _change(move), str(move.cp_loss), better, _why(move)]
    return "|" + "|".join(f" {cell} " if cell else " " for cell in cells) + "|"


def _name(move: MoveFact) -> str:
    return f"{move.move_number}{'.' if ' w ' in move.fen else '...'} {move.played}"


def _change(move: MoveFact) -> str:
    return f"{move.win_before:.0f}% to {move.win_before - move.loss:.0f}%"


def _why(move: MoveFact) -> str:
    titles = TITLES | PAWN_TITLES
    if move.cause is None or move.cause.key not in titles:
        return ""
    return titles[move.cause.key] + (f" ({move.cause.tactic})" if move.cause.tactic else "")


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
