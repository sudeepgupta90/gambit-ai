"""Wording shared by the report and the study plan."""

MIN_FOR_PERCENT = 20  # cases; a share of fewer says little
SMALL_SAMPLE = 30  # games; below this, say that the evidence is thin
# The same causes as something the player did, to follow a colon.
MISTAKES = {
    "allowed_mate": "letting your opponent force checkmate",
    "missed_mate": "missing a forced checkmate",
    "hanging": "leaving something your opponent could take at once",
    "allowed_tactic": "letting your opponent win pieces or pawns within a few moves",
    "missed_material": "not taking something you could win at once",
    "missed_tactic": "missing a way to win pieces or pawns within a few moves",
    "missed_recapture": "not taking back, or taking back with the wrong piece",
    "missed_break": "missing a pawn move that attacks an enemy pawn",
}
LESSONS = {
    "allowed_mate": "See your opponent's checkmate threats in time.",
    "missed_mate": "Finish the game when you can force checkmate.",
    "hanging": "Stop leaving things where they can be taken.",
    "allowed_tactic": "See what your opponent threatens before you move.",
    "missed_material": "Take what your opponent leaves for free.",
    "missed_tactic": "Look for moves that win something.",
    "missed_recapture": "Take back when your opponent takes something.",
    "missed_break": "Use your pawns to attack enemy pawns.",
}
TRAINING = "https://lichess.org/training/"
# What to do about each cause, and the Lichess puzzles that train it.
ACTIONS = {
    "allowed_mate": ("Before each move, look at every check your opponent could give next.", "mate"),
    "missed_mate": ("Look at every check first, even the ones that seem to lose a piece.", "mate"),
    "hanging": ("Before each move, ask what your opponent can take.", "hangingPiece"),
    "allowed_tactic": (
        "Before each move, look for your opponent's checks, captures and double attacks.", "defensiveMove"
    ),
    "missed_material": ("On every turn, check which enemy pieces are undefended.", "hangingPiece"),
    "missed_tactic": ("On every turn, look at your own checks, captures and double attacks first.", "advantage"),
    "missed_recapture": ("When your opponent takes something, look at taking back before anything else.", None),
    "missed_break": ("When you have no clear plan, look for a pawn move that attacks an enemy pawn.", None),
}


def count_games(count: int) -> str:
    return f"{count} game" + ("" if count == 1 else "s")


def count_times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def share(part: int, total: int) -> str:
    return f"{part} of {total}" + (f" ({part / total:.0%})" if total >= MIN_FOR_PERCENT else "")


def few_games_hint(games: int) -> str:
    return f" That is only {count_games(games)}, so take it as a hint."


def board_link(fen: str, white: bool) -> str:
    """Link to a board without an engine, seen from the player's side."""
    return f"https://lichess.org/editor/{fen.replace(' ', '_')}?color={'white' if white else 'black'}"
