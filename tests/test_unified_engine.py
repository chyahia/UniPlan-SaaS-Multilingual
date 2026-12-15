# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""المحرك الشامل: فحص الموضع الصحيح، والتحسين مع بقاء نقص، وجدول الحرارة."""
import json

from test_engines import exams_tenant  # noqa: F401 (fixture)
from test_exams_algorithm import _run, _set
from app.services.exams_algorithms import _valid_at_position


def test_position_check_uses_the_donated_seat():
    big = [{'name': 'م', 'type': 'كبيرة'}, {'name': 'ق', 'type': 'صغيرة'}]
    exam = {'date': 'd1', 'time': 't1', 'halls': big, 'guards': ['أ', 'ب', 'ج']}   # مقعدان كبيران ثم صغير
    settings = {'guardsLargeHall': 2, 'maxShifts': '0', 'maxLargeHallShifts': '1', 'dutyPatterns': {'د': 'unlimited'}}
    counts = {'د': 1}                     # بلغ سقف القاعات الكبيرة
    assert not _valid_at_position('د', exam, 0, {}, counts, settings, {})   # مقعد كبير: مرفوض
    assert _valid_at_position('د', exam, 2, {}, counts, settings, {})       # مقعد صغير: مقبول


def test_optimisation_runs_even_when_shortage_remains(app, hod, exams_tenant):
    tid, data = exams_tenant
    from app.database import ExamSetting
    with app.app_context():
        dates = sorted(json.loads(ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first().value).keys())
    names = sorted(t['name'] for t in data['teachers'])
    un = {n: [dates[(i + k) % len(dates)] for k in range(3)] for i, n in enumerate(names)}
    _set(app, tid, enableCustomTargets=False, unavailableDays=un, maxShifts='6', maxLargeHallShifts='3')
    res, logs = _run(app, tid, ['unified'], {'unifiedIter': '120', 'unifiedDestroy': '20'})
    assert res['success']
    assert any('فشلت حتى LNS' in l for l in logs)
    assert any('بدء المرحلة 2' in l for l in logs)
    start = next(i for i, l in enumerate(logs) if 'بدء المرحلة 2' in l)
    progress = [l for l in logs[start:] if l.startswith('PROGRESS:')]
    assert 0 < len(progress) <= 101 and len(progress) < 120   # رسالة تقدم لكل نسبة مئوية فقط
