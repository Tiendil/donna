from os import stat_result
from pathlib import Path
from stat import S_ISREG

from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.constants import DONNA_ARTIFACT_EXTENSION, STATE_FILE_NAME
from donna.workspaces.config import config
from donna.workspaces.errors import OutputWriteFailed


def write_text_output(path: Path, text: str) -> Result[None]:
    """Write UTF-8 text while protecting workflow files and session state in the active workspace."""
    try:
        project = project_config.get()
        workspace = config.get()
        destination = path.resolve()
        state_path = project.project_dir / workspace.session_dir / STATE_FILE_NAME
        if destination == state_path.resolve():
            return Err([OutputWriteFailed(path=path, reason="Choose a file other than the session state.")])
        if destination.is_file() and destination.stat().st_nlink > 1:
            return Err([OutputWriteFailed(path=path, reason="Choose a file without other hard links.")])
        if destination.name.lower().endswith(DONNA_ARTIFACT_EXTENSION) and any(
            destination.is_relative_to(project.project_dir / directory) for directory in workspace.workflow_dirs
        ):
            return Err([OutputWriteFailed(path=path, reason="Choose a file outside the workflow artifacts.")])
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        return Err([OutputWriteFailed(path=path, reason=exc.strerror or str(exc)).with_cause(exc)])
    return Ok(None)


class FileFingerprint:
    __slots__ = ("mtime_ns", "size")

    def __init__(self, *, mtime_ns: int, size: int) -> None:
        self.mtime_ns = mtime_ns
        self.size = size

    @classmethod
    def from_path(cls, path: Path) -> "FileFingerprint | None":
        try:
            file_stat = path.stat()
        except FileNotFoundError:
            return None

        return cls.from_stat(file_stat)

    @classmethod
    def from_stat(cls, file_stat: stat_result) -> "FileFingerprint | None":
        if not S_ISREG(file_stat.st_mode):
            return None

        return cls(mtime_ns=file_stat.st_mtime_ns, size=file_stat.st_size)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FileFingerprint):
            return NotImplemented

        return self.mtime_ns == other.mtime_ns and self.size == other.size
