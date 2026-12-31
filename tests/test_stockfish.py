import hashlib
import io
import os
import platform
import tarfile
import zipfile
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


LINUX_MEMBER = "stockfish/stockfish-linux-x86-64-universal"


def make_tar(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in members.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


def make_zip(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def checksum(data):
    return hashlib.sha256(data).hexdigest()


ARCHIVE = make_tar({"stockfish/README.md": b"readme", LINUX_MEMBER: BINARY})
ARCHIVE_SHA256 = checksum(ARCHIVE)


def serving(data):
    return lambda request, timeout: io.BytesIO(data)


def pretend(monkeypatch, system, machine="x86_64"):
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)


@pytest.fixture(autouse=True)
def linux(monkeypatch):
    pretend(monkeypatch, "Linux")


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


# The official Stockfish 19 builds, with their published checksums.
LINUX_X86 = ("linux-x86-64-universal.tar.gz", "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f")
LINUX_ARM = ("linux-arm64-universal.tar.gz", "fe26cfd1d9db4c8af3d21e24d9ff34cacb31c1f940085a7583da11796f2bac01")
LINUX_RISCV = ("linux-riscv64-universal.tar.gz", "d4b4d118c003bc669a939d9fb208e3ef6b367730fd79a70dbc278b18475df3d1")
MACOS = ("macos-universal.tar.gz", "a1f0e3bcc5a6927a11fe6fc8e54a779754645f3c2bae2cf13420fd1957adaa77")
WINDOWS_X86 = ("windows-x86-64-universal.zip", "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7")
WINDOWS_ARM = ("windows-arm64-universal.zip", "8372ad3f0d7276deb2c70f801f541ec7db463219fc6d9c7592864e542aa4f401")


class PublishedDigest:
    def __init__(self, value):
        self.value = value

    def hexdigest(self):
        return self.value


@pytest.mark.parametrize("system, machine, build", [
    ("Linux", "x86_64", LINUX_X86),
    ("Linux", "AMD64", LINUX_X86),
    ("Linux", "x64", LINUX_X86),
    ("Linux", "aarch64", LINUX_ARM),
    ("Linux", "arm64", LINUX_ARM),
    ("Linux", "riscv64", LINUX_RISCV),
    ("Darwin", "x86_64", MACOS),
    ("Darwin", "arm64", MACOS),
    ("Windows", "AMD64", WINDOWS_X86),
    ("Windows", "amd64", WINDOWS_X86),
    ("Windows", "ARM64", WINDOWS_ARM),
])
def test_installs_the_build_for_this_computer(tmp_path, monkeypatch, system, machine, build):
    pretend(monkeypatch, system, machine)
    name, published = build
    windows = system == "Windows"
    member = "stockfish/stockfish-" + name.removesuffix(".zip").removesuffix(".tar.gz") + (".exe" if windows else "")
    archive = (make_zip if windows else make_tar)({"stockfish/README.md": b"readme", member: BINARY})
    # The fake download cannot have the real checksum, so report the published one for it.
    monkeypatch.setattr(hashlib, "file_digest", lambda file, algorithm: PublishedDigest(published))
    asked = []

    def opener(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(archive)

    path = install_stockfish(tmp_path, opener)

    assert asked == ["https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-" + name]
    assert path == tmp_path / "engines" / ("stockfish.exe" if windows else "stockfish")
    assert path.read_bytes() == BINARY
    assert installed_files(tmp_path) == [path.name]
    assert find_stockfish(None, tmp_path) == path


def test_published_checksum_is_checked_by_default(tmp_path):
    with pytest.raises(EngineSetupError, match="checksum"):
        install_stockfish(tmp_path, serving(ARCHIVE))
    assert installed_files(tmp_path) == []


def test_windows_looks_for_the_exe_and_needs_no_executable_bit(tmp_path, monkeypatch):
    pretend(monkeypatch, "Windows", "AMD64")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    make_executable(tmp_path / "engines" / "stockfish")
    assert find_stockfish(None, tmp_path) is None

    local = make_executable(tmp_path / "engines" / "stockfish.exe")
    local.chmod(0o644)
    assert find_stockfish(None, tmp_path) == local
    assert find_stockfish(local, tmp_path) == local


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_other_systems_ignore_an_exe(tmp_path, monkeypatch, system):
    pretend(monkeypatch, system)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    make_executable(tmp_path / "engines" / "stockfish.exe")
    assert find_stockfish(None, tmp_path) is None


@pytest.mark.parametrize("system, machine", [
    ("FreeBSD", "amd64"),
    ("Linux", "armv7l"),
    ("Linux", "i686"),
    ("Darwin", "ppc64"),
    ("Windows", "x86"),
    ("Linux", ""),
])
def test_unsupported_computer(tmp_path, monkeypatch, system, machine):
    pretend(monkeypatch, system, machine)

    def opener(request, timeout):
        pytest.fail("no download should start")

    with pytest.raises(EngineSetupError) as error:
        install_stockfish(tmp_path, opener)

    message = str(error.value)
    assert f"{system} {machine or '(unknown processor)'}" in message
    assert "Install Stockfish yourself" in message
    assert "data/config.toml" in message
    assert not (tmp_path / "engines").exists()


def corrupted(data, start):
    """The same archive with a stretch of its compressed data overwritten."""
    return data[:start] + b"\xff" * 20 + data[start + 20:]


BIG = bytes(range(256)) * 200
TAR = make_tar({LINUX_MEMBER: BIG})
ZIP = make_zip({"stockfish/stockfish-windows-x86-64-universal.exe": BIG})


@pytest.mark.parametrize("system, data", [
    ("Linux", b"not an archive"),
    ("Linux", TAR[: len(TAR) // 2]),
    ("Linux", corrupted(TAR, 10)),  # just after the gzip header
    ("Windows", b"not an archive"),
    ("Windows", ZIP[: len(ZIP) // 2]),
    ("Windows", corrupted(ZIP, len(ZIP) // 2)),
], ids=["tar-garbage", "tar-cut-short", "tar-corrupt", "zip-garbage", "zip-cut-short", "zip-corrupt"])
def test_damaged_archive_installs_nothing(tmp_path, monkeypatch, system, data):
    pretend(monkeypatch, system)
    with pytest.raises(EngineSetupError, match="damaged"):
        install_stockfish(tmp_path, serving(data), checksum(data))
    assert installed_files(tmp_path) == []


@pytest.mark.parametrize("system, make", [("Linux", make_tar), ("Windows", make_zip)], ids=["tar", "zip"])
def test_missing_member_installs_nothing(tmp_path, monkeypatch, system, make):
    pretend(monkeypatch, system)
    data = make({"stockfish/README.md": b"readme", "../stockfish": BINARY})
    with pytest.raises(EngineSetupError, match="stockfish/stockfish-"):
        install_stockfish(tmp_path, serving(data), checksum(data))
    assert installed_files(tmp_path) == []


def test_member_that_is_not_a_file_installs_nothing(tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo(LINUX_MEMBER)
        member.type = tarfile.DIRTYPE
        archive.addfile(member)
    data = buffer.getvalue()
    with pytest.raises(EngineSetupError, match=LINUX_MEMBER):
        install_stockfish(tmp_path, serving(data), checksum(data))
    assert installed_files(tmp_path) == []


@pytest.mark.parametrize("offset, value", [(8, 1), (10, 99)], ids=["flagged-encrypted", "unknown-compression"])
def test_zip_with_a_damaged_header_installs_nothing(tmp_path, monkeypatch, offset, value):
    pretend(monkeypatch, "Windows")
    data = bytearray(ZIP)
    data[data.index(b"PK\x01\x02") + offset] = value  # the member's entry in the zip's table of contents
    data = bytes(data)
    with pytest.raises(EngineSetupError, match="damaged"):
        install_stockfish(tmp_path, serving(data), checksum(data))
    assert installed_files(tmp_path) == []


def test_installed_path_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = install_stockfish(Path("."), serving(ARCHIVE), ARCHIVE_SHA256)
    assert path == tmp_path / "engines" / "stockfish"
