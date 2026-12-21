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


# ---------------- بداية العمل ونهايته ----------------
def _bd_schedule():
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    mk = lambda d, t, g, u: dict(_exam(d, t, g, u), halls=small)
    return {D1: {'08:00': [mk(D1, '08:00', ['أ'], 'a1')], '10:00': [mk(D1, '10:00', ['ب'], 'a2')],
                 '12:00': [mk(D1, '12:00', ['ب'], 'a3')]},
            D2: {'08:00': [mk(D2, '08:00', ['ب'], 'b1')], '10:00': [mk(D2, '10:00', ['ج'], 'b2')],
                 '12:00': [mk(D2, '12:00', ['أ'], 'b3')]}}


def test_boundary_violations_first_and_last_working_day():
    from app.services.exams_algorithms import boundary_violations, generate_violation_report
    s = _bd_schedule()
    settings = {'noFirstSlotFirstDay': ['أ', 'ج'], 'noLastSlotLastDay': ['أ', 'ب']}
    v = boundary_violations(s, settings)
    # أ: أول أيامه D1 وفيه الفترة الأولى، وآخرها D2 وفيه الأخيرة. ب: آخر أيامه D2 ولا يحرس 12:00 فيه.
    # ج: يومه الوحيد D2 ويحرس 10:00 (لا أولى ولا أخيرة)
    assert v == [('أ', D1, '08:00', 'first'), ('أ', D2, '12:00', 'last')]
    soft = generate_violation_report(s, settings, ['أ', 'ب', 'ج'])['soft']
    assert sum('بداية العمل' in w for w in soft) == 1 and sum('نهاية العمل' in w for w in soft) == 1


def test_boundary_penalty_is_a_soft_constraint_not_deviation():
    from app.services.exams_algorithms import calculate_cost
    s = _bd_schedule()
    profs = ['أ', 'ب', 'ج']
    base = calculate_cost(s, {}, profs, {}, build_date_map([D1, D2]))
    flagged = calculate_cost(s, {'noFirstSlotFirstDay': ['أ']}, profs, {}, build_date_map([D1, D2]))
    # الانحراف للعدل وحده؛ المخالفة في القيود المرنة بنقاط أهميتها («مهم» = 10)
    assert flagged[2] == base[2] and flagged[3] == base[3] + 10


def test_boundary_move_swaps_within_the_same_day():
    """«أ» يحرس الفترة الأولى من أول أيامه: يبادل «ب» حراسته في فترة أخرى من اليوم نفسه."""
    from collections import defaultdict
    from app.services.exams_algorithms import _boundary_move, _guard_loads, boundary_violations
    s = _bd_schedule()
    settings = dict(_settings(), unavailableDays={}, noFirstSlotFirstDay=['أ'],
                    dutyPatterns={p: 'unlimited' for p in 'أبج'})
    exams = [e for d in s.values() for sl in d.values() for e in sl]
    duties = defaultdict(list)
    for e in exams:
        for i, g in enumerate(e['guards']):
            duties[g].append({'exam': e, 'guard_index': i})
    assign, large, load = _guard_loads(exams, 1, 3.0, 1.0)
    assert _boundary_move(s, settings, ['أ', 'ب', 'ج'], duties, assign, large, build_date_map([D1, D2]), set(),
                          lambda q: load.get(q, 0))
    assert boundary_violations(s, settings) == []
    assert s[D1]['08:00'][0]['guards'] == ['ب']


# ---------------- الأستاذ يحرس امتحان مادته ----------------
def _owner_schedule():
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    own = dict(_exam(D1, '08:00', ['ب'], 'own'), halls=small, professor='أ')
    other = dict(_exam(D1, '08:00', ['أ'], 'oth'), halls=small, professor='ج')
    return {D1: {'08:00': [own, other]}}


def test_owner_elsewhere_case_is_reported_and_fixed_by_a_swap():
    from app.services.exams_algorithms import owner_elsewhere_cases, improve_owner_guarding, generate_violation_report
    s = _owner_schedule()
    profs = ['أ', 'ب', 'ج']
    assert len(owner_elsewhere_cases(s)) == 1
    assert any('حراسة المادة' in w for w in generate_violation_report(s, {}, profs)['soft'])
    settings = dict(_settings(), unavailableDays={})
    new, fixed, left = improve_owner_guarding(s, settings, profs, {p: 'unlimited' for p in profs}, build_date_map([D1]))
    assert (fixed, left) == (1, 0)
    assert new[D1]['08:00'][0]['guards'] == ['أ'] and new[D1]['08:00'][1]['guards'] == ['ب']
    assert s[D1]['08:00'][0]['guards'] == ['ب']   # الجدول الأصلي لم يتغير


def test_owner_swap_respects_locked_guards_and_own_exams():
    from app.services.exams_algorithms import improve_owner_guarding
    s = _owner_schedule()
    s[D1]['08:00'][0]['professor'] = 'أ'
    s[D1]['08:00'][0]['guards'] = ['ب']
    s[D1]['08:00'][1]['professor'] = 'ج'
    profs = ['أ', 'ب', 'ج']
    settings = dict(_settings(), unavailableDays={})
    # «ب» مثبَّت في امتحان «أ»: لا تبادل
    new, fixed, left = improve_owner_guarding(s, settings, profs, {p: 'unlimited' for p in profs},
                                              build_date_map([D1]), locked_guards={('own', 'ب')})
    assert (fixed, left) == (0, 1)


def test_improve_owner_route_without_generation(app, hod):
    client, token, tid = hod
    r = client.post('/exams/api/improve-owner-guarding', json={}, headers={'X-CSRFToken': token})
    assert r.status_code == 404 and not r.json['success']


def test_owner_relaxed_accepts_a_small_balance_cost_strict_does_not():
    """التبادل يزيد الانحراف قليلاً (نقطة واحدة): الطريقة الصارمة ترفضه، وزر التحسين (المتساهل) يقبله."""
    from app.services.exams_algorithms import improve_owner_guarding
    small = [{'name': 'قاعة', 'type': 'صغيرة'}]
    big = [{'name': 'مدرج', 'type': 'كبيرة'}]
    s = {D1: {'08:00': [dict(_exam(D1, '08:00', ['ب'], 'own'), halls=small, professor='أ'),
                        dict(_exam(D1, '08:00', ['أ'], 'oth'), halls=big, professor='ج')],
              '10:00': [dict(_exam(D1, '10:00', ['ب'], 'z'), halls=small, professor='')]}}
    profs = ['أ', 'ب', 'ج']
    settings = dict(_settings(), unavailableDays={}, largeHallWeight=3, otherHallWeight=1)
    pats = {p: 'unlimited' for p in profs}
    _n, fixed, left = improve_owner_guarding(s, settings, profs, pats, build_date_map([D1]))
    assert (fixed, left) == (0, 1)
    new, fixed, left = improve_owner_guarding(s, settings, profs, pats, build_date_map([D1]), relaxed=True)
    assert (fixed, left) == (1, 0) and new[D1]['08:00'][0]['guards'] == ['أ']


# ---------------- أهمية القيود المرنة ----------------
def test_soft_weights_parse_and_default():
    from app.services.exams_algorithms import soft_weights
    assert soft_weights({}) == {'attendance': 10, 'spread': 10, 'own_exam': 10, 'boundary': 10, 'boundary_subject': 10,
                                'named_target': 10}
    w = soft_weights({'softWeights': {'attendance': 20, 'spread': '1', 'own_exam': 0, 'boundary': 7, 'boundary_subject': 40, 'named_target': 'x'}})
    assert w == {'attendance': 20, 'spread': 1, 'own_exam': 0, 'boundary': 10, 'boundary_subject': 40, 'named_target': 10}


def test_soft_weights_change_points_and_disable_notes():
    from app.services.exams_algorithms import generate_violation_report, calculate_cost
    s = _owner_schedule()   # حالة «حراسة المادة»، و«ج» صاحب الامتحان الآخر لا يحرس يوم مادته (كفاءة الحضور)
    profs = ['أ', 'ب', 'ج']
    dm = build_date_map([D1])
    base = generate_violation_report(s, {}, profs)
    assert base['soft_points'] == 20 and len(base['soft']) == 2
    heavy = generate_violation_report(s, {'softWeights': {'own_exam': 20}}, profs)
    assert heavy['soft_points'] == 30
    off = generate_violation_report(s, {'softWeights': {'own_exam': 0}}, profs)
    assert off['soft_points'] == 10 and not any('حراسة المادة' in w for w in off['soft'])
    assert calculate_cost(s, {'softWeights': {'own_exam': 1, 'attendance': 0}}, profs, {}, dm)[3] == 1
    # بداية العمل: عقوبتها في القيود المرنة بنسبة أهميتها، و«غير مهم» يلغيها، والانحراف لا يتأثر
    b = _bd_schedule()
    dm2 = build_date_map([D1, D2])
    c10 = calculate_cost(b, {'noFirstSlotFirstDay': ['أ']}, profs, {}, dm2)
    c20 = calculate_cost(b, {'noFirstSlotFirstDay': ['أ'], 'softWeights': {'boundary': 20}}, profs, {}, dm2)
    c0 = calculate_cost(b, {'noFirstSlotFirstDay': ['أ'], 'softWeights': {'boundary': 0}}, profs, {}, dm2)
    assert c20[2] == c10[2] == c0[2]
    c40 = calculate_cost(b, {'noFirstSlotFirstDay': ['أ'], 'softWeights': {'boundary': 40}}, profs, {}, dm2)
    assert c40[2] == c0[2] and c40[3] - c0[3] == 40
    assert c20[3] - c0[3] == 20 and c10[3] - c0[3] == 10
    # عدد النقاط في سطر الملاحظة بصيغته العربية
    rep = generate_violation_report(b, {'noFirstSlotFirstDay': ['أ'], 'softWeights': {'boundary': 40}}, profs)
    assert any('بداية العمل (-40 نقطة)' in w for w in rep['soft'])
    assert any('(-10 نقاط)' in w for w in generate_violation_report(s, {}, profs)['soft'])


def test_subject_boundary_violations_use_invigilation_days():
    """مادة الأستاذ في الفترة الأولى من أول أيام حراسته مخالفة؛ وفي يوم لا يحرس فيه لا تُعدّ."""
    from app.services.exams_algorithms import subject_boundary_violations, generate_violation_report, calculate_cost
    s = _bd_schedule()
    s[D1]['08:00'][0]['professor'] = 'ب'     # «ب» يحرس D1 (10:00 و12:00) وD2 (08:00): أول أيامه D1
    s[D2]['12:00'][0]['professor'] = 'ب'     # آخر أيامه D2، وآخر فترة فيه 12:00
    s[D2]['10:00'][0]['professor'] = 'ج'     # «ج» يحرس D2 وحده، ومادته في 10:00 (ليست أولى ولا أخيرة)
    settings = {'noFirstSlotFirstDaySubject': ['ب', 'ج'], 'noLastSlotLastDaySubject': ['ب', 'ج']}
    v = [(p, d, t, k) for p, d, t, k, _e in subject_boundary_violations(s, settings)]
    assert v == [('ب', D1, '08:00', 'first'), ('ب', D2, '12:00', 'last')]
    soft = generate_violation_report(s, settings, ['أ', 'ب', 'ج'])['soft']
    assert sum('(المادة)' in w for w in soft) == 2
    off = dict(settings, softWeights={'boundary_subject': 0})
    assert not any('(المادة)' in w for w in generate_violation_report(s, off, ['أ', 'ب', 'ج'])['soft'])
    dm = build_date_map([D1, D2])
    assert calculate_cost(s, settings, ['أ', 'ب', 'ج'], {}, dm)[3] > calculate_cost(s, off, ['أ', 'ب', 'ج'], {}, dm)[3]


# ---------------- القيود المرنة المقدَّمة على الانحراف ----------------
def test_cost_compares_priority_soft_before_deviation():
    from app.services.exams_algorithms import Cost
    fair_with_breach = Cost((0, 0, 0.0, 0, 10))     # عادل، وفيه مخالفة مقدَّمة
    unfair_clean = Cost((0, 0, 20.0, 0, 0))         # انحراف، ولا مخالفة مقدَّمة
    assert unfair_clean < fair_with_breach and min(fair_with_breach, unfair_clean) == unfair_clean
    # بلا قيود مقدَّمة يبقى الانحراف مقدَّماً على سائر المرن
    assert Cost((0, 0, 0.0, 50, 0)) < Cost((0, 0, 2.0, 0, 0))
    # النقص والصارمة قبل كل شيء
    assert Cost((0, 1, 0.0, 0, 0)) > Cost((0, 0, 99.0, 99, 99))
    assert Cost((0, 0, 1.0, 2, 3))[:4] == (0, 0, 1.0, 2)


def test_soft_priority_moves_points_out_of_soft():
    from app.services.exams_algorithms import calculate_cost, soft_priority, format_cost_tuple
    s = _bd_schedule()
    profs = ['أ', 'ب', 'ج']
    dm = build_date_map([D1, D2])
    plain = calculate_cost(s, {'noFirstSlotFirstDay': ['أ']}, profs, {}, dm)
    pri = calculate_cost(s, {'noFirstSlotFirstDay': ['أ'], 'softPriority': ['boundary']}, profs, {}, dm)
    assert plain[4] == 0 and pri[4] == 10 and pri[3] == plain[3] - 10 and pri[2] == plain[2]
    assert 'قيود مرنة مقدَّمة: 10' in format_cost_tuple(pri) and 'مقدَّمة' not in format_cost_tuple(plain)
    # مؤشَّر عليه ومتحقق: تظهر الخانة بصفر؛ ولا تظهر إن لم يؤشَّر على شيء
    zero = calculate_cost(s, {'softPriority': ['boundary']}, profs, {}, dm)
    assert zero[4] == 0 and 'قيود مرنة مقدَّمة: 0' in format_cost_tuple(zero)
    # قيد معطَّل أو مجهول لا يُقدَّم
    assert soft_priority({'softPriority': ['boundary', 'xyz'], 'softWeights': {'boundary': 0}}) == set()
    assert soft_priority({'softPriority': ['own_exam', 'xyz']}) == {'own_exam'}


# ---------------- زر تحسين الملاحظات المرنة ----------------
def test_improve_soft_notes_fixes_boundary_and_owner_cases():
    from app.services.exams_algorithms import improve_soft_notes, boundary_violations, calculate_cost
    profs = ['أ', 'ب', 'ج']
    pats = {p: 'unlimited' for p in profs}
    settings = dict(_settings(), unavailableDays={}, noFirstSlotFirstDay=['أ'])
    s = _bd_schedule()
    dm = build_date_map([D1, D2])
    new, summary, _d0, _d1 = improve_soft_notes(s, settings, profs, pats, dm)
    assert summary['boundary'] == (1, 0) and not boundary_violations(new, settings)
    assert calculate_cost(new, settings, profs, pats, dm)[:2] == (0, 0)
    assert boundary_violations(s, settings)   # الجدول الأصلي لم يتغير
    o = _owner_schedule()
    new_o, summary_o, _a, _b = improve_soft_notes(o, dict(_settings(), unavailableDays={}), profs, pats, build_date_map([D1]))
    assert summary_o['own_exam'] == (1, 0)


def test_improve_soft_notes_skips_disabled_kinds_and_orders_by_weight():
    from app.services.exams_algorithms import improve_soft_notes
    profs = ['أ', 'ب', 'ج']
    pats = {p: 'unlimited' for p in profs}
    settings = dict(_settings(), unavailableDays={}, noFirstSlotFirstDay=['أ'], softWeights={'boundary': 0})
    s = _bd_schedule()
    new, summary, _d0, _d1 = improve_soft_notes(s, settings, profs, pats, build_date_map([D1, D2]))
    assert 'boundary' not in summary and new == s


def test_all_soft_priority_swaps_deviation_and_soft_in_the_log():
    from app.services.exams_algorithms import calculate_cost, format_cost_tuple, SOFT_WEIGHT_KEYS, AllPriorityCost
    s = _bd_schedule()
    profs = ['أ', 'ب', 'ج']
    dm = build_date_map([D1, D2])
    allp = calculate_cost(s, {'noFirstSlotFirstDay': ['أ'], 'softPriority': list(SOFT_WEIGHT_KEYS)}, profs, {}, dm)
    assert isinstance(allp, AllPriorityCost) and allp[4] == 10 and allp[3] == 0
    line = format_cost_tuple(allp)
    assert 'مقدَّمة' not in line and line.index('قيود مرنة: 10') < line.index('انحراف')
    # القيود المعطَّلة لا تُشترط: الباقي كله مقدَّم يكفي
    some = calculate_cost(s, {'softPriority': ['boundary'], 'softWeights': {k: 0 for k in SOFT_WEIGHT_KEYS if k != 'boundary'}},
                          profs, {}, dm)
    assert isinstance(some, AllPriorityCost)
    part = calculate_cost(s, {'softPriority': ['boundary']}, profs, {}, dm)
    assert not isinstance(part, AllPriorityCost) and 'مقدَّمة' in format_cost_tuple(part)


# ---------------- فحص ما قبل التوليد ----------------
def _days3():
    slot = lambda t: {'time': t, 'primary_levels': ['م'], 'reserve_levels': []}
    return {d: [slot('08:00'), slot('10:00'), slot('12:00')] for d in ('2027-01-03', '2027-01-04', '2027-01-05')}


def test_pre_check_boundary_certain_and_conditional():
    from app.services.exams_algorithms import pre_generation_check
    base = {'dutyPatterns': {'أ': 'consecutive_strict'}, 'noFirstSlotFirstDay': ['أ'], 'noLastSlotLastDay': ['أ'],
            'enableCustomTargets': True}
    six = pre_generation_check(dict(base, customTargetPatterns=[{'count': 3, 'large': 3, 'other': 3}]), _days3(), ['أ'])
    assert len(six) == 1 and six[0][0] == 'error' and 'فتبقى 2 مخالفة' in six[0][1]
    mixed = pre_generation_check(dict(base, customTargetPatterns=[{'count': 2, 'large': 2, 'other': 2},
                                                                  {'count': 1, 'large': 3, 'other': 2}]), _days3(), ['أ'])
    assert len(mixed) == 1 and mixed[0][0] == 'warn' and 'إن أُعطي 5 حراسات' in mixed[0][1]
    # نمط أوسع (3 أيام): لا ملاحظة
    wide = dict(base, dutyPatterns={'أ': 'flexible_3_days'}, customTargetPatterns=[{'count': 3, 'large': 3, 'other': 3}])
    assert pre_generation_check(wide, _days3(), ['أ']) == []


def test_pre_check_day_patterns_and_attendance():
    from app.services.exams_algorithms import pre_generation_check
    days = _days3()
    gone = {'unavailableDays': {'أ': ['2027-01-03', '2027-01-04']}}
    assert pre_generation_check(gone, days, ['أ'])[0][0] == 'error'   # مرن يومان ويوم واحد متاح
    apart = {'dutyPatterns': {'أ': 'consecutive_strict'}, 'unavailableDays': {'أ': ['2027-01-04']}}
    assert 'يومين متتاليين' in pre_generation_check(apart, days, ['أ'])[0][1]
    pinned = {'2027-01-03': {'08:00': [{'professor': 'ب'}]}, '2027-01-05': {'08:00': [{'professor': 'ب'}]}}
    att = pre_generation_check({'dutyPatterns': {'ب': 'consecutive_strict'}}, days, ['ب'], pinned)
    assert len(att) == 1 and att[0][0] == 'warn' and 'كفاءة الحضور' in att[0][1]
    assert pre_generation_check({'dutyPatterns': {'ب': 'flexible_2_days'}}, days, ['ب'], pinned) == []


def test_pre_check_route(app, hod):
    client, token, tid = hod
    r = client.get('/exams/api/pre-check').json
    assert r['success'] and r['items'] == [] and r['has_days'] is False
