# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""النسخ الاحتياطي التلقائي لقاعدة البيانات."""
import os
import sqlite3
import time
from datetime import datetime, timedelta

from app.db_backup import backup_sqlite, sqlite_path_from_uri


def _make_db(path, rows):
    con = sqlite3.connect(path)
    con.execute('create table if not exists t (v integer)')
    con.executemany('insert into t values (?)', [(i,) for i in range(rows)])
    con.commit()
    con.close()


def _count(path):
    con = sqlite3.connect(path)
    try:
        return con.execute('select count(*) from t').fetchone()[0]
    finally:
        con.close()


def test_backup_created_and_readable(tmp_path):
    db = tmp_path / 'saas_database.db'
    _make_db(db, 5)
    b = backup_sqlite(str(db))
    assert b and os.path.dirname(b) == str(tmp_path / 'backups')
    assert _count(b) == 5


def test_no_backup_when_unchanged(tmp_path):
    db = tmp_path / 'saas_database.db'
    _make_db(db, 1)
    assert backup_sqlite(str(db))
    assert backup_sqlite(str(db)) is None


def test_new_backup_after_change_and_keeps_last_n(tmp_path):
    db = tmp_path / 'saas_database.db'
    start = datetime(2026, 1, 1)
    for i in range(6):
        _make_db(db, 1)
        future = time.time() + 10 * (i + 1)          # تاريخ تعديل أحدث من آخر نسخة
        os.utime(db, (future, future))
        assert backup_sqlite(str(db), keep=3, now=start + timedelta(minutes=i))
        b = sorted((tmp_path / 'backups').iterdir())[-1]
        os.utime(b, (future, future))
    names = sorted(p.name for p in (tmp_path / 'backups').iterdir())
    assert len(names) == 3 and names[-1].endswith('000500.db')
    assert _count(tmp_path / 'backups' / names[-1]) == 6


def test_missing_or_disabled(tmp_path):
    assert backup_sqlite(str(tmp_path / 'none.db')) is None
    db = tmp_path / 'saas_database.db'
    _make_db(db, 1)
    assert backup_sqlite(str(db), keep=0) is None


def test_uri_parsing():
    assert sqlite_path_from_uri('sqlite:///D:\\x\\instance\\saas_database.db') == 'D:\\x\\instance\\saas_database.db'
    assert sqlite_path_from_uri('postgresql://u:p@h/db') is None
    assert sqlite_path_from_uri('sqlite:///:memory:') is None
