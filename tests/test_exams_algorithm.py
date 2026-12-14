"""خوارزمية الحراسة: حدود الحراسات، الإيقاف، الفترات الأساسية، المخطط اليدوي."""
import copy
import json

from test_engines import exams_tenant  # noqa: F401 (fixture)


def _run(app, tid, algorithms, params, stop_before=False):
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(stop_before)
        background_exam_generation_task(tid, algorithms, params, 'ar')
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    done = [l for l in logs if l.startswith('DONE:')]
    assert done, '\n'.join(logs[-8:])
    return json.loads(done[-1][5:]), logs


def _set(app, tid, **kw):
    from app.database import db, ExamSetting
    with app.app_context():
        row = ExamSetting.query.filter_by(key='main_settings', tenant_id=tid).first()
        ms = json.loads(row.value)
        ms.update(kw)
        row.value = json.dumps(ms)
        db.session.commit()


def test_parse_limit():
    from app.services.exams_algorithms import _parse_limit
    inf = float('inf')
    assert _parse_limit('0', '0') == inf and _parse_limit(0, '2') == inf
    assert _parse_limit('', '2') == 2 and _parse_limit(None, '0') == inf
    assert _parse_limit('5', '0') == 5 and _parse_limit(inf, '2') == inf and _parse_limit('abc', '2') == inf


def test_vns_with_unlimited_shifts_does_not_crash(app, exams_tenant):
    tid, _data = exams_tenant
    _set(app, tid, maxShifts='0', maxLargeHallShifts='0')
    res, _logs = _run(app, tid, ['vns'], {'vnsIter': '15', 'vnsK': '5'})
    assert res['success'], res


def test_stop_returns_a_complete_schedule(app, exams_tenant):
    tid, data = exams_tenant
    res, logs = _run(app, tid, ['unified'], {'unifiedIter': '50'}, stop_before=True)
    assert res['success'], res
    exams = [e for d in res['schedule'].values() for s in d.values() for e in s]
    assert exams and all(e.get('guards') for e in exams)
    assert any('أفضل حل' in l for l in logs)


def test_primary_slots_at_different_times_are_all_used():
    from app.services.exams_algorithms import _run_initial_subject_placement
    settings = {'examSchedule': {
        '2027-01-10': [{'time': '09:00-10:30', 'primary_levels': ['ل1'], 'reserve_levels': []}],
        '2027-01-11': [{'time': '11:00-12:30', 'primary_levels': ['ل1'], 'reserve_levels': []}],
    }, 'levelHallAssignments': {'ل1': ['ق1']}}
    subjects = [{'name': 'م1', 'levels': ['ل1']}, {'name': 'م2', 'levels': ['ل1']}]
    sched, _g = _run_initial_subject_placement(settings, subjects, ['ل1'], {}, [{'name': 'ق1', 'type': 'صغيرة'}])
    placed = sorted((d, t) for d, slots in sched.items() for t, exs in slots.items() for _e in exs)
    assert placed == [('2027-01-10', '09:00-10:30'), ('2027-01-11', '11:00-12:30')]


def _swap_scenario(pinned):
    """كل صاحب مادة غائب يوم امتحان مادته: المحرك الشامل يميل إلى تبديل المواد بين الأيام."""
    import queue
    import random
    from app.services.exams_algorithms import run_unified_lns_optimizer, _run_initial_subject_placement
    random.seed(7)
    days = ['2027-01-10', '2027-01-11', '2027-01-12']
    settings = {'examSchedule': {d: [{'time': '09:00-10:30', 'primary_levels': ['ل1'], 'reserve_levels': []}] for d in days},
                'levelHallAssignments': {'ل1': ['ق1']}, 'guardsSmallHall': 2, 'maxShifts': '0',
                'dutyPatterns': {}, 'lnsUnifiedIterations': 200, 'pinnedSubjects': pinned}
    owners = {('م1', ('ل1',)): 'أ', ('م2', ('ل1',)): 'ب', ('م3', ('ل1',)): 'ج'}
    subjects = [{'name': n, 'levels': ['ل1']} for n in ('م1', 'م2', 'م3')]
    sched, _g = _run_initial_subject_placement(settings, subjects, ['ل1'], owners, [{'name': 'ق1', 'type': 'صغيرة'}])
    before = {e['subject']: d for d, s in sched.items() for t, exs in s.items() for e in exs}
    settings['unavailableDays'] = {'أ': [before['م1']], 'ب': [before['م2']], 'ج': [before['م3']]}
    best, _ok = run_unified_lns_optimizer(copy.deepcopy(sched), settings, ['أ', 'ب', 'ج', 'د', 'هـ'], {}, {},
                                          {d: i for i, d in enumerate(days)}, [], queue.Queue(), ['ل1'])
    after = {e['subject']: d for d, s in best.items() for t, exs in s.items() for e in exs}
    return before, after


def test_unified_keeps_a_pinned_subject_plan():
    before, after = _swap_scenario(pinned=False)
    assert after != before          # بلا تثبيت: يبدّل المحرك المواد
    before, after = _swap_scenario(pinned=True)
    assert after == before          # مع التثبيت: المخطط اليدوي كما هو


def _report(days_of_prof, pattern):
    from app.services.exams_algorithms import generate_violation_report
    all_days = ['2027-01-10', '2027-01-11', '2027-01-12', '2027-01-13']
    sched = {d: {'09:00-10:30': [{'subject': f'م{i}', 'professor': 'غير محدد', 'halls': [{'name': 'ق', 'type': 'صغيرة'}],
                                  'guards': ['أ'] if d in days_of_prof else ['ب']}]} for i, d in enumerate(all_days)}
    rep = generate_violation_report(sched, {'dutyPatterns': {'أ': pattern}, 'maxShifts': '0'}, ['أ', 'ب'])
    return [e for e in rep['strict'] if '[أ]' in e]


def test_duty_patterns_meaning():
    d = ['2027-01-10', '2027-01-11', '2027-01-12', '2027-01-13']
    # «مرن (يومان)»: يومان بالضبط، متتاليان أو منفصلان
    assert _report([d[0]], 'flexible_2_days')
    assert not _report([d[0], d[2]], 'flexible_2_days') and not _report([d[0], d[1]], 'flexible_2_days')
    assert _report(d[:3], 'flexible_2_days')
    # «مرن (2 أو 3 أيام)»: يومان أو ثلاثة، ولا يُقبل اليوم الواحد
    assert _report([d[0]], 'flexible_3_days')
    assert not _report([d[0], d[3]], 'flexible_3_days') and not _report(d[:3], 'flexible_3_days')
    assert _report(d, 'flexible_3_days')
    # «يومان متتاليان (إلزامي)»
    assert _report([d[0], d[2]], 'consecutive_strict') and not _report([d[1], d[2]], 'consecutive_strict')


def test_pinned_swap_checkbox(app, exams_tenant, monkeypatch):
    """خانة «السماح بتبديل أيام المواد المثبّتة» تُلغي التثبيت عند المحرك الشامل."""
    tid, _data = exams_tenant
    from app.database import db, ExamSetting
    with app.app_context():
        db.session.add(ExamSetting(key='pinned_subject_schedule', value='{}', tenant_id=tid))
        db.session.commit()
    import app.routes.exams_routes.exams_generation as G
    seen = []
    def fake_unified(schedule, settings, *a, **kw):
        seen.append(settings.get('pinnedSubjects'))
        return schedule, True
    monkeypatch.setattr(G, 'run_unified_lns_optimizer', fake_unified)
    _run(app, tid, ['unified'], {'unifiedIter': '5'})
    _run(app, tid, ['unified'], {'unifiedIter': '5', 'allowPinnedSwap': True})
    assert seen == [True, False]


# ---------------------------------------------------------------- صقل VNS (موازنة الأعباء)

def _swap_schedule():
    exams = []
    for i in range(4):
        exams.append({'uuid': f'e{i}', 'date': f'2027-06-0{i + 1}', 'time': '08:00', 'professor': 'المالك',
                      'halls': [{'name': 'ق1', 'type': 'صغيرة'}], 'guards': ['أ']})
    return {e['date']: {'08:00': [e]} for e in exams}


def test_post_processing_moves_duties_to_a_professor_without_any():
    from app.services.exams_algorithms import run_post_processing_swaps
    from collections import defaultdict
    sched = _swap_schedule()
    date_map = {d: i for i, d in enumerate(sorted(sched))}
    settings = {'dutyPatterns': {'أ': 'unlimited', 'ب': 'unlimited'}, 'maxShifts': '0', 'maxLargeHallShifts': '0'}
    out, _a, workload, _l = run_post_processing_swaps(sched, defaultdict(list), defaultdict(float), defaultdict(int),
                                                       settings, ['أ', 'ب'], date_map, 10)
    guards = [g for d in out.values() for s in d.values() for e in s for g in e['guards']]
    # كان «ب» يُستبعد لأنه بلا حراسات، فتبقى الأربع عند «أ»
    assert guards.count('أ') == 2 and guards.count('ب') == 2


def test_post_processing_leaves_custom_targets_alone():
    from app.services.exams_algorithms import run_post_processing_swaps
    from collections import defaultdict
    sched = _swap_schedule()
    date_map = {d: i for i, d in enumerate(sorted(sched))}
    settings = {'dutyPatterns': {'أ': 'unlimited', 'ب': 'unlimited'}, 'maxShifts': '0', 'maxLargeHallShifts': '0',
                'enableCustomTargets': True, 'customTargetPatterns': [{'large': 0, 'other': 4, 'count': 1}]}
    out, *_ = run_post_processing_swaps(sched, defaultdict(list), defaultdict(float), defaultdict(int),
                                        settings, ['أ', 'ب'], date_map, 10)
    assert all(e['guards'] == ['أ'] for d in out.values() for s in d.values() for e in s)


# ---------------------------------------------------------------- المخطط اليدوي بعد تغيير أوقات الفترات

def test_align_pinned_times_by_period_order():
    from app.routes.exams_routes.exams_generation import align_pinned_times
    pinned = {'2027-01-03': {'09:00-10:30': [{'time': '09:00-10:30', 'subject': 'أ'}],
                             '13:00-14:30': [{'time': '13:00-14:30', 'subject': 'ج'}],
                             '11:00-12:30': [{'time': '11:00-12:30', 'subject': 'ب'}]}}
    sched = {'2027-01-03': [{'time': t} for t in ['08:30-10:00', '10:15-11:45', '13:45-15:15']]}
    out = align_pinned_times(pinned, sched)
    got = {e['subject']: (t, e['time']) for t, exams in out['2027-01-03'].items() for e in exams}
    assert got == {'أ': ('08:30-10:00',) * 2, 'ب': ('10:15-11:45',) * 2, 'ج': ('13:45-15:15',) * 2}


def test_generation_with_pinned_plan_uses_the_new_period_times(app, exams_tenant):
    from app.database import db, ExamSetting
    tid = exams_tenant[0]
    res, _logs = _run(app, tid, ['lns'], {'lnsIter': '5', 'lnsDestroy': '20'})
    plan = {d: {t: [{k: v for k, v in e.items() if k != 'guards'} for e in exams] for t, exams in slots.items()}
            for d, slots in res['schedule'].items()}
    with app.app_context():
        row = ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first()
        sched = json.loads(row.value)
        shift = {}
        for slots in sched.values():
            for s in slots:
                a, b = s['time'].split('-')
                new = f"{int(a[:2]) - 1:02d}{a[2:]}-{int(b[:2]) - 1:02d}{b[2:]}"   # ساعة أبكر
                shift[s['time']] = new
                s['time'] = new
        row.value = json.dumps(sched)
        db.session.add(ExamSetting(key='pinned_subject_schedule', tenant_id=tid, value=json.dumps(plan)))
        db.session.commit()
    res2, _logs = _run(app, tid, ['lns'], {'lnsIter': '5', 'lnsDestroy': '20'})
    assert res2['success'], res2
    new_times = set(shift.values())
    for slots in res2['schedule'].values():
        for t, exams in slots.items():
            assert t in new_times
            assert all(e['time'] == t for e in exams)
