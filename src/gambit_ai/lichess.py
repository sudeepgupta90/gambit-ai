"""Download games from Lichess's public API, which needs no account."""

import json
import time
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from gambit_ai.chesscom import UNREADABLE, USER_AGENT, Game, NetworkError, UnknownPlayer
from gambit_ai.store import Span, Store

API = "https://lichess.org/api/games"
TIMEOUT_SECONDS = 60
PAUSES = (60, 120)  # seconds to leave a busy server alone; Lichess asks for a full minute
EARLIEST = 1356998400070  # the API takes no time before this
MOST_IDS = 300  # in one request
BATCH = 100  # games saved at once, about four seconds of download

UNFINISHED = {"created", "started"}
# In Chess.com's words, as far as it has them.
TIME_CLASSES = {"ultraBullet": "bullet", "classical": "rapid", "correspondence": "daily"}
LOSSES = {"resign": "resigned", "mate": "checkmated", "outoftime": "timeout", "timeout": "abandoned"}
DRAWS = {
    "draw": "agreed",  # or by repetition or the 50-move rule: Lichess does not say
    "timeout": "agreed",  # the opponent left, and the player took a draw
    "stalemate": "stalemate",
    "outoftime": "timevsinsufficient",
    "insufficientMaterialClaim": "insufficient",
}


def parse_game(record: dict, username: str) -> Game | None:
    """Turn an API record into a Game, or None if it is not one to learn from.

    That is a variant, a game from a set-up position, against the computer or against someone without a rating,
    without moves, without a result, or not theirs.
    """
    if record["variant"] != "standard" or "initialFen" in record or not record.get("moves"):
        return None
    sides = record["players"]
    if any("aiLevel" in side or "rating" not in side for side in sides.values()):
        return None
    names = {colour: side.get("user", {}).get("name", "").lower() for colour, side in sides.items()}
    if username.lower() not in names.values():
        return None
    colour, other = ("white", "black") if names["white"] == username.lower() else ("black", "white")
    result = _result(record, colour)
    if result is None:
        return None
    return Game(
        id=f"https://lichess.org/{record['id']}",
        end_time=record["lastMoveAt"] // 1000,
        time_class=TIME_CLASSES.get(record["speed"], record["speed"]),
        time_control=_time_control(record),
        player_is_white=colour == "white",
        player_rating=sides[colour]["rating"],
        opponent_rating=sides[other]["rating"],
        player_result=result,
        opening="Unknown",  # the name comes from our own table
        pgn=_pgn(record),
    )


def _result(record: dict, colour: str) -> str | None:
    status, winner = record["status"], record.get("winner")
    if status in UNFINISHED or status == "aborted":
        return None
    if winner is None:
        return DRAWS.get(status)
    return "win" if winner == colour else LOSSES.get(status, status)


def _time_control(record: dict) -> str:
    if clock := record.get("clock"):
        return f"{clock['initial']}+{clock['increment']}"
    return f"1/{record.get('daysPerTurn', 0) * 86400}"  # 0 if there is no limit


def _pgn(record: dict) -> str:
    """Return the moves with the clock times after them, if these say how long a move took."""
    moves = record["moves"].split()
    clocks = record.get("clocks", [])
    # In a tournament a player can go berserk and give up the increment, which this answer does not say.
    if "arenaTour" in record and record.get("clock", {}).get("increment"):
        clocks = []
    words = []
    for ply, move in enumerate(moves):
        if ply % 2 == 0:
            words.append(f"{ply // 2 + 1}.")
        words.append(move)
        # The clocks only start running at the second move of each side.
        if 2 <= ply < len(clocks):
            minutes, hundredths = divmod(clocks[ply], 6000)
            words.append(f"{{[%clk {minutes // 60}:{minutes % 60:02}:{hundredths / 100:05.2f}]}}")
    result = {"white": "1-0", "black": "0-1"}.get(record.get("winner"), "1/2-1/2")
    return " ".join([*words, result])


def download(
    store: Store,
    username: str,
    since: datetime,
    opener=urllib.request.urlopen,
    sleep=time.sleep,
    unreadable: Callable[[str], None] = lambda link: None,
) -> None:
    """Store the games that started since then and are not stored yet. Whatever stops it, the games so far are kept.

    Call `unreadable` with the link of each game that is left out because its record makes no sense.
    """

    def games_of(sort: str, **period: int) -> Iterator[dict]:
        # Without `ongoing`, a game still being played would be missed for good once a newer one is stored.
        # Do not add `perfType`: Lichess then uses its search, which has no such games and sorts otherwise.
        query = urlencode({**period, "sort": sort, "clocks": "true", "ongoing": "true"})
        return _records(f"{API}/user/{quote(username.lower(), safe='')}?{query}", None, opener, sleep)

    # This computer's clock can be wrong, so apart from `first` every time here is one that Lichess gave.
    first = max(int(since.timestamp() * 1000), EARLIEST)
    span = store.lichess_span(username)
    if span:
        if span.open:
            asked = span.open[:MOST_IDS]
            records = list(_records(f"{API}/export/_ids?clocks=true", ",".join(asked).encode(), opener, sleep))
            deleted = set(asked) - {record["id"] for record in records}
            span = replace(span, open=tuple(id for id in span.open if id not in deleted))
            span = _keep(store, username, records, span, unreadable)
        span = _keep(store, username, games_of("dateAsc", since=span.next), span, unreadable, "next")
    if span is None or first < span.start:
        # Lichess leaves out games from the very moment of `until`.
        until = {"until": span.start + 1} if span else {}
        span = _keep(store, username, games_of("dateDesc", since=first, **until), span, unreadable, "start")
        if span:
            store.save_lichess(username, [], replace(span, start=first))


def _keep(
    store: Store,
    username: str,
    records: Iterable[dict],
    span: Span | None,
    unreadable: Callable[[str], None],
    edge: str | None = None,
) -> Span | None:
    """Store the games in batches, also if the records break off, and move this edge of the span along with them.

    Without a span, start one at the first record, if there is any.
    """
    games = []
    try:
        for record in records:
            try:
                game, again = parse_game(record, username), record["status"] in UNFINISHED
            except UNREADABLE:
                game, again = None, True
                unreadable(f"https://lichess.org/{record['id']}")
            if game:
                games.append(game)
            span = span or Span(record["createdAt"], record["createdAt"])
            still_open = [id for id in span.open if id != record["id"]]
            if again:
                still_open.append(record["id"])
            span = replace(span, open=tuple(still_open), **({edge: record["createdAt"]} if edge else {}))
            if len(games) == BATCH:
                store.save_lichess(username, games, span)
                games = []
    finally:
        if span:
            store.save_lichess(username, games, span)
    return span


def _records(url: str, ids: bytes | None, opener, sleep) -> Iterator[dict]:
    """Yield the games of an answer as they come in. Ask again after a pause if there were too many requests."""
    request = urllib.request.Request(
        url, data=ids, headers={"User-Agent": USER_AGENT, "Accept": "application/x-ndjson"}
    )
    try:
        with _open(request, opener, sleep) as response:
            for line in _lines(response):
                if line.strip():
                    record = json.loads(line)
                    if "id" not in record or "createdAt" not in record:
                        raise ValueError("an answer that is not a game")
                    yield record
    except HTTPException as error:
        raise NetworkError("The connection to Lichess broke off") from error
    except (OSError, ValueError) as error:
        raise NetworkError(f"Could not read games from Lichess: {error}") from error


def _lines(response) -> Iterator[bytes]:
    # Reading line by line would be simpler, but http.client then takes a connection that broke for the end of the answer.
    rest = b""
    while data := response.read1():
        *lines, rest = (rest + data).split(b"\n")
        yield from lines
    yield rest


def _open(request: urllib.request.Request, opener, sleep):
    for pause in (*PAUSES, None):
        try:
            return opener(request, timeout=TIMEOUT_SECONDS)
        except HTTPError as error:
            error.close()
            if error.code == 404:
                raise UnknownPlayer from error
            if error.code != 429:
                raise NetworkError(f"Lichess answered with HTTP {error.code}") from error
            if pause is None:
                raise NetworkError("Lichess says there were too many requests") from error
        sleep(pause)
