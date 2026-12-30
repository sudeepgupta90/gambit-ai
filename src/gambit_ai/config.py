"""Settings from data/config.toml and the command line."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

TIME_CLASSES = ("rapid", "blitz", "bullet", "daily", "all")
SITES = ("chess.com", "lichess")
MAX_DAYS = 36500  # a century; far more would overflow the date arithmetic
DEFAULTS = {
    "username": None, "days": 180, "time_class": "all", "workers": 4, "stockfish": None, "site": "chess.com"
}


class ConfigError(Exception):
    """A setting is missing or wrong, in words the user can act on."""


@dataclass(frozen=True)
class Settings:
    username: str
    days: int
    time_class: str
    workers: int
    stockfish: Path | None
    site: str = "chess.com"
    configured_site: str = "chess.com"  # the one a command without --site would use

    @property
    def site_name(self) -> str:
        return self.site.capitalize()


def load_settings(root: Path, overrides: dict) -> Settings:
    """Defaults, then data/config.toml, then the overrides that are not None."""
    path = root / "data" / "config.toml"
    values = DEFAULTS | _read(path)
    configured_site = values["site"]
    values |= {name: value for name, value in overrides.items() if value is not None}

    if not isinstance(values["username"], str) or not values["username"]:
        raise ConfigError(f'Set username = "your-name" in {path}, or use --username.')
    if not _is_whole_number(values["days"]) or values["days"] > MAX_DAYS:
        raise ConfigError(f"days must be a whole number from 1 to {MAX_DAYS}.")
    if not _is_whole_number(values["workers"]):
        raise ConfigError("workers must be a whole number, 1 or more.")
    if values["time_class"] not in TIME_CLASSES:
        raise ConfigError(f"time_class must be one of: {', '.join(TIME_CLASSES)}.")
    if values["site"] not in SITES:
        raise ConfigError(f"site must be one of: {', '.join(SITES)}.")
    stockfish = values["stockfish"]
    if stockfish is not None:
        if not isinstance(stockfish, str) or not stockfish:
            raise ConfigError(f"stockfish must be a path in quotes, in {path}.")
        values["stockfish"] = root / stockfish  # an absolute path stays as it is
    return Settings(**values, configured_site=configured_site)


def _read(path: Path) -> dict:
    try:
        with path.open("rb") as file:
            values = tomllib.load(file)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:  # ValueError covers bad TOML and bad UTF-8
        raise ConfigError(f"Cannot read {path}: {error}") from error
    unknown = values.keys() - DEFAULTS.keys()
    if unknown:
        raise ConfigError(f"Unknown setting in {path}: {', '.join(map(repr, sorted(unknown)))}")
    return values


def _is_whole_number(value) -> bool:
    # bool is a kind of int in Python, but `days = true` is a mistake.
    return type(value) is int and value >= 1
