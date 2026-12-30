import hashlib
import io
import os
import platform
import tarfile
from pathlib import Path
from urllib.error import URLError

import pytest

from gambit_ai.stockfish import EngineSetupError, find_stockfish, install_stockfish

BINARY = b"#!/bin/sh\necho fake engine\n"


def make_executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(BINARY)
    path.chmod(0o755)
    return path


def make_archive():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in [("stockfish/README.md", b"readme"),
                           ("stockfish/stockfish-linux-x86-64-universal", BINARY)]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


ARCHIVE = make_archive()
ARCHIVE_SHA256 = hashlib.sha256(ARCHIVE).hexdigest()


def serving(data):
    return lambda request, timeout: io.BytesIO(data)


@pytest.fixture(autouse=True)
def linux(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")


def installed_files(root):
    return sorted(path.name for path in (root / "engines").iterdir())


def test_lookup_order(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    assert find_stockfish(None, tmp_path) is None

    on_path = make_executable(tmp_path / "bin" / "stockfish")
    assert find_stockfish(None, tmp_path) == on_path

    local = make_executable(tmp_path / "engines" / "stockfish")
    assert find_stockfish(None, tmp_path) == local

    configured = make_executable(tmp_path / "elsewhere" / "stockfish")
    assert find_stockfish(configured, tmp_path) == configured


def test_missing_configured_path_is_an_error(tmp_path):
    make_executable(tmp_path / "engines" / "stockfish")
    missing = tmp_path / "nowhere" / "stockfish"
    with pytest.raises(EngineSetupError, match=str(missing)):
        find_stockfish(missing, tmp_path)


def test_found_paths_are_absolute(tmp_path, monkeypatch):
    make_executable(tmp_path / "bin" / "stockfish")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "bin")
    assert find_stockfish(None, Path(".")) == tmp_path / "bin" / "stockfish"

    make_executable(tmp_path / "engines" / "stockfish")
    assert find_stockfish(None, Path(".")) == tmp_path / "engines" / "stockfish"

    make_executable(tmp_path / "stockfish")
    assert find_stockfish(Path("stockfish"), Path(".")) == tmp_path / "stockfish"


@pytest.mark.parametrize("configured", [True, False])
def test_file_that_is_not_executable_is_an_error(tmp_path, configured):
    path = make_executable(tmp_path / "engines" / "stockfish")
    path.chmod(0o644)
    with pytest.raises(EngineSetupError, match=str(path)):
        find_stockfish(path if configured else None, tmp_path)


def test_install_extracts_an_executable(tmp_path):
    path = install_stockfish(tmp_path, serving(ARCHIVE), ARCHIVE_SHA256)

    assert path == tmp_path / "engines" / "stockfish"
    assert path.read_bytes() == BINARY
    assert os.access(path, os.X_OK)
    assert installed_files(tmp_path) == ["stockfish"]


def test_wrong_checksum_installs_nothing(tmp_path):
    with pytest.raises(EngineSetupError, match="checksum"):
        install_stockfish(tmp_path, serving(ARCHIVE), "0" * 64)
    assert installed_files(tmp_path) == []


class BrokenDownload(io.BytesIO):
    """Gives some bytes, then loses the connection."""

    def read(self, size=-1):
        if self.tell():
            raise URLError("connection lost")
        return super().read(10)


def test_failed_download_installs_nothing(tmp_path):
    with pytest.raises(EngineSetupError, match="connection lost"):
        install_stockfish(tmp_path, lambda request, timeout: BrokenDownload(ARCHIVE), ARCHIVE_SHA256)
    assert installed_files(tmp_path) == []


def test_unsupported_platform(tmp_path, monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")

    def opener(request, timeout):
        pytest.fail("no download should start")

    with pytest.raises(EngineSetupError, match="brew install stockfish"):
        install_stockfish(tmp_path, opener)
