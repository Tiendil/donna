import pathlib
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.paths import ProjectConfigPath, RelativeProjectPath
from pytest_mock import MockerFixture

from donna.domain.constants import STATE_FILE_NAME
from donna.workspaces import config as workspace_config
from donna.workspaces import sessions
from donna.workspaces.config import Config
from donna.workspaces.errors import SessionReadFailed, SessionWriteFailed
from donna.workspaces.files import FileFingerprint


@contextmanager
def _session_globals(tmp_path: pathlib.Path) -> Iterator[None]:
    config = Config(version=2, session_dir=RelativeProjectPath(pathlib.Path(".session/donna")))
    with (
        project_config.scope(ProjectConfig(config_path=ProjectConfigPath(tmp_path / "donna.toml"))),
        workspace_config.config.scope(config),
    ):
        yield


class TestDir:
    def test_dir__creates_session_directory(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):

            session_dir = sessions.dir()

            assert session_dir == tmp_path / ".session" / "donna"
            assert session_dir.is_dir()


class TestPath:
    def test_returns_configured_session_path_without_creating_it(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):

            assert sessions._path() == tmp_path / ".session" / "donna"
            assert not sessions._path().exists()


class TestStatePath:
    def test_returns_state_file_path_under_session_dir(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):

            assert sessions._state_path() == tmp_path / ".session" / "donna" / STATE_FILE_NAME
            assert not (tmp_path / ".session" / "donna").exists()


class TestEnsureDir:
    def test_ensure_dir__creates_session_directory(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):

            sessions.ensure_dir()

            assert (tmp_path / ".session" / "donna").is_dir()


class TestResetDir:
    def test_reset_dir__removes_existing_content_and_recreates_directory(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):
            state_path = tmp_path / ".session" / "donna" / STATE_FILE_NAME
            state_path.parent.mkdir(parents=True)
            state_path.write_bytes(b"state")

            sessions.reset_dir()

            assert state_path.parent.is_dir()
            assert not state_path.exists()


class TestReadState:
    def test_read_state__returns_none_for_missing_state_file(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):

            assert sessions.read_state().unwrap() is None
            assert not (tmp_path / ".session" / "donna").exists()

    def test_read_state__returns_state_bytes(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            sessions.write_state(b"state").unwrap()

            assert sessions.read_state().unwrap() == b"state"

    def test_read_state__reports_inaccessible_file(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            sessions.write_state(b"state").unwrap()
            cause = PermissionError("read denied")
            mocker.patch.object(pathlib.Path, "read_bytes", side_effect=cause)

            [error] = sessions.read_state().unwrap_err()

            assert isinstance(error, SessionReadFailed)
            assert error.path == tmp_path / ".session/donna" / STATE_FILE_NAME
            assert error.reason == str(cause)
            assert error.cause == cause


class TestWriteState:
    def test_write_state__creates_session_directory_and_writes_state_bytes(self, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            sessions.write_state(b"state").unwrap()

            assert (tmp_path / ".session" / "donna" / STATE_FILE_NAME).read_bytes() == b"state"

    @pytest.mark.parametrize("operation", ["mkdir", "write_bytes"])
    def test_write_state__reports_filesystem_failure(
        self, mocker: MockerFixture, tmp_path: pathlib.Path, operation: str
    ) -> None:
        with _session_globals(tmp_path):
            cause = PermissionError("write denied")
            mocker.patch.object(pathlib.Path, operation, side_effect=cause)

            [error] = sessions.write_state(b"state").unwrap_err()

            assert isinstance(error, SessionWriteFailed)
            assert error.path == tmp_path / ".session/donna" / STATE_FILE_NAME
            assert error.reason == str(cause)
            assert error.cause == cause
            assert not error.path.exists()


class TestStateFingerprint:
    def test_state_fingerprint__reports_inaccessible_path(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            cause = PermissionError(13, "access denied", str(tmp_path))
            stat = mocker.patch.object(pathlib.Path, "stat", side_effect=cause)

            result = sessions.state_fingerprint()
            mocker.stop(stat)

            [error] = result.unwrap_err()
            assert isinstance(error, SessionReadFailed)
            assert error.path == tmp_path / ".session/donna" / STATE_FILE_NAME
            assert error.reason == cause.strerror
            assert error.cause == cause

    def test_state_fingerprint__rejects_directory(self, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            path = sessions.dir() / STATE_FILE_NAME
            path.mkdir()

            [error] = sessions.state_fingerprint().unwrap_err()

            assert isinstance(error, SessionReadFailed)
            assert error.path == path
            assert error.reason

    def test_state_fingerprint__returns_none_for_missing_state_file(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):

            assert sessions.state_fingerprint().unwrap() is None
            assert not (tmp_path / ".session" / "donna").exists()

    def test_state_fingerprint__returns_fingerprint_for_state_file(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):
            sessions.write_state(b"state").unwrap()

            assert sessions.state_fingerprint().unwrap() == FileFingerprint.from_path(
                tmp_path / ".session" / "donna" / STATE_FILE_NAME
            )


__all__ = ["runtime_settings"]

pytestmark = pytest.mark.usefixtures("runtime_settings")
