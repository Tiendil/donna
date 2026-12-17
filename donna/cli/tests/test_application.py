import sys

import pytest
from pytest_mock import MockerFixture

from donna.cli.application import app, main
from donna.cli.tests import helpers


class TestApp:
    @pytest.mark.parametrize("option", ["-h", "--help"])
    @pytest.mark.parametrize("command", [[], ["skill"]])
    def test_shared_help(self, option: str, command: list[str]) -> None:
        result = helpers.invoke([*command, option])

        assert result.exit_code == 0
        assert not result.stderr
        if command:
            assert "workflows" in result.stdout
            assert "usage" in result.stdout
        else:
            assert "--show-completion" in result.stdout
            assert "--install-completion" in result.stdout

    def test_skill_completion_uses_local_documents(self) -> None:
        result = helpers.make_runner().invoke(
            app,
            [],
            prog_name="donna",
            env={"_DONNA_COMPLETE": "complete_bash", "COMP_WORDS": "donna skill w", "COMP_CWORD": "2"},
        )

        assert result.exit_code == 0
        assert result.stdout.splitlines() == ["workflows"]
        assert not result.stderr

    @pytest.mark.parametrize("option", ["-p", "--protocol"])
    @pytest.mark.parametrize("value", ["invalid", "{protocol}", "{"])
    def test_invalid_protocol_uses_shared_llm_diagnostic(self, option: str, value: str) -> None:
        result = helpers.invoke([option, value, "version"])

        assert result.exit_code == 1
        assert not result.stderr
        assert result.stdout.startswith("--DONNA-CELL ")
        assert result.stdout.count(" BEGIN--\n") == 1
        assert "kind=error\n" in result.stdout
        assert "code=invalid_arguments\n" in result.stdout
        assert value in result.stdout
        assert "human" in result.stdout
        assert "llm" in result.stdout
        assert "automation" in result.stdout


class TestMain:
    @pytest.fixture
    def initialized_settings(self, isolated_settings: None) -> None:
        """Leave the tool name unset so main must initialize it."""

    @pytest.mark.parametrize(
        ("arguments", "exit_code"),
        [(["skill"], 0), (["--protocol", "invalid", "version"], 1)],
    )
    def test_initializes_tool_name_before_parsing(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
        arguments: list[str],
        exit_code: int,
    ) -> None:
        mocker.patch.object(sys, "argv", ["donna", *arguments])

        for _ in range(2):
            with pytest.raises(SystemExit) as caught:
                main()

            assert caught.value.code == exit_code
            captured = capsys.readouterr()
            output = captured.out
            assert not captured.err
            assert output.startswith("--DONNA-CELL ")
            assert ("code=invalid_arguments\n" if exit_code else "kind=skill\n") in output
