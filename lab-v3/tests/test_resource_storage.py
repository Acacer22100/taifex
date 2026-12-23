"""Synthetic storage fixtures; never exported as market observations."""
import gzip
import sqlite3
import pytest
from mel.core import Ledger
from mel.operations import resource_check


def test_cold_restore_reclaims_committed_wal_without_changing_events(tmp_path):
    source = Ledger(tmp_path / 'source.sqlite')
    for i in range(24):
        source.append('fixture', str(i), {'value': 'x' * 16000, 'i': i})
    expected = source.verify()
    source.export_archives(tmp_path / 'parts')
    source.db.close()
    data = tmp_path / 'data'
    data.mkdir()
    restored = Ledger(data / 'lab.sqlite')
    restored.restore_archives(tmp_path / 'parts')
    assert restored.verify() == expected
    wal = data / 'lab.sqlite-wal'
    assert not wal.exists() or wal.stat().st_size == 0
    size = sum(p.stat().st_size for p in data.iterdir() if p.is_file())
    policy = {'research': {'max_storage_mb': (size + 10000) / 1_000_000,
                          'max_requests': 600, 'max_cycle_seconds': 480}}
    assert resource_check(restored, policy, tmp_path)['status'] == 'ok'
    restored.db.close()


def test_compressed_backup_roundtrip_preserves_chain_and_original_forecast(tmp_path):
    source = Ledger(tmp_path / 'source.sqlite')
    forecast_id = source.append('forecast', 'fixture', {'value': 'x' * 200000})
    expected = source.verify()
    target = tmp_path / 'backups/latest.sqlite.gz'
    result = source.backup_verified_compressed(target)
    assert {k: result[k] for k in expected} == expected
    assert result['compression'] == 'gzip'
    assert result['compressed_bytes'] == target.stat().st_size
    restored_path = tmp_path / 'roundtrip.sqlite'
    restored_path.write_bytes(gzip.decompress(target.read_bytes()))
    restored = Ledger(restored_path)
    assert restored.verify() == expected
    assert restored.records('forecast')[0]['_id'] == forecast_id
    assert target.stat().st_size < restored_path.stat().st_size
    source.append('fixture', 'after-backup', {'value': 1})
    assert restored.verify() == expected
    assert source.verify()['events'] == expected['events'] + 1
    restored.db.close()
    source.db.close()


def test_corrupt_backup_never_replaces_previous_verified_copy(tmp_path, monkeypatch):
    from mel import core
    source = Ledger(tmp_path / 'source.sqlite')
    source.append('fixture', 'one', {'value': 1})
    target = tmp_path / 'latest.sqlite.gz'
    source.backup_verified_compressed(target)
    original = target.read_bytes()
    expected = source.verify()
    monkeypatch.setattr(core.shutil, 'copyfileobj', lambda src, dst: dst.write(b'corrupt fixture'))
    with pytest.raises((sqlite3.DatabaseError, gzip.BadGzipFile)):
        source.backup_verified_compressed(target)
    assert target.read_bytes() == original
    assert source.verify() == expected
    assert not list(tmp_path.glob('.latest.sqlite.gz.*.tmp'))
    source.db.close()


def test_real_storage_overflow_still_stops_under_the_original_budget(tmp_path):
    data = tmp_path / 'data'
    data.mkdir()
    source = Ledger(data / 'lab.sqlite')
    source.append('fixture', 'existing', {'value': 1})
    policy = {'research': {'max_storage_mb': 0.001,
                          'max_requests': 600, 'max_cycle_seconds': 480}}
    result = resource_check(source, policy, tmp_path)
    assert result['status'] == 'stop_nonessential_research'
    assert result['reasons'] == ['configured_storage_budget_exceeded']
    assert result['limit_bytes'] == 1000
    assert source.verify()['integrity'] == 'ok'
    source.db.close()


def test_backup_snapshot_does_not_absorb_a_later_append(tmp_path, monkeypatch):
    source = Ledger(tmp_path / 'source.sqlite')
    source.append('fixture', 'before', {'value': 1})
    expected = source.verify()
    original_backup = source.backup
    def later_append(path):
        original_backup(path)
        source.append('fixture', 'later', {'value': 2})
    monkeypatch.setattr(source, 'backup', later_append)
    result = source.backup_verified_compressed(tmp_path / 'latest.sqlite.gz')
    assert result['head'] == expected['head'] and result['events'] == expected['events']
    assert source.verify()['events'] == expected['events'] + 1
    source.db.close()
