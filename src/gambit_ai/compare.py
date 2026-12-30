"""Tell a real change between two groups of games from luck."""

import math
import random
from statistics import NormalDist

SHUFFLES = 4000
POWER = 0.8  # how often a drop by half must show before the games count as enough
MOST_GAMES = 1000  # do not ask a player to wait for more

Tally = tuple[float, float]  # of one game: how much was counted, and out of how many


def rate(games: list[Tally]) -> float | None:
    total = sum(out_of for _, out_of in games)
    return sum(count for count, _ in games) / total if total else None


def moved(before: list[Tally], since: list[Tally], luck: float) -> int:
    """Return 1 if the rate rose and -1 if it fell by more than luck explains, else 0.

    Shuffles whole games between the two groups, because the moves of one game depend on each other. Luck explains the
    change if at least a share `luck` of the shuffles move the rate as far in the same direction.
    """
    old, new = rate(before), rate(since)
    if old is None or new is None or old == new:
        return 0
    direction = 1 if new > old else -1
    change = abs(new - old) - 1e-9  # equal changes may differ in the last digit
    games = sorted(before + since)  # so that the same games always give the same answer
    count, out_of = (sum(column) for column in zip(*games))
    shuffled = random.Random(1)
    as_far = 0
    for _ in range(SHUFFLES):
        picked = shuffled.sample(games, len(since))
        picked_count, picked_out_of = (sum(column) for column in zip(*picked))
        if 0 < picked_out_of < out_of:
            rest = (count - picked_count) / (out_of - picked_out_of)
            as_far += direction * (picked_count / picked_out_of - rest) >= change
            if as_far >= luck * SHUFFLES:
                return 0
    return direction


def games_needed(before: list[Tally], luck: float) -> int | None:
    """Return after about how many new games `moved` would show a drop by half, or None if that takes too many."""
    old = rate(before)
    if not old:
        return None
    count = len(before)
    size = sum(out_of for _, out_of in before) / count
    # How much the rate varies from game to game, now and if half of the cases were gone.
    noise = sum((cases - old * out_of) ** 2 for cases, out_of in before) / count / size**2
    halved = (noise + old / size) / 4
    strict, sure = NormalDist().inv_cdf(1 - luck), NormalDist().inv_cdf(POWER)
    for new in range(10, MOST_GAMES + 1, 10):
        mixed = (count * noise + new * halved) / (count + new)
        by_luck = math.sqrt(mixed * (1 / count + 1 / new))
        if strict * by_luck + sure * math.sqrt(noise / count + halved / new) <= old / 2:
            return new
    return None
