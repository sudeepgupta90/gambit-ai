"""Keep downloaded games and engine evaluations in SQLite."""

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from gambit_ai.chesscom import Game


@dataclass(frozen=True)
class PositionEval:
    ply: int  # half-moves played before this position
    depth: int
    cp: int  # from the side to move's view
    best: str | None  # UCI; None when the game is over
    line: tuple[str, ...] = ()  # the best play for both sides, UCI, starting with `best`
    mate: int | None = None  # moves to a forced mate; negative if the side to move gets mated
    second: int | None = None  # score of the second-best move; None if there is only one


# Chess.com usernames ignore case. Each player has their own view of a game,
# so games are keyed by username as well as id.
SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    username TEXT COLLATE NOCASE, id TEXT, end_time INTEGER, time_class TEXT, data TEXT,
    PRIMARY KEY (username, id)
);
CREATE TABLE IF NOT EXISTS final_months (
    username TEXT COLLATE NOCASE, year INTEGER, month INTEGER,
    PRIMARY KEY (username, year, month)
);
CREATE TABLE IF NOT EXISTS evals (
    game_id TEXT, settings TEXT, ply INTEGER, depth INTEGER, cp INTEGER, best TEXT, line TEXT, mate INTEGER,
    second INTEGER,
    PRIMARY KEY (game_id, ply)
);
"""


class Store:
    def __init__(self, path: Path | str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self._prepare()

    def _prepare(self) -> None:
        """Create the tables, or bring an older database up to date."""
        [version] = self.db.execute("PRAGMA user_version").fetchone()
        if version > SCHEMA_VERSION:
            self.db.close()
            raise sqlite3.DatabaseError("this database was made by a newer version of gambit")
        if version < 2:
            # Version 1 had no engine lines, so its games need analysing again.
            self.db.execute("DROP TABLE IF EXISTS evals")
        self.db.executescript(f"{SCHEMA} PRAGMA user_version = {SCHEMA_VERSION};")

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc_info) -> None:
        self.db.close()

    def save_month(self, username: str, year: int, month: int, games: list[Game], final: bool) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO games VALUES (?, ?, ?, ?, ?)",
                [(username, g.id, g.end_time, g.time_class, json.dumps(asdict(g))) for g in games],
            )
            if final:
                self.db.execute("INSERT OR IGNORE INTO final_months VALUES (?, ?, ?)", (username, year, month))

    def is_final(self, username: str, year: int, month: int) -> bool:
        query = "SELECT 1 FROM final_months WHERE username = ? AND year = ? AND month = ?"
        return self.db.execute(query, (username, year, month)).fetchone() is not None

    def games(self, username: str, since: int, time_class: str = "all") -> list[Game]:
        """Return the player's games that ended at or after `since`, oldest first."""
        rows = self.db.execute(
            "SELECT data FROM games WHERE username = ? AND end_time >= ?"
            " AND ? IN ('all', time_class) ORDER BY end_time",
            (username, since, time_class),
        )
        return [Game(**json.loads(data)) for (data,) in rows]

    def save_evals(self, game_id: str, settings: str, evals: list[PositionEval]) -> None:
        with self.db:
            self.db.execute("DELETE FROM evals WHERE game_id = ?", (game_id,))
            self.db.executemany(
                "INSERT INTO evals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (game_id, settings, e.ply, e.depth, e.cp, e.best, " ".join(e.line), e.mate, e.second)
                    for e in evals
                ],
            )

    def evals(self, game_id: str, settings: str) -> list[PositionEval] | None:
        """Return the game's evaluations made with these settings, or None if there are none."""
        rows = self.db.execute(
            "SELECT ply, depth, cp, best, line, mate, second FROM evals"
            " WHERE game_id = ? AND settings = ? ORDER BY ply",
            (game_id, settings),
        ).fetchall()
        return [
            PositionEval(ply, depth, cp, best, tuple(line.split()), mate, second)
            for ply, depth, cp, best, line, mate, second in rows
        ] or None
