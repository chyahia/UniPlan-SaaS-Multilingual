# -*- coding: utf-8 -*-
"""LNS وVNS في الامتحانات السداسية: حراسة القاعة الكبيرة تُحسب حسب موضع الحارس، كما في التقرير."""
from app.services.exams_algorithms import (
    _guard_loads, run_large_neighborhood_search, desperation_repair_pass, build_date_map, calculate_cost)

D1, D2 = '2027-01-04', '2027-01-05'
BIG_SMALL = [{'name': 'مدرج', 'type': 'كبيرة'}, {'name': 'قاعة', 'type': 'صغيرة'}]


class _Log(list):
    def put(self, msg):
        self.append(msg)


def _exam(date, time, guards, uid):
    return {'date': date, 'time': time, 'subject': uid, 'professor': '', 'uuid': uid,
            'halls': [dict(h) for h in BIG_SMALL], 'guards': list(guards)}


def test_guard_loads_counts_large_hall_by_position():
    exams = [_exam(D1, '08:00', ['أ', 'ب'], 'e1'), _exam(D1, '10:00', ['ج', 'ب'], 'e2')]
    assignments, large, load = _guard_loads(exams, 1, 3.0, 1.0)
    assert large['أ'] == 1 and large['ب'] == 0          # ب يحرس القاعة الصغيرة في الامتحانين
    assert load['ب'] == 2.0 and load['أ'] == 3.0
    assert len(assignments['ب']) == 2


def _settings():
    return {'guardsLargeHall': 1, 'guardsSmallHall': 1, 'maxShifts': '10', 'maxLargeHallShifts': '2',
            'unavailableDays': {'ب': [D1], 'ج': [D1], 'د': [D1]},
            'lnsIterations': 1, 'lnsDestroyFraction': 0.0}


def test_lns_does_not_count_small_hall_guard_of_mixed_exam_as_large():
    """«أ» حرس القاعة الصغيرة في امتحانين مختلطين: ليس له أي حراسة في قاعة كبيرة،
    فيصلح لموضع القاعة الكبيرة الناقص رغم أن سقف الكبيرة 2."""
    profs = ['أ', 'ب', 'ج', 'د']
    schedule = {D1: {'08:00': [_exam(D1, '08:00', ['ب', 'أ'], 'e1')],
                     '10:00': [_exam(D1, '10:00', ['ج', 'أ'], 'e2')],
                     '12:00': [_exam(D1, '12:00', ['**نقص**', 'د'], 'e3')]}}
    settings = _settings()
    patterns = {p: 'unlimited' for p in profs}
    date_map = build_date_map([D1, D2])
    best, *_rest = run_large_neighborhood_search(schedule, settings, profs, patterns, date_map, _Log())
    assert best[D1]['12:00'][0]['guards'] == ['أ', 'د']
    assert calculate_cost(best, settings, profs, patterns, date_map)[0] == 0


def test_desperation_fills_shortage_in_place():
    """فريق الطوارئ يملأ النقص في موضعه، فلا يتزحزح حارس القاعة الصغيرة إلى موضع الكبيرة."""
    profs = ['أ', 'هـ']
    schedule = {D1: {'08:00': [_exam(D1, '08:00', ['**نقص**', 'أ'], 'e1')]}}
    settings = dict(_settings(), unavailableDays={})
    out = desperation_repair_pass(schedule, settings, profs, {p: 'unlimited' for p in profs}, build_date_map([D1]))
    assert out[D1]['08:00'][0]['guards'] == ['هـ', 'أ']


def test_lns_repair_completes_a_two_day_pattern():
    """أستاذ «يومين» له يوم واحد يُعطى اليوم الثاني، ولو كان غيره أخف عبئاً:
    إعطاؤه للأخف يترك أستاذين بنمط ناقص."""
    profs = ['أ', 'ب']
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    e1 = dict(_exam(D1, '08:00', ['أ'], 'e1'), halls=small)
    e2 = dict(_exam(D2, '08:00', ['**نقص**'], 'e2'), halls=small)
    schedule = {D1: {'08:00': [e1]}, D2: {'08:00': [e2]}}
    settings = dict(_settings(), unavailableDays={})
    patterns = {p: 'flexible_2_days' for p in profs}
    date_map = build_date_map([D1, D2])
    best, *_rest = run_large_neighborhood_search(schedule, settings, profs, patterns, date_map, _Log())
    assert best[D2]['08:00'][0]['guards'] == ['أ']
    assert calculate_cost(best, settings, profs, patterns, date_map)[:2] == (0, 0)


def test_vns_still_balances_when_a_hard_error_cannot_be_fixed():
    """خطأ صارم لا يُصلح (حراسة مثبّتة في يوم غياب) لا يمنع VNS من موازنة الأعباء:
    كانت تُهمل الانحراف ما دام خطأ صارم، فتعيد الجدول كما دخل."""
    from app.services.exams_algorithms import run_variable_neighborhood_search
    profs = ['أ', 'ب', 'ج']
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    schedule = {D1: {'08:00': [dict(_exam(D1, '08:00', ['أ'], 'e1'), halls=small)],
                     '10:00': [dict(_exam(D1, '10:00', ['ب'], 'e2'), halls=small)],
                     '12:00': [dict(_exam(D1, '12:00', ['ب'], 'e3'), halls=small)]}}
    settings = dict(_settings(), unavailableDays={'أ': [D1]}, vnsIterations=10, vnsMaxK=2)   # 3 دورات تفشل نادراً (3 من 200 بذرة)
    patterns = {p: 'unlimited' for p in profs}
    date_map = build_date_map([D1])
    before = calculate_cost(schedule, settings, profs, patterns, date_map)
    best, *_rest = run_variable_neighborhood_search(schedule, settings, profs, patterns, date_map, _Log(),
                                                    locked_guards={('e1', 'أ')})
    after = calculate_cost(best, settings, profs, patterns, date_map)
    assert after[1] == before[1] == 1
    assert after[2] < before[2]


def test_reduction_leftover_is_added_to_the_other_patterns_within_limits():
    """مثال القسم: «-1» لأستاذ من (2، 4) يترك حراسة كبيرة. مع حد 6 حراسات و3 كبيرة لا يقبلها
    (2، 4) ولا (3، 2) زيادةً، فيصير أستاذ من (2، 4) إلى (3، 3)، ثم أستاذ من (3، 2) إلى (3، 3)."""
    from collections import Counter
    from app.services.exams_algorithms import _adjust_targets
    settings = {'maxShifts': '6', 'maxLargeHallShifts': '3', 'largeHallWeight': 2, 'otherHallWeight': 1}
    before = Counter({(3, 3): 3, (3, 2): 14, (2, 4): 21})
    after = _adjust_targets(before, 94, 121, settings)
    assert after == Counter({(3, 3): 5, (3, 2): 13, (2, 4): 20})
    assert sum(k[0] * c for k, c in after.items()) == 94 and sum(k[1] * c for k, c in after.items()) == 121


def test_pattern_swap_exchanges_a_large_duty_for_another():
    """«أ» نمطه بالاسم (0 كبيرة، 1 أخرى) وله حراسة كبيرة، و«ب» له حراسة أخرى والمطلوب للباقين (1، 0):
    يتبادلان، ولا يتغير عدد حراسات أيٍّ منهما."""
    from app.services.exams_algorithms import _pattern_swap_move, _guard_loads
    big = [{'name': 'مدرج', 'type': 'كبيرة'}]
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    e1 = dict(_exam(D1, '08:00', ['أ'], 'e1'), halls=big)
    e2 = dict(_exam(D2, '08:00', ['ب'], 'e2'), halls=small)
    settings = {'guardsLargeHall': 1, 'maxShifts': '6', 'maxLargeHallShifts': '3', 'enableCustomTargets': True,
                'customTargetPatterns': [{'large': 0, 'other': 1, 'count': 1}, {'large': 1, 'other': 0, 'count': 1}],
                'professorTargets': {'أ': '0-1'}, 'dutyPatterns': {'أ': 'unlimited', 'ب': 'unlimited'}}
    assignments, large, _load = _guard_loads([e1, e2], 1, 3.0, 1.0)
    stats = {'أ': {'large': 1, 'other': 0}, 'ب': {'large': 0, 'other': 1}}
    duties = {'أ': [{'exam': e1, 'guard_index': 0}], 'ب': [{'exam': e2, 'guard_index': 0}]}
    assert _pattern_swap_move(duties, assignments, large, stats, settings, build_date_map([D1, D2]),
                              set(), ['أ', 'ب'], 1, (1, 1))
    assert e1['guards'] == ['ب'] and e2['guards'] == ['أ']


def _dept_patterns(c33=3, c32=14, c24=22):
    return [{'large': 1, 'other': 1, 'count': 1}, {'large': 3, 'other': 3, 'count': c33},
            {'large': 3, 'other': 2, 'count': c32}, {'large': 2, 'other': 4, 'count': c24}]


def test_update_patterns_button_applies_the_reduction_and_undoes_it(app, hod):
    """زر «تحديث الأنماط»: «-1» لأستاذ يجعل الأنماط (1:1، 5:3+3، 13:3+2، 21:2+4)، والمخفَّف عنه معدود
    في 2+4. وبعد إزالة التخفيف يعيدها الزر كما كانت."""
    client, token, tid = hod
    profs = [f'أستاذ {i:02d}' for i in range(1, 41)]
    body = {'customTargetPatterns': _dept_patterns(), 'professorTargets': {profs[0]: '1-1'},
            'professorReductions': {profs[1]: 1}, 'professors': profs, 'maxShifts': '6',
            'maxLargeHallShifts': '3', 'largeHallWeight': '2', 'otherHallWeight': '1',
            'totalLarge': 96, 'totalOther': 126}
    r = client.post('/exams/api/adjust-target-patterns', json=body, headers={'X-CSRFToken': token})
    assert r.json['success'] and r.json['matches']
    assert r.json['patterns'] == _dept_patterns(5, 13, 21)
    body.update(customTargetPatterns=r.json['patterns'], professorReductions={})
    r = client.post('/exams/api/adjust-target-patterns', json=body, headers={'X-CSRFToken': token})
    assert r.json['patterns'] == _dept_patterns()
    r = client.post('/exams/api/adjust-target-patterns', json=body | {'customTargetPatterns': _dept_patterns()},
                    headers={'X-CSRFToken': token})
    assert r.json['success'] and r.json['matches'] and r.json['patterns'] == _dept_patterns()


def test_leftover_goes_to_common_patterns_not_to_a_single_special_one():
    """كما في صفحة القسم: نمط (1، 1) لأستاذ واحد غير معيَّن بالاسم. الحراسة الكبيرة التي يتركها «-1»
    لا تُعطى له (وإن كان أخف الأنماط)، بل تذهب إلى الأنماط الكثيرة وتنتهي إلى أنماط موجودة."""
    from collections import Counter
    from app.services.exams_algorithms import _adjust_targets
    settings = {'maxShifts': '6', 'maxLargeHallShifts': '3', 'largeHallWeight': 2, 'otherHallWeight': 1}
    before = Counter({(1, 1): 1, (3, 3): 3, (3, 2): 14, (2, 4): 21})
    after = _adjust_targets(before, 95, 122, settings)
    assert after == Counter({(1, 1): 1, (3, 3): 5, (3, 2): 13, (2, 4): 20})
