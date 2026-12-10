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
