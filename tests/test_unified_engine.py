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


def _structures(schedule):
    from collections import defaultdict
    prof_duties, prof_assignments, prof_large = defaultdict(list), defaultdict(list), defaultdict(int)
    stats = defaultdict(lambda: {'large': 0, 'other': 0})
    for d, slots in schedule.items():
        for t, exams in slots.items():
            for e in exams:
                for i, g in enumerate(e['guards']):
                    prof_duties[g].append({'exam': e, 'guard_index': i})
                    prof_assignments[g].append(e)
                    stats[g]['other'] += 1
    return prof_duties, prof_assignments, prof_large, stats


def test_pattern_ok():
    from app.services.exams_algorithms import _pattern_ok
    assert _pattern_ok('consecutive_strict', [2, 3]) and not _pattern_ok('consecutive_strict', [1, 3])
    assert not _pattern_ok('flexible_2_days', [1]) and _pattern_ok('flexible_2_days', [])
    assert _pattern_ok('flexible_3_days', [0, 4]) and not _pattern_ok('one_day_only', [0, 1])


def _ex(uid, date, guards):
    return {'uuid': uid, 'date': date, 'time': 't', 'halls': [{'name': 'ق' + uid, 'type': 'صغيرة'}], 'guards': guards}


def test_hard_move_relocates_teacher_whose_next_day_is_unavailable():
    from app.services.exams_algorithms import _apply_hard_move, build_date_map
    sched = {'d1': {'t': [_ex('1', 'd1', ['أ'])]}, 'd2': {'t': [_ex('2', 'd2', ['هـ'])]},
             'd3': {'t': [_ex('3', 'd3', ['ب'])]}, 'd4': {'t': [_ex('4', 'd4', ['ج'])]}}
    pats = {'أ': 'consecutive_strict', 'ب': 'unlimited', 'ج': 'unlimited', 'د': 'unlimited', 'هـ': 'unlimited'}
    settings = {'dutyPatterns': pats, 'unavailableDays': {'أ': ['d2']}, 'maxShifts': '0', 'maxLargeHallShifts': '0'}
    dm = build_date_map(list(sched), settings)
    pd, pa, pl, st = _structures(sched)
    assert _apply_hard_move(pd, pa, pl, st, settings, pats, dm, set(), list(pats), (3, 1))
    days = {e['date'] for s in sched.values() for ex in s.values() for e in ex if 'أ' in e['guards']}
    assert days == {'d3', 'd4'}                       # نُقل إلى يومين متتاليين متاحين
    assert sched['d1']['t'][0]['guards'] != ['أ']      # وتنازل عن يومه الأول


def test_hard_move_aligns_partners():
    from app.services.exams_algorithms import _apply_hard_move, build_date_map
    sched = {'d1': {'t': [_ex('1', 'd1', ['أ']), _ex('2', 'd1', ['ج'])]},
             'd2': {'t': [_ex('3', 'd2', ['ب']), _ex('4', 'd2', ['د'])]}}
    pats = {p: 'unlimited' for p in ('أ', 'ب', 'ج', 'د', 'هـ')}
    settings = {'dutyPatterns': pats, 'maxShifts': '0', 'maxLargeHallShifts': '0', 'professorPartnerships': [['أ', 'ب']]}
    dm = build_date_map(list(sched), settings)
    pd, pa, pl, st = _structures(sched)
    assert _apply_hard_move(pd, pa, pl, st, settings, pats, dm, set(), list(pats), (3, 1))
    days = lambda p: {e['date'] for s in sched.values() for ex in s.values() for e in ex if p in e['guards']}
    assert days('أ') == days('ب')
