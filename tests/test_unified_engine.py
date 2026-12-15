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



def _slot(time, pri=(), res=()):
    return {'time': time, 'primary_levels': list(pri), 'reserve_levels': list(res)}


def test_relocation_slots_follow_placement_rules():
    from app.services.exams_algorithms import _relocation_slots
    es = {'d1': [_slot('t1', pri=['L1']), _slot('t2', res=['L1', 'L2'])],
          'd2': [_slot('t1', pri=['L1']), _slot('t2', res=['L1', 'L2'])],
          'd3': [_slot('t1', pri=['L2'])]}
    hall = [{'name': 'ق1', 'type': 'صغيرة'}]
    exam = {'date': 'd1', 'time': 't1', 'level': 'L1', 'halls': hall, 'guards': []}
    other = {'date': 'd2', 'time': 't1', 'level': 'L9', 'halls': hall, 'guards': []}     # يحجز ق1 في d2/t1
    sched = {'d1': {'t1': [exam]}, 'd2': {'t1': [other]}}
    settings = {'examSchedule': es}
    assert _relocation_slots(exam, sched, settings) == []        # الأساسية الأخرى محجوزة القاعة، والاحتياطي للفائض فقط
    sched['d2']['t1'] = []
    assert _relocation_slots(exam, sched, settings) == [('d2', 't1')]
    # امتحان في فترة احتياطية: يمكنه الانتقال إلى احتياطية أخرى، ما لم تكن مشفَّرة لمجموعة عزل أخرى
    exam2 = {'date': 'd1', 'time': 't2', 'level': 'L1', 'halls': [{'name': 'ق2', 'type': 'صغيرة'}], 'guards': []}
    foreign = {'date': 'd2', 'time': 't2', 'level': 'L2', 'halls': [{'name': 'ق3', 'type': 'صغيرة'}], 'guards': []}
    sched = {'d1': {'t2': [exam2]}, 'd2': {'t2': [foreign]}}
    settings['isolation_groups'] = {'G1': ['L1'], 'G2': ['L2']}
    assert ('d2', 't2') not in _relocation_slots(exam2, sched, settings)
    settings['isolation_groups'] = {'G1': ['L1']}                # L2 حرّ (جوكر)
    assert ('d2', 't2') in _relocation_slots(exam2, sched, settings)


def test_swap_moves_subject_with_its_fixed_owner_only():
    from app.services.exams_algorithms import _swap_exam_slots
    from collections import defaultdict
    hall = [{'name': 'ق', 'type': 'صغيرة'}, {'name': 'ق2', 'type': 'صغيرة'}]
    a = {'uuid': 'A', 'date': 'd1', 'time': 't', 'level': 'L', 'subject': 'م1', 'professor': 'أ', 'halls': hall, 'guards': ['أ', 'س']}
    b = {'uuid': 'B', 'date': 'd2', 'time': 't', 'level': 'L', 'subject': 'م2', 'professor': 'ب', 'halls': hall, 'guards': ['ب', 'ص']}
    sched = {'d1': {'t': [a]}, 'd2': {'t': [b]}}
    locked = {('A', 'أ'), ('B', 'ب')}
    pa = defaultdict(list, {'أ': [a], 'س': [a], 'ب': [b], 'ص': [b]})
    settings = {'unavailableDays': {}, 'dutyPatterns': {}}
    dm = {'d1': 0, 'd2': 1}
    assert _swap_exam_slots(sched, a, b, settings, [], locked, pa, {}, dm)
    assert (a['subject'], a['uuid'], a['guards']) == ('م2', 'B', ['ب', 'س'])     # م2 وأستاذها في d1، وس باقٍ
    assert (b['subject'], b['uuid'], b['guards']) == ('م1', 'A', ['أ', 'ص'])
    # أستاذ المادة غير متاح في اليوم الجديد: لا تبادل ولا تعديل
    settings['unavailableDays'] = {'ب': ['d2']}
    before = (dict(a), dict(b))
    assert not _swap_exam_slots(sched, a, b, settings, [], locked, pa, {}, dm)
    assert (a['subject'], b['subject']) == (before[0]['subject'], before[1]['subject'])


def test_unified_keeps_timetable_rules_and_owner_duties(app, hod, exams_tenant):
    """بعد المحرك الشامل (ومعه نقل المواد): كل مادة مرة واحدة، في فترة صالحة لمستواها، بلا قاعة محجوزة مرتين،
    وأستاذ المادة المثبَّت ما زال يحرس امتحان مادته."""
    from app.database import ExamSetting
    tid, _data = exams_tenant
    _set(app, tid, assignOwnerAsGuard=True)
    res, _logs = _run(app, tid, ['unified'], {'unifiedIter': '200', 'unifiedDestroy': '20'})
    assert res['success']
    with app.app_context():
        es = json.loads(ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first().value)
    seen = set()
    for date, slots in res['schedule'].items():
        for time, exams in slots.items():
            halls = [h['name'] for e in exams for h in e.get('halls', [])]
            assert len(halls) == len(set(halls)), (date, time)
            slot = next(s for s in es[date] if s['time'] == time)
            allowed = set(slot.get('primary_levels') or []) | set(slot.get('reserve_levels') or [])
            for e in exams:
                key = (e['subject'], e['level'])
                assert key not in seen
                seen.add(key)
                assert set(e['level'].split(' + ')) & allowed, (e['subject'], date, time)
    owners = {}
    for d in res['schedule'].values():
        for exams in d.values():
            for e in exams:
                if e.get('professor') and e['professor'] != 'غير محدد':
                    owners.setdefault(e['professor'], []).append(e)
    for prof, exams in owners.items():
        assert any(prof in e['guards'] for e in exams), prof



def test_last_day_restriction_blocks_only_the_last_day():
    from app.services.exams_algorithms import last_day_blocked_slots, _relocation_slots
    es = {'d1': [_slot('09', pri=['L']), _slot('11', pri=['L']), _slot('13', pri=['L'])],
          'd2': [_slot('09', pri=['L']), _slot('11', pri=['L']), _slot('13', pri=['L'])]}
    assert last_day_blocked_slots({'examSchedule': es, 'lastDayRestriction': 'none'}) == set()
    assert last_day_blocked_slots({'examSchedule': es, 'lastDayRestriction': 'last_2'}) == {('d2', '11'), ('d2', '13')}
    exam = {'date': 'd1', 'time': '09', 'level': 'L', 'halls': [{'name': 'ق', 'type': 'صغيرة'}], 'guards': []}
    slots = _relocation_slots(exam, {'d1': {'09': [exam]}}, {'examSchedule': es, 'lastDayRestriction': 'last_2'})
    assert ('d2', '11') not in slots and ('d2', '13') not in slots and ('d2', '09') in slots


def test_primary_and_reserve_exams_of_a_level_may_swap():
    from app.services.exams_algorithms import _swap_exam_slots
    from collections import defaultdict
    hall = [{'name': 'ق', 'type': 'صغيرة'}]
    a = {'uuid': 'A', 'date': 'd1', 'time': '09', 'level': 'L', 'subject': 'م1', 'professor': 'أ', 'halls': hall, 'guards': ['س']}
    b = {'uuid': 'B', 'date': 'd2', 'time': '13', 'level': 'L', 'subject': 'م2', 'professor': 'ب', 'halls': hall, 'guards': ['ص']}
    es = {'d1': [_slot('09', pri=['L'])], 'd2': [_slot('13', res=['L'])]}
    sched = {'d1': {'09': [a]}, 'd2': {'13': [b]}}
    assert _swap_exam_slots(sched, a, b, {'examSchedule': es}, [], set(), defaultdict(list), {}, {'d1': 0, 'd2': 1})
    assert (a['subject'], b['subject']) == ('م2', 'م1')


def test_generation_leaves_blocked_last_slots_empty(app, hod, exams_tenant):
    from app.database import ExamSetting
    tid, _data = exams_tenant
    _set(app, tid, lastDayRestriction='last_1')
    with app.app_context():
        es = json.loads(ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first().value)
    last = max(es)
    last_time = sorted(s['time'] for s in es[last])[-1]
    res, _logs = _run(app, tid, ['unified'], {'unifiedIter': '150', 'unifiedDestroy': '20'})
    assert res['success']
    assert not res['schedule'].get(last, {}).get(last_time)



def test_pinned_manual_layout_is_never_moved_unless_allowed(app, hod, exams_tenant):
    from app.database import db, ExamSetting
    tid, _data = exams_tenant
    _set(app, tid, assignOwnerAsGuard=True)
    first, _l = _run(app, tid, ['unified'], {'unifiedIter': '50', 'unifiedDestroy': '20'})
    plan = {d: {t: [{k: v for k, v in e.items() if k != 'guards'} for e in ex] for t, ex in s.items() if ex}
            for d, s in first['schedule'].items()}
    with app.app_context():
        db.session.add(ExamSetting(key='pinned_subject_schedule', value=json.dumps(plan), tenant_id=tid))
        db.session.commit()
    where = lambda sched: {(e['subject'], e['level']): (d, t) for d, s in sched.items() for t, ex in s.items() for e in ex}
    pinned = where(plan)
    res, _l = _run(app, tid, ['unified'], {'unifiedIter': '300', 'unifiedDestroy': '20', 'allowPinnedSwap': False})
    assert res['success'] and where(res['schedule']) == pinned          # المخطط المثبَّت لم يتغير
    res, _l = _run(app, tid, ['unified'], {'unifiedIter': '300', 'unifiedDestroy': '20', 'allowPinnedSwap': True})
    assert res['success'] and set(where(res['schedule'])) == set(pinned)  # مع السماح: المواد نفسها، وقد تتغير مواعيدها
