"""Find the patterns that repeat across games."""

from dataclasses import dataclass

from gambit_ai.facts import GameFacts, MoveFact


@dataclass(frozen=True)
class Pattern:
    key: str
    title: str
    occurrences: int
    opportunities: int
    total_loss: float
    examples: list[MoveFact]


@dataclass(frozen=True)
class Rate:
    label: str
    mistakes: int
    moves: int


@dataclass(frozen=True)
class OpeningRow:
    colour: str
    family: str
    games: int
    score: float
    win_chance_move_11: float | None


@dataclass(frozen=True)
class Context:
    reached_winning: int
    winning_not_won: int
    resignations: int
    early_resignations: list[GameFacts]
    phases: list[Rate]
    time_spent: list[Rate]
    openings: list[OpeningRow]
