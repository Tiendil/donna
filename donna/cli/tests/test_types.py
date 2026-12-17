import pathlib

import pytest

from donna.cli.types import _parse_input_path


class TestParseInputPath:
    def test_only_a_literal_dash_selects_stdin(self, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        path = tmp_path / " - "
        path.write_text("input", encoding="utf-8")

        assert _parse_input_path("-") == pathlib.Path("-")
        assert _parse_input_path(" - ") == path
