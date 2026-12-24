import pathlib

import pytest
from llm_tool_cli.config.tests.fixtures import project_settings

from donna.workspaces.errors import OutputWriteFailed
from donna.workspaces.files import FileFingerprint, write_text_output
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config", "project_settings"]


class TestFileFingerprint:
    def test_from_stat__uses_regular_file_size_and_modification_time(self, tmp_path: pathlib.Path) -> None:
        path = tmp_path / "empty"
        path.touch()
        metadata = path.stat()

        assert FileFingerprint.from_stat(metadata) == FileFingerprint(mtime_ns=metadata.st_mtime_ns, size=0)

    def test_from_stat__rejects_directory(self, tmp_path: pathlib.Path) -> None:
        assert FileFingerprint.from_stat(tmp_path.stat()) is None

    def test_from_path__returns_fingerprint_for_regular_file(self, tmp_path: pathlib.Path) -> None:
        path = tmp_path / "file.txt"
        path.write_text("data", encoding="utf-8")

        fingerprint = FileFingerprint.from_path(path)

        assert fingerprint is not None
        assert fingerprint.size == 4
        assert fingerprint.mtime_ns == path.stat().st_mtime_ns

    def test_from_path__returns_none_for_missing_path_or_directory(self, tmp_path: pathlib.Path) -> None:
        assert FileFingerprint.from_path(tmp_path / "missing.txt") is None
        assert FileFingerprint.from_path(tmp_path) is None

    def test_eq__compares_mtime_and_size(self) -> None:
        assert FileFingerprint(mtime_ns=1, size=2) == FileFingerprint(mtime_ns=1, size=2)
        assert FileFingerprint(mtime_ns=1, size=2) != FileFingerprint(mtime_ns=2, size=2)
        assert FileFingerprint(mtime_ns=1, size=2) != object()


@pytest.mark.usefixtures("project_settings", "default_workspace_config")
class TestWriteTextOutput:
    def test_writes_text_as_utf8(self, tmp_path: pathlib.Path) -> None:
        path = tmp_path / "output.txt"
        text = "Café\n日本語\n"

        result = write_text_output(path=path, text=text)

        assert result.is_ok()
        assert path.read_bytes() == text.encode("utf-8")

    def test_reports_unwritable_destination(self, tmp_path: pathlib.Path) -> None:
        [error] = write_text_output(path=tmp_path, text="Report").unwrap_err()

        assert isinstance(error, OutputWriteFailed)
        assert error.path == tmp_path
        assert error.reason
