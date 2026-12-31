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


@dataclass(frozen=True)
class Span:
    """The time for which a player's Lichess games are stored, in milliseconds, by the start of the games."""

    start: int
    next: int  # where the next download begins
    open: tuple[str, ...] = ()  # IDs of games in it to ask for again: still being played, or unreadable


# Usernames ignore case on both sites. Each player has their own view of a game,
# so games are keyed by username as well as id. The id is a link, so it differs between the sites.
SCHEMA_VERSION = 3
SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    username TEXT COLLATE NOCASE, id TEXT, end_time INTEGER, time_class TEXT, data TEXT,
    site TEXT NOT NULL DEFAULT 'chess.com',
    PRIMARY KEY (username, id)
);
CREATE TABLE IF NOT EXISTS lichess_spans (
    username TEXT COLLATE NOCASE PRIMARY KEY, start INTEGER, next INTEGER, open TEXT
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
        try:
            self._prepare()
        except BaseException:
            self.db.close()
            raise

    def _prepare(self) -> None:
        """Create the tables, or bring an older database up to date."""
        if self._version() == SCHEMA_VERSION:
            return
        with self.db:
            # Another run may be doing the same: wait for it, and only then look at what is left to do.
            self.db.execute("BEGIN IMMEDIATE")
            self._upgrade(self._version())

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    def _upgrade(self, version: int) -> None:
        if version > SCHEMA_VERSION:
            raise sqlite3.DatabaseError("this database was made by a newer version of gambit")
        if version < 2:
            # Version 1 had no engine lines, so its games need analysing again.
            self.db.execute("DROP TABLE IF EXISTS evals")
        columns = [name for _, name, *_ in self.db.execute("PRAGMA table_info(games)")]
        if columns and "site" not in columns:  # version 2 knew only Chess.com
            self.db.execute("ALTER TABLE games ADD COLUMN site TEXT NOT NULL DEFAULT 'chess.com'")
        for statement in SCHEMA.split(";"):  # not executescript, which would end the transaction first
            self.db.execute(statement)
        self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc_info) -> None:
        self.db.close()

    def save_month(self, username: str, year: int, month: int, games: list[Game], final: bool) -> None:
        with self.db:
            self._save_games(username, games, "chess.com")
            if final:
                self.db.execute("INSERT OR IGNORE INTO final_months VALUES (?, ?, ?)", (username, year, month))

    def save_lichess(self, username: str, games: list[Game], span: Span) -> None:
        with self.db:
            self._save_games(username, games, "lichess")
            self.db.execute(
                "INSERT OR REPLACE INTO lichess_spans VALUES (?, ?, ?, ?)",
                (username, span.start, span.next, " ".join(span.open)),
            )

    def lichess_span(self, username: str) -> Span | None:
        row = self.db.execute("SELECT start, next, open FROM lichess_spans WHERE username = ?", (username,)).fetchone()
        return row and Span(row[0], row[1], tuple(row[2].split()))

    def _save_games(self, username: str, games: list[Game], site: str) -> None:
        self.db.executemany(
            "INSERT OR REPLACE INTO games VALUES (?, ?, ?, ?, ?, ?)",
            [(username, g.id, g.end_time, g.time_class, json.dumps(asdict(g)), site) for g in games],
        )

    def is_final(self, username: str, year: int, month: int) -> bool:
        query = "SELECT 1 FROM final_months WHERE username = ? AND year = ? AND month = ?"
        return self.db.execute(query, (username, year, month)).fetchone() is not None

    def games(self, username: str, since: int, time_class: str = "all", site: str = "chess.com") -> list[Game]:
        """Return the player's games on this site that ended at or after `since`, oldest first."""
        rows = self.db.execute(
            "SELECT data FROM games WHERE username = ? AND site = ? AND end_time >= ?"
            " AND ? IN ('all', time_class) ORDER BY end_time",
            (username, site, since, time_class),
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
