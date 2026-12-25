import shutil

from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.result import Err, Ok, Result
from llm_tool_cli.paths import ResolvedProjectPath

from donna.domain.constants import STATE_FILE_NAME
from donna.workspaces import config as workspace_config
from donna.workspaces.errors import SessionReadFailed, SessionWriteFailed
from donna.workspaces.files import FileFingerprint


def _path() -> ResolvedProjectPath:
    project_dir = project_config.get().project_dir
    return ResolvedProjectPath(project_dir / workspace_config.config.get().session_dir)


def _state_path() -> ResolvedProjectPath:
    return ResolvedProjectPath(_path() / STATE_FILE_NAME)


def dir() -> ResolvedProjectPath:
    session_dir = _path()
    session_dir.mkdir(parents=True, exist_ok=True)
    return session_dir


def ensure_dir() -> None:
    dir()


def reset_dir() -> None:
    session_dir = _path()
    if session_dir.exists():
        shutil.rmtree(session_dir)

    ensure_dir()


def read_state() -> Result[bytes | None]:
    """Return the saved bytes, or None if the session file is missing."""
    path = _state_path()
    try:
        return Ok(path.read_bytes())
    except FileNotFoundError:
        return Ok(None)
    except OSError as exc:
        return Err([SessionReadFailed(path=path, reason=exc.strerror or str(exc)).with_cause(exc)])


def state_fingerprint() -> Result[FileFingerprint | None]:
    """Return None only for a missing session file. Other file types are invalid."""
    path = _state_path()
    try:
        file_stat = path.stat()
    except FileNotFoundError:
        return Ok(None)
    except OSError as exc:
        return Err([SessionReadFailed(path=path, reason=exc.strerror or str(exc)).with_cause(exc)])

    fingerprint = FileFingerprint.from_stat(file_stat)
    if fingerprint is None:
        return Err([SessionReadFailed(path=path, reason="Expected a regular file.")])
    return Ok(fingerprint)


def write_state(content: bytes) -> Result[None]:
    path = _state_path()
    try:
        ensure_dir()
        path.write_bytes(content)
    except OSError as exc:
        return Err([SessionWriteFailed(path=path, reason=exc.strerror or str(exc)).with_cause(exc)])
    return Ok(None)
