import pytest

from gambit_ai.config import ConfigError, Settings, load_settings


def write_config(root, text):
    path = root / "data" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)


def test_defaults(tmp_path):
    settings = load_settings(tmp_path, {"username": "alice"})

    assert settings == Settings(username="alice", days=180, time_class="all", workers=4, stockfish=None)


def test_file_overrides_defaults(tmp_path):
    write_config(tmp_path, 'username = "alice"\ndays = 7\ntime_class = "rapid"\nworkers = 2\n')

    assert load_settings(tmp_path, {}) == Settings("alice", 7, "rapid", 2, None)


def test_options_override_the_file(tmp_path):
    write_config(tmp_path, 'username = "alice"\ndays = 7\nworkers = 2\n')

    settings = load_settings(tmp_path, {"username": "bob", "days": 3, "workers": None, "time_class": None})

    assert settings == Settings("bob", 3, "all", 2, None)


def test_the_site(tmp_path):
    assert load_settings(tmp_path, {"username": "alice"}).site == "chess.com"
    write_config(tmp_path, 'username = "alice"\nsite = "lichess"\n')
    assert load_settings(tmp_path, {"site": None}).site == "lichess"
    settings = load_settings(tmp_path, {"site": "chess.com"})
    assert settings.site == "chess.com" and settings.configured_site == "lichess"


def test_relative_stockfish_path_starts_at_the_root(tmp_path):
    write_config(tmp_path, 'username = "alice"\nstockfish = "bin/stockfish"\n')

    assert load_settings(tmp_path, {}).stockfish == tmp_path / "bin" / "stockfish"


def test_absolute_stockfish_path_is_kept(tmp_path):
    write_config(tmp_path, 'username = "alice"\nstockfish = "/opt/stockfish"\n')

    assert str(load_settings(tmp_path, {}).stockfish) == "/opt/stockfish"


@pytest.mark.parametrize(
    "text, overrides, setting",
    [
        ("", {}, "username"),
        ('username = ""', {}, "username"),
        ("username = 5", {}, "username"),
        ("", {"username": "alice", "days": 0}, "days"),
        ('days = "30"', {"username": "alice"}, "days"),
        ("days = 1.5", {"username": "alice"}, "days"),
        ("days = true", {"username": "alice"}, "days"),
        ("days = 10000000000", {"username": "alice"}, "days"),
        ("", {"username": "alice", "workers": 0}, "workers"),
        ('workers = "4"', {"username": "alice"}, "workers"),
        ('time_class = "slow"', {"username": "alice"}, "time_class"),
        ("time_class = [1]", {"username": "alice"}, "time_class"),
        ("", {"username": "alice", "time_class": "slow"}, "time_class"),
        ("stockfish = 3", {"username": "alice"}, "stockfish"),
        ('stockfish = ""', {"username": "alice"}, "stockfish"),
        ('site = "chess24"', {"username": "alice"}, "site"),
        ("site = [1]", {"username": "alice"}, "site"),
        ("", {"username": "alice", "site": "chess24"}, "site"),
        ('configured_site = "lichess"', {"username": "alice"}, "configured_site"),
        ("dayz = 3", {"username": "alice"}, "dayz"),
    ],
)
def test_bad_settings_are_named(tmp_path, text, overrides, setting):
    write_config(tmp_path, text)

    with pytest.raises(ConfigError, match=setting) as error:
        load_settings(tmp_path, overrides)
    assert "\n" not in str(error.value)


@pytest.mark.parametrize("content", [b"username = alice\n", b'username = "\xff"\n'])
def test_unreadable_file_is_named(tmp_path, content):
    write_config(tmp_path, "")
    (tmp_path / "data" / "config.toml").write_bytes(content)

    with pytest.raises(ConfigError, match="config.toml") as error:
        load_settings(tmp_path, {})
    assert "\n" not in str(error.value)
