"""Find Stockfish, or download it on first run."""

import hashlib
import os
import platform
import shutil
import tarfile
import tempfile
import urllib.request
from http.client import HTTPException
from pathlib import Path

URL = ("https://github.com/official-stockfish/Stockfish/releases/download/sf_19/"
       "stockfish-linux-x86-64-universal.tar.gz")
SHA256 = "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"
MEMBER = "stockfish/stockfish-linux-x86-64-universal"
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
    local = root / "engines" / "stockfish"
    if local.is_file():
        return _runnable(local)
    on_path = shutil.which("stockfish")
    return Path(on_path).absolute() if on_path else None


def _runnable(path: Path) -> Path:
    # Absolute, because a bare "stockfish" would be looked up on PATH when launched.
    path = path.absolute()
    if not os.access(path, os.X_OK):
        raise EngineSetupError(f"Stockfish is not executable (try chmod +x): {path}")
    return path


def install_stockfish(root: Path, opener=urllib.request.urlopen, sha256: str = SHA256) -> Path:
    """Download the official build to engines/stockfish."""
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise EngineSetupError(
            "Automatic download covers Linux x86-64 only. Install Stockfish yourself "
            "(macOS: brew install stockfish) and put it on PATH or in data/config.toml."
        )
    engines = root / "engines"
    target = engines / "stockfish"
    try:
        engines.mkdir(parents=True, exist_ok=True)
        # Work in a throwaway folder, so that an interrupted install never looks installed.
        with tempfile.TemporaryDirectory(dir=engines) as work:
            archive = Path(work) / "download.tar.gz"
            request = urllib.request.Request(URL, headers={"User-Agent": USER_AGENT})
            with opener(request, timeout=TIMEOUT_SECONDS) as response, archive.open("wb") as file:
                shutil.copyfileobj(response, file)
            with archive.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != sha256:
                    raise EngineSetupError("Downloaded Stockfish has the wrong checksum, so it was not installed.")
            binary = Path(work) / "stockfish"
            with tarfile.open(archive) as tar:
                binary.write_bytes(tar.extractfile(MEMBER).read())
            binary.chmod(0o755)
            os.replace(binary, target)
    except (OSError, HTTPException) as error:
        raise EngineSetupError(f"Could not install Stockfish: {error}") from error
    return target
