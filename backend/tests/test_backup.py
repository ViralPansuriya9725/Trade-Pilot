from datetime import date

from app.paper_trading.backup import BACKUP_FOLDER, backed_up, backup_data, find_onedrive


def test_backup_copies_data_keeps_latest_and_prunes(tmp_path):
    src = tmp_path / "data"
    src.mkdir()
    (src / "trade_history.jsonl").write_text('{"id": 1}\n')
    (src / "open_positions.json").write_text("{}")
    (src / "notes.txt").write_text("not copied")
    od = tmp_path / "OneDrive"
    od.mkdir()
    old = od / BACKUP_FOLDER / "Daily" / "2026-08-01"
    old.mkdir(parents=True)

    info = backup_data(src, od, date(2026, 11, 23), keep_days=60)
    root = od / BACKUP_FOLDER
    assert info["files"] == 2 and info["removed_old"] == 1 and not old.exists()
    assert (root / "Daily" / "2026-11-23" / "trade_history.jsonl").read_text() == '{"id": 1}\n'
    assert (root / "Latest" / "open_positions.json").exists()
    assert not (root / "Latest" / "notes.txt").exists()
    assert backed_up(od, date(2026, 11, 23)) and not backed_up(od, date(2026, 11, 24))

    (src / "trade_history.jsonl").write_text('{"id": 1}\n{"id": 2}\n')
    backup_data(src, od, date(2026, 11, 24))
    assert (root / "Latest" / "trade_history.jsonl").read_text().count("\n") == 2      # Latest follows
    assert (root / "Daily" / "2026-11-23" / "trade_history.jsonl").read_text().count("\n") == 1


def test_find_onedrive_uses_configured_folder(tmp_path):
    assert find_onedrive(str(tmp_path)) == tmp_path
    assert find_onedrive(str(tmp_path / "missing")) is None
