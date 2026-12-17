# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""التخفيف عن أستاذ: حراسة أو اثنتان أو ثلاث أقل من حصته."""
import statistics

from test_engines import exams_tenant  # noqa: F401 (fixture)
from test_exams_algorithm import _run, _set
from app.services.exams_algorithms import (
    calculate_cost, professor_reductions, reduce_pattern, reduced_targets, reduction_offsets)

HALL_S = [{'name': 'ق', 'type': 'صغيرة'}]
HALL_L = [{'name': 'م', 'type': 'كبيرة'}]


def test_reduce_pattern_takes_large_first():
    assert reduce_pattern(2, 3, 1) == (1, 3)
    assert reduce_pattern(1, 3, 2) == (0, 2)
    assert reduce_pattern(0, 1, 3) == (0, 0)


def test_reductions_ignore_named_and_invalid_values():
    s = {'professorReductions': {'أ': 2, 'ب': '1', 'ج': 0, 'د': 5, 'هـ': 'x', 'و': 1},
         'enableCustomTargets': True, 'customTargetPatterns': [{'large': 1, 'other': 2, 'count': 3}],
         'professorTargets': {'و': '1-2'}}
    assert professor_reductions(s) == {'أ': 2, 'ب': 1}


def _sched(guards_by_exam):
    return {'2027-01-10': {'09:00': [{'uuid': str(i), 'halls': HALL_S, 'guards': g} for i, g in enumerate(guards_by_exam)]}}


def test_auto_balance_counts_reduction_as_extra_load():
    profs = ['أ', 'ب', 'ج']
    s = {'professorReductions': {'أ': 1}, 'largeHallWeight': 2, 'guardsLargeHall': 1}
    even = _sched([['أ'], ['ب'], ['ب'], ['ج'], ['ج']])      # أ حراسة، والباقون حراستان
    flat = _sched([['أ'], ['أ'], ['ب'], ['ب'], ['ج']])      # التساوي العادي يُعدّ انحرافاً لأ
    assert reduction_offsets(s, profs, even, other_weight=1.0) == {'أ': 1.0}   # لا قاعات كبيرة: تُنقص الأخرى
    assert calculate_cost(even, s, profs, {}, {})[2] == 0.0
    assert calculate_cost(flat, s, profs, {}, {})[2] == 2.0
    # مع وجود قاعات كبيرة تُحتسب الكبيرة أولاً
    big = {'2027-01-10': {'09:00': [{'uuid': '1', 'halls': HALL_L, 'guards': ['ب']}, {'uuid': '2', 'halls': HALL_L, 'guards': ['ج']},
                                    {'uuid': '3', 'halls': HALL_L, 'guards': ['أ']}]}}
    assert reduction_offsets(s, profs, big, other_weight=1.0) == {'أ': 2.0}


def test_custom_targets_judge_reduced_teacher_on_lighter_pattern():
    s = {'enableCustomTargets': True, 'customTargetPatterns': [{'large': 0, 'other': 2, 'count': 2}, {'large': 0, 'other': 3, 'count': 1}],
         'professorReductions': {'أ': 1}}
    targets, base = reduced_targets(s)
    assert base == (0, 2) and targets == {'أ': (0, 1)}
    profs = ['أ', 'ب', 'ج']
    good = _sched([['أ'], ['ب'], ['ب'], ['ج'], ['ج'], ['ج']])     # أ:1، ب:2، ج:3
    bad = _sched([['أ'], ['أ'], ['ب'], ['ب'], ['ج'], ['ج']])       # أ:2
    assert calculate_cost(good, s, profs, {}, {})[2] == 0.0
    assert calculate_cost(bad, s, profs, {}, {})[2] > 0.0


def test_generation_gives_reduced_teachers_less(app, hod, exams_tenant):
    client, token, _t = hod
    tid, data = exams_tenant
    names = sorted(t['name'] for t in data['teachers'])
    reduced = names[:3]
    _set(app, tid, professorReductions={p: 2 for p in reduced}, enableCustomTargets=False, maxShifts='0')
    res, _logs = _run(app, tid, ['lns'], {'lnsIter': '40', 'lnsDestroy': '20'})
    assert res['success'], res
    count = {n: 0 for n in names}
    for d in res['schedule'].values():
        for sl in d.values():
            for e in sl:
                for g in e['guards']:
                    if g in count:
                        count[g] += 1
    others = statistics.median(count[n] for n in names if n not in reduced)
    assert statistics.mean(count[n] for n in reduced) < others
    # تقرير التوازن: هدف المخفَّف عنه أخف
    totals = {(r['large_count'], r['other_count']): r['target_count'] for r in res['stats']['balance_report_data']['details']}
    assert sum(totals.values()) == len(names)


def test_rename_moves_reduction(app, hod, exams_tenant):
    import json
    from app.database import ExamSetting, ExamTeacher
    client, token, _t = hod
    tid, data = exams_tenant
    with app.app_context():
        t = ExamTeacher.query.filter_by(tenant_id=tid).first()
        tid_prof, old = t.id, t.name
    _set(app, tid, professorReductions={old: 2})
    r = client.put(f'/exams/api/edit-professor/{tid_prof}', json={'name': 'اسم جديد للتجربة'}, headers={'X-CSRFToken': token})
    assert r.status_code == 200, r.get_data(as_text=True)
    with app.app_context():
        ms = json.loads(ExamSetting.query.filter_by(key='main_settings', tenant_id=tid).first().value)
    assert ms['professorReductions'] == {'اسم جديد للتجربة': 2}


def test_reduction_chosen_per_kind():
    """«ك-أ»: يُنقص من الكبيرة ومن الأخرى ما اختير بالضبط (أخرى وحدها ممكنة)، والصيغة القديمة تبقى."""
    assert reduce_pattern(2, 4, (0, 1)) == (2, 3)
    assert reduce_pattern(2, 4, (1, 1)) == (1, 3)
    assert reduce_pattern(2, 4, (2, 1)) == (0, 3)
    assert reduce_pattern(1, 4, (3, 0)) == (0, 4)
    s = {'professorReductions': {'أ': '0-1', 'ب': '2-1', 'ج': '0-0', 'د': '4-0', 'هـ': 1, 'و': '1-x'}}
    assert professor_reductions(s) == {'أ': (0, 1), 'ب': (2, 1), 'هـ': 1}
    s = {'enableCustomTargets': True, 'customTargetPatterns': [{'large': 2, 'other': 4, 'count': 3}, {'large': 3, 'other': 2, 'count': 1}],
         'professorReductions': {'أ': '0-1', 'ب': '1-1'}}
    assert reduced_targets(s) == ({'أ': (2, 3), 'ب': (1, 3)}, (2, 4))


def test_auto_balance_offset_counts_other_reduction_at_other_weight():
    profs = ['أ', 'ب', 'ج']
    s = {'professorReductions': {'أ': '0-1'}, 'largeHallWeight': 2, 'guardsLargeHall': 1}
    big = {'2027-01-10': {'09:00': [{'uuid': '1', 'halls': HALL_L, 'guards': ['ب']}, {'uuid': '2', 'halls': HALL_L, 'guards': ['ج']},
                                    {'uuid': '3', 'halls': HALL_L, 'guards': ['أ']}]}}
    assert reduction_offsets(s, profs, big, other_weight=1.0) == {'أ': 1.0}      # أخرى وحدها، مع وجود قاعات كبيرة
    s['professorReductions'] = {'أ': '1-1'}
    assert reduction_offsets(s, profs, big, other_weight=1.0) == {'أ': 3.0}
