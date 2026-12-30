"""Turn a game and its evaluations into facts about each player move."""

from dataclasses import dataclass

from gambit_ai.chesscom import Game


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
    clock_left: float | None  # before the move
    best_gain: int
    reply_gain: int  # the best reply's gain minus what the move captured
    best_is_break: bool


@dataclass(frozen=True)
class GameFacts:
    game: Game
    moves: list[MoveFact]  # player moves only
    final_win_chance: float  # player's view
