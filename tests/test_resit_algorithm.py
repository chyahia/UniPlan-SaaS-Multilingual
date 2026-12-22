"""خوارزمية الاستدراكي على بيانات مصغّرة: احترام القيود في الاستراتيجيتين."""
import pytest

DAYS = ['d1', 'd2', 'd3', 'd4']
TIMES = ['08:00', '10:00', '13:00']
LEVELS = ['L1', 'L2', 'L3']
TEACHERS = [f'T{i}' for i in range(6)]


def _db(constraints, extra_teacher_subject=None):
    sched = {d: [{'time': t, 'primary_levels': LEVELS if t != '13:00' else [],
                  'reserve_levels': LEVELS if t == '13:00' else []} for t in TIMES] for d in DAYS}
    subjects, ts, k = [], {}, 0
    for lvl in LEVELS:
        for j in range(5):
            name = f'S{lvl}{j}'
            subjects.append({'name': name, 'level': lvl})
            ts.setdefault(TEACHERS[k % 6], []).append(f'{name} ({lvl})')
            k += 1
    if extra_teacher_subject:
        ts.setdefault(extra_teacher_subject, []).append(f"{subjects[0]['name']} ({subjects[0]['level']})")
    return {'schedule': sched, 'levels': LEVELS, 'teachers': TEACHERS, 'subjects': subjects,
            'teacher_subjects': ts, 'level_rooms': {l: ['R' + l] for l in LEVELS}, 'constraints': constraints}


@pytest.mark.parametrize('teacher_focused', [False, True], ids=['students', 'teachers'])
@pytest.mark.parametrize('constraints', [
    {'incompatible_levels': [['L1', 'L2']]},
    {'conflict_pairs': [['T0', 'T1']]},
    {'no_first_slot_teachers': ['T0', 'T2']},
    {'carpool_pairs': [['T0', 'T3']]},
    {'prioritized_teachers': {'T0': 'consecutive', 'T1': 'separated'}},
], ids=['incompatible', 'conflict', 'no_first', 'carpool', 'priority'])
def test_constraints_met_when_feasible(constraints, teacher_focused):
    from app.resit_solver import run_distribution
    dist, violations = run_distribution(_db(constraints), duration=1, destruction_rate=25, is_teacher_focused=teacher_focused)
    placed = sum(len(levels) for times in dist.values() for levels in times.values())
    assert placed == 15 and violations == []


def test_subject_of_a_teacher_missing_from_the_list_does_not_crash():
    from app.resit_solver import run_distribution
    # «T0» أُسندت إليه المادة الأولى لكنه غير موجود في قائمة الأساتذة
    db = _db({})
    db['teachers'] = TEACHERS[1:]
    dist, _v = run_distribution(db, duration=1, destruction_rate=25, is_teacher_focused=True)
    assert sum(len(l) for t in dist.values() for l in t.values()) == 15


def _merged_db():
    """مستوى مدمج «L1 + L2» له مادة، ولا قيد تعارض مسجَّل بينه وبين مكوّنيه."""
    db = _db({})
    merged = 'L1 + L2'
    db['levels'] = LEVELS + [merged]
    for slots in db['schedule'].values():
        for slot in slots:
            key = 'primary_levels' if slot['time'] != '13:00' else 'reserve_levels'
            slot[key] = slot[key] + [merged]
    db['subjects'].append({'name': 'SM', 'level': merged})
    db['level_rooms'][merged] = ['RM']
    return db


@pytest.mark.parametrize('teacher_focused', [False, True], ids=['students', 'teachers'])
def test_merged_level_never_meets_its_components(teacher_focused):
    from app.resit_solver import run_distribution, effective_incompatibles
    db = _merged_db()
    assert sorted(map(sorted, effective_incompatibles(db))) == [['L1', 'L1 + L2'], ['L1 + L2', 'L2']]
    dist, violations = run_distribution(db, duration=1, destruction_rate=25, is_teacher_focused=teacher_focused)
    assert violations == []
    for times in dist.values():
        for levels in times.values():
            if 'L1 + L2' in levels:
                assert 'L1' not in levels and 'L2' not in levels


def test_level_without_periods_is_reported_clearly():
    from app.resit_solver import run_distribution, levels_without_slots
    db = _db({})
    db['levels'] = LEVELS + ['L4']
    db['subjects'].append({'name': 'S40', 'level': 'L4'})
    assert levels_without_slots(db) == ['L4']
    dist, violations = run_distribution(db, duration=1, destruction_rate=25)
    assert len(violations) == 1 and 'S40' in violations[0] and 'لم تُحدَّد لمستواها' in violations[0]


def test_merged_room_is_the_largest():
    from app.resit_solver import optimize_unified_rooms
    dist = {'d1': {'08:00': {'L1': {'subject': 'a', 'subject_teachers': ['T0'], 'rooms': {'ق1': ['T0']}},
                             'L2': {'subject': 'b', 'subject_teachers': ['T0'], 'rooms': {'مدرج': ['T0']}}}}}
    out = optimize_unified_rooms(dist, {'rooms': {'ق1': 'صغيرة', 'مدرج': 'كبيرة'}})
    assert out['d1']['08:00']['L1']['rooms'] == {'مدرج': ['T0']} == out['d1']['08:00']['L2']['rooms']


# ---------------- أيام غياب الأستاذ (قيد صارم) ----------------
@pytest.mark.parametrize('teacher_focused', [False, True], ids=['students', 'teachers'])
def test_absent_teacher_subjects_avoid_their_days(teacher_focused):
    from app.resit_solver import run_distribution
    db = _db({'teacher_absences': {'T0': ['d1', 'd2'], 'T1': ['d4']}})
    dist, violations = run_distribution(db, duration=1, destruction_rate=25, is_teacher_focused=teacher_focused)
    placed = [(day, t) for day, times in dist.items() for levels in times.values()
              for data in levels.values() for t in data.get('subject_teachers', [])]
    assert len(placed) == 15 and violations == []
    assert not any(t == 'T0' and day in ('d1', 'd2') for day, t in placed)
    assert not any(t == 'T1' and day == 'd4' for day, t in placed)


def test_absence_on_all_days_is_reported_and_validated():
    from app.resit_solver import run_distribution, absence_blocked_subjects, validate_schedule, teacher_absences
    db = _db({'teacher_absences': {'T0': DAYS, 'T5': ['old-day']}})
    assert teacher_absences(db) == {'T0': set(DAYS)}   # يوم محذوف من الأيام لا يُحسب
    blocked = absence_blocked_subjects(db)
    assert {t for _n, _l, t in blocked} == {'T0'} and len(blocked) == 3
    dist, violations = run_distribution(db, duration=1, destruction_rate=25)
    assert sum('أيام غياب أستاذها' in v for v in violations) == 3
    # جدول يضع مادة أستاذ في يوم غيابه (مستورد مثلاً): خطأ صارم
    bad = {'d1': {'08:00': {'L1': {'subject': 'x', 'subject_teachers': ['T1'], 'rooms': {'R': ['T1']}}}}}
    v = validate_schedule(_db({'teacher_absences': {'T1': ['d1']}}), bad)
    assert len(v) == 1 and v[0].startswith('❌') and 'غياب الأستاذ' in v[0]
