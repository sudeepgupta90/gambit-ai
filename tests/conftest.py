import copy

import pytest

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


@pytest.fixture
def make_record():
    def make(**overrides):
        return copy.deepcopy(RECORD) | overrides

    return make
