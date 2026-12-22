# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""التراجع في الجداول الدراسية: نسخ من الجدول الحالي (schedule_result) قبل كل تغيير.

التغيير: توليد، أو تحسين، أو دومينو، أو استيراد من Excel، أو استعادة نتيجة محفوظة في المتصفح.
تُحفظ آخر HISTORY_LIMIT نسخ في الإعداد HISTORY_KEY، ولا تدخل النسخة الاحتياطية ولا الأرشيف.
"""
import json
from datetime import datetime

from app.database import db, Setting

HISTORY_KEY = 'schedule_result_history'
HISTORY_LIMIT = 5


def _row(tenant_id, key):
    return Setting.query.filter_by(key=key, tenant_id=tenant_id).first()


def load_history(tenant_id):
    row = _row(tenant_id, HISTORY_KEY)
    try:
        hist = json.loads(row.value) if row and row.value else []
    except ValueError:
        hist = []
    return row, (hist if isinstance(hist, list) else [])


def push_history(tenant_id, label):
    """نسخة من الجدول الحالي قبل تغييره (لا شيء إن لم يوجد جدول)."""
    cur = _row(tenant_id, 'schedule_result')
    if not cur or not cur.value or cur.value in ('{}', 'null'):
        return
    row, hist = load_history(tenant_id)
    hist.append({'label': label, 'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'value': cur.value})
    value = json.dumps(hist[-HISTORY_LIMIT:])
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=HISTORY_KEY, value=value, tenant_id=tenant_id))


def save_schedule_result(tenant_id, schedule, label=None):
    """يحفظ الجدول الحالي، وقبله نسخة من السابق للتراجع (إن أُعطي label). يحفظ في قاعدة البيانات."""
    if label:
        push_history(tenant_id, label)
    value = json.dumps(schedule)
    row = _row(tenant_id, 'schedule_result')
    if row:
        row.value = value
    else:
        db.session.add(Setting(key='schedule_result', value=value, tenant_id=tenant_id))
    db.session.commit()


def undo_info(tenant_id):
    _r, hist = load_history(tenant_id)
    last = hist[-1] if hist else {}
    return {'undo_count': len(hist), 'undo_label': last.get('label', ''), 'undo_at': last.get('at', '')}


def undo(tenant_id):
    """يعيد الجدول الحالي إلى ما قبل آخر تغيير. يعيد (الجدول المستعاد، الجدول قبل التراجع، النسخة) أو None."""
    row, hist = load_history(tenant_id)
    if not hist:
        return None
    snap = hist.pop()
    try:
        restored = json.loads(snap['value'])
    except (ValueError, KeyError, TypeError):
        return None
    cur = _row(tenant_id, 'schedule_result')
    try:
        before = json.loads(cur.value) if cur and cur.value else None
    except ValueError:
        before = None
    if cur:
        cur.value = snap['value']
    else:
        db.session.add(Setting(key='schedule_result', value=snap['value'], tenant_id=tenant_id))
    row.value = json.dumps(hist)
    db.session.commit()
    return restored, before, snap
