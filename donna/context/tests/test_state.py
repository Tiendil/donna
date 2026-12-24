import pathlib
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.config.tests.fixtures import runtime_settings
from llm_tool_cli.core.result import Err
from llm_tool_cli.paths import ProjectConfigPath, RelativeProjectPath, ResolvedProjectPath
from pytest_mock import MockerFixture

from donna.context.state import StateCache
from donna.context.tests import make
from donna.domain.constants import STATE_FILE_NAME
from donna.machine import errors as machine_errors
from donna.machine.caches import caches
from donna.machine.tests import make as machine_make
from donna.workspaces import config as workspace_config
from donna.workspaces import sessions as workspace_sessions
from donna.workspaces.config import Config
from donna.workspaces.errors import SessionReadFailed, SessionWriteFailed


@contextmanager
def _session_globals(tmp_path: pathlib.Path) -> Iterator[None]:
    config = Config(version=2, session_dir=RelativeProjectPath(pathlib.Path(".session/donna")))
    with (
        project_config.scope(ProjectConfig(config_path=ProjectConfigPath(tmp_path / "donna.toml"))),
        workspace_config.config.scope(config),
    ):
        yield


@contextmanager
def _fail_fingerprint_refresh(tmp_path: pathlib.Path, mocker: MockerFixture) -> Iterator[SessionReadFailed]:
    path = ResolvedProjectPath(tmp_path / ".session/donna" / STATE_FILE_NAME)
    cause = PermissionError("cannot refresh session metadata")
    failure = SessionReadFailed(path=path, reason=str(cause)).with_cause(cause)
    check = mocker.patch.object(
        workspace_sessions, "state_fingerprint", side_effect=[workspace_sessions.state_fingerprint(), Err([failure])]
    )
    try:
        yield failure
    finally:
        mocker.stop(check)


class TestStateCache:
    def test_load__propagates_fingerprint_failure_after_read(
        self, tmp_path: pathlib.Path, mocker: MockerFixture
    ) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state().freeze()
            StateCache().save(state).unwrap()
            cache = StateCache()

            with _fail_fingerprint_refresh(tmp_path, mocker) as failure:
                [error] = cache.load().unwrap_err()

            assert error == failure
            assert error.cause == failure.cause
            assert cache.load().unwrap() == state

    @pytest.mark.parametrize("operation", ["stat", "read_bytes"])
    def test_load__propagates_workspace_error(
        self, tmp_path: pathlib.Path, mocker: MockerFixture, operation: str
    ) -> None:
        with _session_globals(tmp_path):
            workspace_sessions.write_state(machine_make.mutable_state().freeze().to_json().encode("utf-8")).unwrap()
            cause = PermissionError("session is inaccessible")
            failure = mocker.patch.object(pathlib.Path, operation, side_effect=cause)

            result = StateCache().load()
            mocker.stop(failure)

            [error] = result.unwrap_err()
            assert isinstance(error, SessionReadFailed)
            assert error.path == tmp_path / ".session/donna" / STATE_FILE_NAME
            assert error.cause == cause

    def test_load__propagates_decode_error_without_changing_saved_data(self, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            data = b'{"tasks":'
            workspace_sessions.write_state(data).unwrap()

            [error] = StateCache().load().unwrap_err()

            assert isinstance(error, machine_errors.SessionStateUnreadable)
            assert error.cause is not None
            assert workspace_sessions.read_state().unwrap() == data

    def test_load__restores_outer_cache_and_detects_nested_scope_writes(self, tmp_path: pathlib.Path) -> None:
        initial = machine_make.mutable_state().freeze()
        changed = initial.replace(last_id=12)
        outer = make.caches()
        with _session_globals(tmp_path), caches.scope(outer):
            caches.get().state.save(initial).unwrap()
            with pytest.raises(ValueError):
                with caches.scope(make.caches()):
                    assert caches.get().state.load().unwrap() == initial
                    caches.get().state.save(changed).unwrap()
                    raise ValueError("leave nested scope")

            assert caches.get() == outer
            assert isinstance(caches.get().state.load().unwrap_err()[0], machine_errors.SessionStateChangedExternally)
            assert isinstance(
                caches.get().state.save(initial).unwrap_err()[0], machine_errors.SessionStateChangedExternally
            )
            with caches.scope(make.caches()):
                assert caches.get().state.load().unwrap() == changed

        assert not caches.is_set()

    def test_load__reports_not_initialized_without_state_file(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):

            result = StateCache().load()

            assert result.is_err()
            assert isinstance(result.unwrap_err()[0], machine_errors.SessionStateNotInitialized)

    def test_load__reads_consistent_state_from_workspace(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state(tasks=[machine_make.task()]).freeze()
            workspace_sessions.write_state(state.to_json().encode("utf-8")).unwrap()

            result = StateCache().load()

            assert result.is_ok()
            assert result.unwrap() == state

    def test_load__returns_cached_state_while_fingerprint_matches(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state(tasks=[machine_make.task()]).freeze()
            workspace_sessions.write_state(state.to_json().encode("utf-8")).unwrap()
            cache = StateCache()
            assert cache.load().is_ok()
            read_state = mocker.patch("donna.workspaces.sessions.read_state")

            result = cache.load()

            assert result.is_ok()
            assert result.unwrap() == state
            read_state.assert_not_called()

    def test_load__reports_cached_state_changed_externally(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state(tasks=[machine_make.task()]).freeze()
            workspace_sessions.write_state(state.to_json().encode("utf-8")).unwrap()
            cache = StateCache()
            assert cache.load().is_ok()
            (tmp_path / ".session" / "donna" / STATE_FILE_NAME).write_bytes(b"external change")

            result = cache.load()

            assert result.is_err()
            assert isinstance(result.unwrap_err()[0], machine_errors.SessionStateChangedExternally)

    def test_save__writes_state_and_updates_cache(self, mocker: MockerFixture, tmp_path: pathlib.Path) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state(tasks=[machine_make.task()]).freeze()

            result = StateCache().save(state)

            assert result.is_ok()
            assert workspace_sessions.read_state().unwrap() == state.to_json().encode("utf-8")

    @pytest.mark.parametrize(
        ("operation", "expected"), [("stat", SessionReadFailed), ("write_bytes", SessionWriteFailed)]
    )
    def test_save__propagates_workspace_error_without_replacing_state(
        self,
        tmp_path: pathlib.Path,
        mocker: MockerFixture,
        operation: str,
        expected: type[SessionReadFailed | SessionWriteFailed],
    ) -> None:
        with _session_globals(tmp_path):
            cache = StateCache()
            initial = machine_make.mutable_state().freeze()
            cache.save(initial).unwrap()
            cause = PermissionError("session is inaccessible")
            failure = mocker.patch.object(pathlib.Path, operation, side_effect=cause)

            result = cache.save(initial.replace(last_id=12))
            mocker.stop(failure)

            [error] = result.unwrap_err()
            assert isinstance(error, expected)
            assert error.path == tmp_path / ".session/donna" / STATE_FILE_NAME
            assert error.cause == cause
            assert workspace_sessions.read_state().unwrap() == initial.to_json().encode("utf-8")
            assert cache.load().unwrap() == initial

    def test_save__written_state_survives_fingerprint_failure(
        self, tmp_path: pathlib.Path, mocker: MockerFixture
    ) -> None:
        with _session_globals(tmp_path):
            cache = StateCache()
            initial = machine_make.mutable_state().freeze()
            cache.save(initial).unwrap()
            changed = initial.replace(last_id=12)

            with _fail_fingerprint_refresh(tmp_path, mocker) as failure:
                [error] = cache.save(changed).unwrap_err()

            assert error == failure
            assert error.cause == failure.cause
            assert StateCache().load().unwrap() == changed

    def test_save__reports_cached_state_changed_externally(
        self, mocker: MockerFixture, tmp_path: pathlib.Path
    ) -> None:
        with _session_globals(tmp_path):
            state = machine_make.mutable_state(tasks=[machine_make.task()]).freeze()
            cache = StateCache()
            assert cache.save(state).is_ok()
            (tmp_path / ".session" / "donna" / STATE_FILE_NAME).write_bytes(b"external change")

            result = cache.save(state)

            assert result.is_err()
            assert isinstance(result.unwrap_err()[0], machine_errors.SessionStateChangedExternally)


__all__ = ["runtime_settings"]

pytestmark = pytest.mark.usefixtures("runtime_settings")
