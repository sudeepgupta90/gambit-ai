"""Download games from Chess.com's public API."""

import json
import re
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote

import chess

API = "https://api.chess.com/pub/player"
USER_AGENT = "gambit-ai/0.1"
TIMEOUT_SECONDS = 30
PAUSES = (10, 30)  # seconds before asking a busy server again, if it does not say how long
LONGEST_PAUSE = 60

DRAWS = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
FAMILY = re.compile(r".*?-(?:Opening|Defense|Game|Gambit|Attack|System)(?=-|$)")
FIRST_MOVE_NUMBER = re.compile(r"-\d+\.")
FEN_HEADER = re.compile(r'^\[FEN "([^"]*)"\]', re.MULTILINE)
UNREADABLE = (KeyError, TypeError, AttributeError)  # what parsing a record raises if a field is missing or odd


class UnknownPlayer(Exception):
    """Chess.com has no player with this username."""


class NetworkError(Exception):
    """Chess.com could not be reached or gave an unusable answer."""


class ServerBusy(NetworkError):
    """Chess.com got too many requests. `pause` is the wait it asks for in seconds, or 0 if it does not say."""

    def __init__(self, retry_after: str) -> None:
        super().__init__("Chess.com says there were too many requests")
        self.pause = int(retry_after) if retry_after.isdecimal() else 0


@dataclass(frozen=True)
class Game:
    id: str
    end_time: int
    time_class: str
    time_control: str
    player_is_white: bool
    player_rating: int
    opponent_rating: int
    player_result: str
    opening: str
    pgn: str

    @property
    def score(self) -> float:
        if self.player_result == "win":
            return 1.0
        return 0.5 if self.player_result in DRAWS else 0.0


def parse_game(record: dict, username: str) -> Game | None:
    """Turn an API record into a Game, or None if it is not one to learn from.

    That is a chess variant, a game from a set-up position, without moves, or not theirs.
    """
    if record["rules"] != "chess" or "pgn" not in record or _is_set_up(record):
        return None
    names = [record[colour]["username"].lower() for colour in ("white", "black")]
    if username.lower() not in names:
        return None
    is_white = names[0] == username.lower()
    player, opponent = record["white"], record["black"]
    if not is_white:
        player, opponent = opponent, player
    return Game(
        id=record["url"],
        end_time=record["end_time"],
        time_class=record["time_class"],
        time_control=record["time_control"],
        player_is_white=is_white,
        player_rating=player["rating"],
        opponent_rating=opponent["rating"],
        player_result=player["result"],
        opening=opening_family(record.get("eco", "")),
        pgn=record["pgn"],
    )


def _is_set_up(record: dict) -> bool:
    header = FEN_HEADER.search(record["pgn"])
    starts = (record.get("initial_setup"), header and header[1])
    # The last two fields only count moves.
    return any(fen and fen.split()[:4] != chess.STARTING_FEN.split()[:4] for fen in starts)


def opening_family(eco_url: str) -> str:
    slug = eco_url.rsplit("/", 1)[-1]
    if not slug:
        return "Unknown"
    match = FAMILY.match(slug)
    family = match.group() if match else FIRST_MOVE_NUMBER.split(slug)[0]
    return family.replace("-", " ")


def months_between(start: datetime, end: datetime) -> list[tuple[int, int]]:
    first = start.year * 12 + start.month - 1
    last = end.year * 12 + end.month - 1
    return [(n // 12, n % 12 + 1) for n in range(first, last + 1)]


def fetch_month(username: str, year: int, month: int, opener=urllib.request.urlopen, sleep=time.sleep) -> list[dict]:
    """Return the API's records of every game the player finished in a month."""
    for pause in PAUSES:
        try:
            return _fetch(username, year, month, opener)
        except ServerBusy as busy:
            sleep(min(busy.pause or pause, LONGEST_PAUSE))
    return _fetch(username, year, month, opener)


def _fetch(username: str, year: int, month: int, opener) -> list[dict]:
    player = quote(username.lower(), safe="")
    url = f"{API}/{player}/games/{year}/{month:02}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)["games"]
    except HTTPError as error:
        error.close()
        if error.code == 404:
            raise UnknownPlayer(username) from error
        if error.code == 429:
            raise ServerBusy(error.headers.get("Retry-After") or "") from error
        raise NetworkError(f"Chess.com answered with HTTP {error.code}") from error
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        raise NetworkError(f"Could not read games from Chess.com: {error}") from error
