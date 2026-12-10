"""CLI tests: mocked engine and synthetic settings, no real PostgreSQL connections."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from nitobei import __version__, cli, database


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"nitobei {__version__}"


def test_a_command_is_required(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])
    assert exit_info.value.code == 2


def test_db_check_ok_disposes_engine(monkeypatch, capsys):
    engine = MagicMock()
    monkeypatch.setattr(cli, "create_database_engine", lambda: engine)
    assert cli.main(["db-check"]) == 0
    assert capsys.readouterr().out.strip() == "Database ok"
    engine.dispose.assert_called_once()


def test_db_check_unavailable_hides_details(monkeypatch, capsys):
    engine = MagicMock()
    engine.connect.side_effect = OperationalError("SELECT 1", {}, Exception("secret-host:5432"))
    monkeypatch.setattr(cli, "create_database_engine", lambda: engine)
    assert cli.main(["db-check"]) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "Database unavailable"
    assert "secret" not in captured.out + captured.err
    engine.dispose.assert_called_once()


def test_db_check_missing_configuration(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(database, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("POSTGRES_DB", "test_db")
    monkeypatch.setenv("POSTGRES_USER", "test_user")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    assert cli.main(["db-check"]) == 1
    assert "Set POSTGRES_PASSWORD" in capsys.readouterr().err


def test_a_collect_recorded_before_per_day_paging_still_prints():
    # Collects recorded before Day 12 have no `segments`; reusing one must not crash.
    from nitobei.pipeline.runner import StepReport

    detail = {"topic": "video-generation", "fetched": 48, "new_items": 27,
              "updated_items": 0, "new_sightings": 48}
    report = StepReport("collect", "reused", 1, detail)
    assert cli._describe(report) == "fetched 48: 27 new, 0 updated, 48 new sightings"
