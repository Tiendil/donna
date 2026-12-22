import re
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from donna.cli.tests import helpers
from donna.skills.entities import SkillDocument


class TestSkill:
    @pytest.mark.parametrize("config", ["", 'version = 1\ndefaults.primary_section_id = "1-review"', "version = 3"])
    def test_migrations_available_for_missing_or_unsupported_config_version(self, tmp_path: Path, config: str) -> None:
        config_path = tmp_path / "donna.toml"
        config_path.write_text(config, encoding="utf-8")
        options = ["--config", str(config_path), "-p", "automation"]

        failure = helpers.invoke([*options, "list"])

        assert failure.exit_code == 2
        assert not failure.stderr
        [error] = helpers.json_lines(failure.stdout)
        assert error["type"] == "error"
        assert error["code"] == "config_validation_failed"
        assert error["path"] == str(config_path)
        assert error["reason"]
        assert "donna skill migrations" in str(error["content"])

        result = helpers.invoke([*options, "skill", "migrations"])

        assert result.exit_code == 0
        [record] = helpers.json_lines(result.stdout)
        assert record["type"] == "skill"
        assert record["document"] == "migrations"
        assert "donna -p llm skill migration-1-to-2" in str(record["content"])

        step = helpers.invoke([*options, "skill", "migration-1-to-2"])

        assert step.exit_code == 0
        assert not step.stderr
        [guide] = helpers.json_lines(step.stdout)
        assert guide["document"] == "migration-1-to-2"
        assert "version = 1" in str(guide["content"])
        assert "version = 2" in str(guide["content"])
        assert config_path.read_text(encoding="utf-8") == config
        assert not (tmp_path / ".session").exists()

    @pytest.mark.parametrize("document", ["configuration", "migrations", "migration-1-to-2"])
    def test_default_protocol_with_explicit_document_and_missing_config(self, tmp_path: Path, document: str) -> None:
        config_path = tmp_path / "missing.toml"
        result = helpers.invoke(["--config", str(config_path), "skill", document])

        assert result.exit_code == 0
        assert not result.stderr
        assert result.stdout.startswith("--DONNA-CELL ")
        assert f"document={document}\n" in result.stdout
        subject = document.partition("-")[0].title()
        assert re.search(rf"^# `donna` {subject}\b", result.stdout, re.MULTILINE)
        assert not config_path.exists()

    @pytest.mark.parametrize("protocol", ["human", "llm", "automation"])
    @pytest.mark.parametrize("content", [None, b"\xff"])
    def test_unreadable_document_reports_shared_error(
        self, tmp_path: Path, mocker: MockerFixture, protocol: str, content: bytes | None
    ) -> None:
        fixtures = tmp_path / "fixtures"
        fixtures.mkdir()
        if content is not None:
            (fixtures / "usage.md").write_bytes(content)
        mocker.patch("llm_tool_cli.skills.fixtures.importlib.resources.files", return_value=tmp_path)

        result = helpers.invoke(["-p", protocol, "skill"])

        assert result.exit_code == 3
        if protocol == "automation":
            records = helpers.json_lines(result.stdout)
            assert len(records) == 1
            assert records[0]["type"] == "error"
            assert records[0]["code"] == "skill_unreadable"
            assert records[0]["document"] == "usage"
            assert records[0]["reason"]
            assert records[0]["content"]
            assert result.stderr == ""
        else:
            assert result.stderr == ""
            separator = "=" if protocol == "llm" else ": "
            assert ("kind=error\n" if protocol == "llm" else "Error: ") in result.stdout
            assert f"code{separator}skill_unreadable\n" in result.stdout
            assert f"document{separator}usage\n" in result.stdout

    @pytest.mark.parametrize("protocol", [None, "human", "llm"])
    def test_default_document_outputs_usage_skill_without_workspace_config(self, protocol: str | None) -> None:
        result = helpers.invoke(["-p", protocol, "skill"] if protocol else ["skill"])

        assert result.exit_code == 0
        assert result.stderr == ""
        separator = ": " if protocol == "human" else "="
        if protocol != "human":
            assert "kind=skill\n" in result.output
            assert "type=skill\n" in result.output
        assert f"document{separator}usage\n" in result.output
        assert "# `donna` Usage" in result.output

    @pytest.mark.parametrize("document", list(SkillDocument))
    def test_document_argument_selects_skill_document(self, document: SkillDocument) -> None:
        result = helpers.invoke(["-p", "automation", "skill", document.value])

        assert result.exit_code == 0
        assert result.stderr == ""
        records = helpers.json_lines(result.output)
        assert len(records) == 1
        assert records[0]["type"] == "skill"
        assert records[0]["document"] == document.value
        content = records[0]["content"]
        assert isinstance(content, str)
        subject = document.value.partition("-")[0].title()
        assert re.match(rf"# `donna` {subject}\b", content)

    def test_unknown_document_fails_as_invalid_cli_argument(self) -> None:
        result = helpers.invoke(["skill", "missing"])

        assert result.exit_code != 0
        assert "Invalid value" in result.output
