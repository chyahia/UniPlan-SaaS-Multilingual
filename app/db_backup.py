# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
نسخ احتياطي تلقائي لقاعدة البيانات (SQLite)
==========================================
عند كل تشغيل للبرنامج تُؤخذ نسخة من ملف قاعدة البيانات في مجلد backups بجانبه،
إن كان الملف قد تغيّر منذ آخر نسخة، ويُحتفظ بآخر عشر نسخ فقط.

- تستعمل النسخة واجهة SQLite الرسمية للنسخ (backup)، فتكون سليمة حتى لو كان الملف مفتوحاً.
- لا تعمل مع قواعد البيانات السحابية (PostgreSQL): لها نسخها الاحتياطي الخاص.
- يمكن تغيير العدد بـ DB_BACKUP_KEEP في ملف .env، أو تعطيلها بـ DB_BACKUP_KEEP=0.
"""
import os
import glob
import sqlite3
from datetime import datetime

PREFIX = 'saas_database_'


def sqlite_path_from_uri(uri):
    if not uri or not uri.startswith('sqlite:///'):
        return None
    path = uri[len('sqlite:///'):]
    return path if path and path != ':memory:' else None


def backup_sqlite(db_path, keep=10, now=None):
    """يعيد مسار النسخة الجديدة، أو None إن لم تكن هناك حاجة إليها."""
    if keep <= 0 or not db_path or not os.path.isfile(db_path) or os.path.getsize(db_path) == 0:
        return None

    folder = os.path.join(os.path.dirname(os.path.abspath(db_path)), 'backups')
    os.makedirs(folder, exist_ok=True)
    existing = sorted(glob.glob(os.path.join(folder, PREFIX + '*.db')))

    # لا نسخة جديدة إن لم يتغير الملف منذ آخر نسخة
    if existing and os.path.getmtime(db_path) <= os.path.getmtime(existing[-1]):
        return None

    stamp = (now or datetime.now()).strftime('%Y%m%d_%H%M%S')
    target = os.path.join(folder, f'{PREFIX}{stamp}.db')
    tmp = target + '.tmp'
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    os.replace(tmp, target)

    for old in sorted(glob.glob(os.path.join(folder, PREFIX + '*.db')))[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass
    return target


def backup_on_startup(app):
    """تُستدعى مرة واحدة عند إنشاء التطبيق. أي خطأ هنا لا يمنع البرنامج من العمل."""
    try:
        keep = int(os.environ.get('DB_BACKUP_KEEP', '10'))
    except ValueError:
        keep = 10
    try:
        path = backup_sqlite(sqlite_path_from_uri(app.config.get('SQLALCHEMY_DATABASE_URI')), keep=keep)
        if path:
            app.logger.info('Database backup: %s', path)
    except Exception as e:  # النسخ الاحتياطي لا يجوز أن يوقف البرنامج
        app.logger.warning('Database backup failed: %s', e)
