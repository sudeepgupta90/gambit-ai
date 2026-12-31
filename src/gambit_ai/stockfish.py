"""Find Stockfish, or download it on first run."""

import hashlib
import os
import platform
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
import zlib
from http.client import HTTPException
from pathlib import Path

RELEASE = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/"
MACOS = ("stockfish-macos-universal.tar.gz",  # one file for both Intel and Apple processors
         "a1f0e3bcc5a6927a11fe6fc8e54a779754645f3c2bae2cf13420fd1957adaa77")
# The official builds by system and processor: archive name and published SHA-256.
BUILDS = {
    ("Linux", "x86-64"): ("stockfish-linux-x86-64-universal.tar.gz",
                          "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"),
    ("Linux", "arm64"): ("stockfish-linux-arm64-universal.tar.gz",
                         "fe26cfd1d9db4c8af3d21e24d9ff34cacb31c1f940085a7583da11796f2bac01"),
    ("Linux", "riscv64"): ("stockfish-linux-riscv64-universal.tar.gz",
                           "d4b4d118c003bc669a939d9fb208e3ef6b367730fd79a70dbc278b18475df3d1"),
    ("Darwin", "x86-64"): MACOS,
    ("Darwin", "arm64"): MACOS,
    ("Windows", "x86-64"): ("stockfish-windows-x86-64-universal.zip",
                            "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"),
    ("Windows", "arm64"): ("stockfish-windows-arm64-universal.zip",
                           "8372ad3f0d7276deb2c70f801f541ec7db463219fc6d9c7592864e542aa4f401"),
}
# What platform.machine() calls each processor, in lower case.
PROCESSORS = {"x86_64": "x86-64", "amd64": "x86-64", "x64": "x86-64",
              "arm64": "arm64", "aarch64": "arm64", "riscv64": "riscv64"}
USER_AGENT = "gambit-ai/0.1"
TIMEOUT_SECONDS = 30


class EngineSetupError(Exception):
    """No usable Stockfish, in words the user can act on."""


def find_stockfish(configured: Path | None, root: Path) -> Path | None:
    """The configured path, else engines/stockfish, else the one on PATH. Always absolute."""
    if configured is not None:
        if not configured.is_file():
            raise EngineSetupError(f"No Stockfish at the configured path: {configured}")
        return _runnable(configured)
    local = root / "engines" / _local_name()
    if local.is_file():
        return _runnable(local)
    on_path = shutil.which("stockfish")
    return Path(on_path).absolute() if on_path else None


def _local_name() -> str:
    """What the program in engines/ is called on this system."""
    return "stockfish.exe" if platform.system() == "Windows" else "stockfish"


def _runnable(path: Path) -> Path:
    # Absolute, because a bare "stockfish" would be looked up on PATH when launched.
    path = path.absolute()
    # Windows has no executable permission to check.
    if platform.system() != "Windows" and not os.access(path, os.X_OK):
        raise EngineSetupError(f"Stockfish is not executable (try chmod +x): {path}")
    return path


def _build() -> tuple[str, str]:
    """The archive name and checksum of the official build for this computer."""
    system, machine = platform.system(), platform.machine()
    build = BUILDS.get((system, PROCESSORS.get(machine.lower())))
    if build is None:
        raise EngineSetupError(
            f"No Stockfish download for this computer: {system or '(unknown system)'} "
            f"{machine or '(unknown processor)'}. Install Stockfish yourself "
            "(https://stockfishchess.org/download/) and put it on PATH, or set "
            'stockfish = "/path/to/stockfish" in data/config.toml.'
        )
    return build


def _read_member(archive: Path, member: str) -> bytes:
    """The one file we want from the archive. Paths inside it are never used to write."""
    missing = f"The Stockfish archive has no file {member}, so it was not installed."
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as zipped:
                return zipped.read(member)
        with tarfile.open(archive) as tar:
            info = tar.getmember(member)
            if not info.isfile():
                raise EngineSetupError(missing)
            return tar.extractfile(info).read()
    except KeyError as error:
        raise EngineSetupError(missing) from error
    # RuntimeError: zipfile on a member marked as encrypted or compressed in an unknown way.
    except (tarfile.TarError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError) as error:
        raise EngineSetupError(f"The Stockfish archive is damaged, so it was not installed: {error}") from error


def install_stockfish(root: Path, opener=urllib.request.urlopen, sha256: str | None = None) -> Path:
    """Download the official build for this computer into engines/.

    `sha256` replaces the published checksum, for tests.
    """
    name, published = _build()
    program = name.removesuffix(".zip").removesuffix(".tar.gz") + (".exe" if name.endswith(".zip") else "")
    engines = root / "engines"
    target = engines / _local_name()
    try:
        engines.mkdir(parents=True, exist_ok=True)
        # Work in a throwaway folder, so that an interrupted install never looks installed.
        with tempfile.TemporaryDirectory(dir=engines) as work:
            archive = Path(work) / name
            request = urllib.request.Request(RELEASE + name, headers={"User-Agent": USER_AGENT})
            with opener(request, timeout=TIMEOUT_SECONDS) as response, archive.open("wb") as file:
                shutil.copyfileobj(response, file)
            with archive.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != (sha256 or published):
                    raise EngineSetupError("Downloaded Stockfish has the wrong checksum, so it was not installed.")
            binary = Path(work) / target.name
            binary.write_bytes(_read_member(archive, f"stockfish/{program}"))
            binary.chmod(0o755)
            os.replace(binary, target)
    except (OSError, HTTPException) as error:
        raise EngineSetupError(f"Could not install Stockfish: {error}") from error
    return target.absolute()
