"""Name the themes behind a player's mistakes: ideas that can be looked up and studied."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass

from gambit_ai.facts import GameFacts, MoveFact
from gambit_ai.patterns import EXAMPLES, MIN_OCCURRENCES, OPENING_GAMES, worst_per_game

MIN_CASES = 10  # fewer than this in half a year is no reason to study something
LUCK = 0.001  # strict, because every theme is compared in every opening

TACTICS = {
    "fork": "Forks",
    "skewer": "Skewers",
    "pin": "Pins",
    "discovered attack": "Discovered attacks",
    "trapped piece": "Trapped pieces",
    "removing the defender": "Removing the defender",
    "promotion": "Pawn promotion",
}
LOOSE, MATES, BREAKS = "Loose pieces", "Checkmate patterns", "Pawn breaks"
CENTRE, SILENT = "Centre pawn pushes", "Quiet winning moves"
CAUSES = {
    "hanging": LOOSE,
    "missed_material": LOOSE,
    "missed_mate": MATES,
    "allowed_mate": MATES,
    "missed_break": BREAKS,
}
MEANINGS = {
    "Forks": "One move attacks two things at once.",
    "Skewers": "A piece is attacked and has to move, and the one behind it is lost.",
    "Pins": "A piece cannot move without losing the one behind it.",
    "Discovered attacks": "A piece moves away and opens a line for another.",
    "Trapped pieces": "A piece is attacked and has nowhere safe to go.",
    "Removing the defender": "The piece that guards another is taken or driven away.",
    "Pawn promotion": "A pawn gets through and becomes a queen.",
    LOOSE: "A piece can be taken for nothing, or for less than it is worth.",
    MATES: "The king can be checkmated by force.",
    BREAKS: "A pawn move attacks an enemy pawn, to open lines or free your pieces.",
    SILENT: "A move that takes nothing and gives no check, but wins something soon after.",
    CENTRE: "The better move was to push the d-pawn or e-pawn.",
}
QUIET = {"pawn", "no_material"}  # mistakes for which the report has no cause
LOUD = set("x+#=")  # in the notation of captures, checks and promotions
ALLOWED = {"hanging", "allowed_tactic", "allowed_mate"}
CENTRE_PUSH = re.compile("[de][1-8]")  # captures have an x after the first letter


@dataclass(frozen=True)
class Theme:
    name: str
    missed: int
    allowed: int  # what the player's move let the opponent do
    games: int
    opponents_missed: int
    opponents_allowed: int
    examples: list[MoveFact]  # the costliest, from different games
    opening: tuple[str, str] | None  # its name and the player's colour, if the theme stands out there
    opening_games: int  # with the theme
    opening_played: int


def find_themes(games: list[GameFacts], shown: Collection[tuple[str, int]] = ()) -> list[Theme]:
    """Return the themes that come up often enough to study, the costliest first.

    The positions already `shown` elsewhere, by game and half-move, are not used as examples.
    """
    cases, opponents = defaultdict(list), Counter()
    for facts in games:
        for move in facts.moves:
            if name := theme_of(move):
                cases[name].append((facts, move))
        opponents.update(
            (name, move.cause.key in ALLOWED) for move in facts.opponent_moves if (name := theme_of(move))
        )
    themes = []
    for name, found in cases.items():
        seen = {facts.game.id for facts, _ in found}
        if len(found) < MIN_CASES or len(seen) < MIN_OCCURRENCES:
            continue
        allowed = sum(move.cause.key in ALLOWED for _, move in found)
        fresh = worst_per_game(games, lambda move: theme_of(move) == name and (move.game.id, move.ply) not in shown)
        theirs = opponents[name, False], opponents[name, True]
        theme = Theme(
            name, len(found) - allowed, allowed, len(seen), *theirs, fresh[:EXAMPLES], *_opening(games, seen)
        )
        themes.append((sum(move.loss for _, move in found), theme))
    themes.sort(key=lambda pair: pair[0], reverse=True)
    return [theme for _, theme in themes]


def theme_of(move: MoveFact) -> str | None:
    """Name the theme of a mistake, or return None if it has none that is certain."""
    if not move.cause:
        return None
    if move.cause.tactic:
        return TACTICS.get(move.cause.tactic)
    if move.cause.key == "missed_material" and "=" in move.best:
        return TACTICS["promotion"]
    if move.cause.key == "missed_tactic":
        return None if set(move.best) & LOUD else SILENT
    if move.cause.key in QUIET:
        return CENTRE if move.phase != "endgame" and CENTRE_PUSH.match(move.best) else None
    return CAUSES.get(move.cause.key)


def _opening(games: list[GameFacts], seen: set[str]) -> tuple[tuple[str, str] | None, int, int]:
    """Return the opening in which the theme comes up more often than elsewhere, beyond luck."""
    played = defaultdict(set)
    for facts in games:
        if facts.opening and facts.opening.family:
            played[facts.opening.family, "White" if facts.game.player_is_white else "Black"].add(facts.game.id)
    best, least = (None, 0, 0), LUCK
    for opening, ids in played.items():
        with_theme, elsewhere = len(ids & seen), len(games) - len(ids)
        if len(ids) < OPENING_GAMES or with_theme < MIN_OCCURRENCES or not elsewhere:
            continue
        luck = _at_least(with_theme, len(ids), len(seen), len(games))
        if luck < least:
            best, least = (opening, with_theme, len(ids)), luck
    return best


def _at_least(hits: int, drawn: int, marked: int, total: int) -> float:
    """Return the chance of `hits` or more marked games among `drawn` ones picked at random from `total`."""
    ways = sum(math.comb(marked, k) * math.comb(total - marked, drawn - k) for k in range(hits, min(drawn, marked) + 1))
    return ways / math.comb(total, drawn)
