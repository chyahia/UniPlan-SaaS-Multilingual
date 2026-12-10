"""أداة الضغط والدومينو: لا تفقد محاضرة، لا تزيد الأخطاء الصارمة، والضغط لا يفتح فجوات."""
import copy
import json

import pytest

from test_engines import teaching_tenant  # noqa: F401 (fixture)
from test_teaching_excel_roundtrip import _generate


def _fitness(app, tid, schedule):
    from app.services.teaching_context import load_teaching_context
    from app.services.algorithms import calculate_fitness
    with app.app_context():
        c = load_teaching_context(tid)
    fit, errors = calculate_fitness(
        schedule, c['all_lectures'], c['days'], c['slots'], c['teachers'], c['rooms_data'], c['levels'],
        c['identifiers_by_level'], c['special_constraints'], c['teacher_constraints'], c['distribution_rule_type'],
        c['lectures_by_teacher_map'], c['globally_unavailable_slots'], c['saturday_teachers'], c['teacher_pairs'],
        c['day_to_idx'], c['rules_grid'], c['last_slot_restrictions'], c['level_specific_large_rooms'],
        c['specific_small_room_assignments'], c['constraint_severities'], max_sessions_per_day=c['max_sessions_per_day'],
        consecutive_large_hall_rule=c['consecutive_large_hall_rule'], non_sharing_teacher_pairs=c['non_sharing_teacher_pairs'])
    return fit, errors


def _ids(schedule):
    return sorted((lvl, lec['id']) for lvl, g in schedule.items() for d in g for s in d for lec in s)


def _refine(app, tid, schedule, level, avoid_gaps=False):
    from app.routes.generation import background_refinement_task, get_log_queue
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(False)
        background_refinement_task(tid, copy.deepcopy(schedule), level, [], 4, 'ar', avoid_gaps)
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    return json.loads([l for l in logs if l.startswith('DONE')][-1][4:])


def test_context_carries_the_restricted_day(app, hod):
    from app.database import db, Setting
    from app.services.teaching_context import load_teaching_context
    _c, _t, tid = hod
    with app.app_context():
        db.session.add(Setting(key='schedule_conditions', tenant_id=tid,
                               value=json.dumps({'weights': {'restricted_day': 'الخميس', 'saturday': 'strict'},
                                                 'global': {'global_exclusive_rooms': True}})))
        db.session.commit()
        ctx = load_teaching_context(tid)
    assert ctx['teacher_constraints']['__GLOBAL__'] == {'restricted_day': 'الخميس', 'weight': 'strict'}
    assert ctx['constraint_severities']['saturday_work'] == 'hard'
    assert ctx['specific_small_room_assignments']['__GLOBAL_EXCLUSIVE__'] is True


@pytest.mark.parametrize('level,avoid_gaps,no_new_gaps', [
    ('simple_restricted', False, False),   # البسيط: يقدّم الحصة الأخيرة ولو فتح فجوة (كما صُمّم)
    ('simple', False, False),
    ('balanced', False, False),            # المتوازن دون خانة الفجوات: كل تبكير لا يزيد الأخطاء
    ('balanced', True, True),              # المتوازن مع «مراعاة الفجوات»
    ('deep', False, True),                 # العميق: الصباح دون فجوات جديدة
])
def test_compaction_keeps_lectures_and_constraints(app, hod, teaching_tenant, level, avoid_gaps, no_new_gaps):
    from app.services.algorithms import _teacher_gaps_and_lateness
    _c, _t, tid = hod
    before = _generate(app, tid)['schedule']
    out = _refine(app, tid, before, level, avoid_gaps)
    after = out['schedule']
    assert _ids(after) == _ids(before)
    fb, _e = _fitness(app, tid, before)
    fa, errors_after = _fitness(app, tid, after)
    assert fa[:2] >= fb[:2]                                   # لا نقص ولا أخطاء صارمة جديدة
    if no_new_gaps:
        assert _teacher_gaps_and_lateness(after)[0] <= _teacher_gaps_and_lateness(before)[0]
    assert _teacher_gaps_and_lateness(after)[1] <= _teacher_gaps_and_lateness(before)[1]   # الحصص أبكر لا أبطأ
    assert len(out['final_failures']) == len(errors_after)    # التقرير يعكس الأخطاء الباقية فعلاً


def test_deep_balance_evens_out_daily_load(app, hod, teaching_tenant):
    from collections import defaultdict
    _c, _t, tid = hod
    before = _generate(app, tid)['schedule']
    after = _refine(app, tid, before, 'deep_balance')['schedule']

    def imbalance(s):
        per = defaultdict(set)
        for g in s.values():
            for d, day in enumerate(g):
                for sl, lecs in enumerate(day):
                    for l in lecs:
                        per[(l['teacher_name'], d)].add(sl)
        counts = defaultdict(list)
        for (t, d), v in per.items():
            counts[t].append(len(v))
        return sum(max(c) - min(c) for c in counts.values())
    assert _ids(after) == _ids(before)
    assert imbalance(after) <= imbalance(before)


def test_domino_keeps_start_and_end_limits(app, hod, teaching_tenant):
    """التشتيت لا يُخرج أستاذ الدومينو عن قيود البدء والإنهاء ولا عن أيامه المحددة."""
    from app.database import db, Setting, Teacher
    from app.services.domino_algorithm import background_activate_domino_task, background_compress_domino_task, get_log_queue
    _c, _t, tid = hod
    with app.app_context():
        row = Setting.query.filter_by(key='schedule_conditions', tenant_id=tid).first()
        cond = json.loads(row.value)
        ids = [t.id for t in Teacher.query.filter_by(tenant_id=tid).order_by(Teacher.id).limit(8).all()]
        cond['domino_teachers'] = ids
        row.value = json.dumps(cond)
        db.session.commit()
    sched = _generate(app, tid)['schedule']
    _f, errs0 = _fitness(app, tid, sched)

    def last(fn, s):
        fn(app, tid, copy.deepcopy(s))
        with app.app_context():
            logs = [l for l in get_log_queue(tid).get_logs(0) if isinstance(l, str)]
        return json.loads([l for l in logs if l.startswith('DONE')][-1][4:])['schedule']

    out = last(background_compress_domino_task, last(background_activate_domino_task, sched))
    assert _ids(out) == _ids(sched)
    _f, errs = _fitness(app, tid, out)
    limit_errors = lambda es: {(e['reason'], e.get('teacher_name')) for es_ in [es] for e in es_
                               if 'البدء' in e.get('course_name', '') or 'الإنهاء' in e.get('course_name', '')
                               or 'الأيام اليدوية' in e.get('course_name', '')}
    assert limit_errors(errs) <= limit_errors(errs0)
