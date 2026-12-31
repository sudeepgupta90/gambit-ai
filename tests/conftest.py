import copy
import io
import json
import os
from http.client import IncompleteRead
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

# Typer reads these when it is imported, and would then colour the help, which splits the names of the options.
for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
    os.environ.pop(name, None)

RECORD = {
    "url": "https://www.chess.com/game/live/1",
    "pgn": '[Event "Live Chess"]\n[White "Alice"]\n[Black "Bob"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n',
    "time_control": "900+10",
    "end_time": 1798600000,
    "rated": True,
    "time_class": "rapid",
    "rules": "chess",
    "white": {"username": "Alice", "rating": 1000, "result": "win"},
    "black": {"username": "Bob", "rating": 1010, "result": "resigned"},
    "eco": "https://www.chess.com/openings/Kings-Pawn-Opening-1...e5",
}
LICHESS_RECORD = {
    "id": "abcd1234",
    "rated": True,
    "variant": "standard",
    "speed": "blitz",
    "perf": "blitz",
    "createdAt": 1798599000000,
    "lastMoveAt": 1798600000500,
    "status": "resign",
    "source": "pool",
    "players": {
        "white": {"user": {"name": "Alice", "id": "alice"}, "rating": 1000, "ratingDiff": 5},
        "black": {"user": {"name": "Bob", "id": "bob"}, "rating": 1010, "ratingDiff": -5},
    },
    "winner": "white",
    "moves": "e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6 O-O O-O",
    "clock": {"initial": 180, "increment": 2, "totalTime": 260},
}


@pytest.fixture
def make_record():
    def make(**overrides):
        return copy.deepcopy(RECORD) | overrides

    return make


@pytest.fixture
def make_lichess_record():
    def make(**overrides):
        return copy.deepcopy(LICHESS_RECORD) | overrides

    return make


class Stream(io.BytesIO):
    """An answer that can break off after some lines, or be interrupted there."""

    def __init__(self, lines, failure=None):
        super().__init__(b"".join(lines))
        self.failure = failure

    def read1(self, size=-1):
        line = self.readline()
        if not line and self.failure:
            raise self.failure
        return line


class FakeLichess:
    """Stands in for urlopen: answers from `games` as lichess.org does, or raises the next of `errors`."""

    def __init__(self, *games):
        self.games = list(games)
        self.errors = []
        self.breaks = []  # (lines sent, error raised then), for the next answers
        self.requests = []
        self.answers = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if self.errors:
            raise self.errors.pop(0)
        address = urlsplit(request.full_url)
        query = {name: value for name, [value] in parse_qs(address.query).items()}
        if request.data is not None:
            assert address.path == "/api/games/export/_ids"
            wanted = request.data.decode().split(",")
            found = [g for g in self.games if g["id"] in wanted]
        else:
            player = unquote(address.path.rpartition("/")[2])
            since, until = int(query.get("since", 0)), int(query.get("until", 10**15))
            found = [
                g
                for g in self.games
                if player in [side.get("user", {}).get("id") for side in g["players"].values()]
                and since <= g["createdAt"] < until
                and (g["status"] != "started" or query.get("ongoing") == "true")
            ]
            found.sort(key=lambda g: g["createdAt"], reverse=query.get("sort") != "dateAsc")
        lines = [json.dumps(g).encode() + b"\n" for g in found]
        count, error = self.breaks.pop(0) if self.breaks else (len(lines), None)
        self.answers.append(Stream(lines[:count], error))
        return self.answers[-1]

    @property
    def asked(self):
        """The query of each request for a player's games, and the ids of each request for some games."""
        return [
            r.data.decode() if r.data is not None else dict(parse_qs(urlsplit(r.full_url).query))
            for r in self.requests
        ]


@pytest.fixture
def fake_lichess():
    return FakeLichess


@pytest.fixture
def broken():
    return IncompleteRead(b"")
