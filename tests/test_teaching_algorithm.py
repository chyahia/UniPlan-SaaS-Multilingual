"""قيود خوارزمية الجداول الدراسية على بيانات مصغّرة: الترتيب، الأيام اليدوية، البدء والإنهاء، الإيقاف."""
import json

DAYS = ['الأحد', 'الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس']
SLOTS = [('08:00', '09:30'), ('09:40', '11:10'), ('11:20', '12:50'), ('13:00', '14:30'), ('14:40', '16:10')]


def build(app, tid, teachers, courses, conditions=None, rooms=(('ق1', 'صغيرة'), ('ق2', 'صغيرة'), ('ق3', 'صغيرة'))):
    """courses: [(الاسم، الأستاذ، [المستويات]، نوع القاعة، الطبيعة)]"""
    from app.database import db, Teacher, Room, Level, Course, Setting
    with app.app_context():
        ids = {}
        for n in teachers:
            t = Teacher(name=n, tenant_id=tid)
            db.session.add(t)
            db.session.flush()
            ids[n] = t.id
        for n, typ in rooms:
            db.session.add(Room(name=n, type=typ, tenant_id=tid))
        levels = {}
        for _n, _t, lv, _r, _k in courses:
            for x in lv:
                if x not in levels:
                    levels[x] = Level(name=x, tenant_id=tid)
                    db.session.add(levels[x])
        db.session.flush()
        for name, teacher, lv, rtype, nature in courses:
            c = Course(name=name, room_type=rtype, course_nature=nature, tenant_id=tid, teacher_id=ids.get(teacher))
            c.levels = [levels[x] for x in lv]
            db.session.add(c)
        struct = [{'name': d, 'slots': [{'start': a, 'end': b, 'constraints': []} for a, b in SLOTS]} for d in DAYS]
        db.session.add(Setting(key='schedule_structure', value=json.dumps(struct, ensure_ascii=False), tenant_id=tid))
        cond = conditions(ids) if conditions else {}
        db.session.add(Setting(key='schedule_conditions', value=json.dumps(cond, ensure_ascii=False), tenant_id=tid))
        db.session.commit()
    return ids


def run(app, tid, algorithms=('lns',), settings=None, stop_before=False):
    from app.routes.generation import background_generation_task, get_log_queue
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(stop_before)
        background_generation_task(tid, False, list(algorithms), settings or {'lns_iterations': '10'}, 'ar')
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    done = [l for l in logs if l.startswith('DONE')]
    assert done, '\n'.join(logs[-10:])
    return json.loads(done[-1][4:]), logs


def slots_of(result, teacher):
    return {(d, s) for grid in result['schedule'].values() for d, day in enumerate(grid)
            for s, slot in enumerate(day) for lec in slot if lec.get('teacher_name') == teacher}


def td(n_teachers=3, per_teacher=3):
    teachers = [f'أستاذ {i}' for i in range(1, n_teachers + 1)]
    courses = [(f'مادة {i}-{k} [أم] ف{k + 1}', t, ['ل1'], 'صغيرة', 'أعمال موجهة')
               for i, t in enumerate(teachers) for k in range(per_teacher)]
    return teachers, courses


# ---------------------------------------------------------------- وحدات

def test_difficulty_counts_only_real_manual_days():
    from app.services.algorithms import calculate_lecture_difficulty
    lec = {'teacher_name': 'أ', 'room_type': 'صغيرة'}
    # «assigned_days» أو غياب الأيام لا يجعل الأستاذ صاحب أيام يدوية
    assert calculate_lecture_difficulty(lec, [lec], {}, {'أ': {'assigned_days': {1}}}) < 1000
    assert calculate_lecture_difficulty(lec, [lec], {}, {'أ': {'allowed_days': {1}}}) >= 1000
    assert calculate_lecture_difficulty(lec, [lec], {}, {'أ'}) >= 1000


def _placement(lecture, day, slot, teacher_schedule, teacher_constraints, special):
    from app.services.algorithms import is_placement_valid
    sched = {'ل1': [[[] for _ in SLOTS] for _ in DAYS]}
    rooms = [{'name': 'ق1', 'type': 'صغيرة'}]
    rules = [[[] for _ in SLOTS] for _ in DAYS]
    ok, _r = is_placement_valid(lecture, day, slot, sched, teacher_schedule, {}, teacher_constraints, special,
                                {}, rules, set(), rooms, [], {d: i for i, d in enumerate(DAYS)}, {}, {}, 'none')
    return ok


LEC = {'id': 1, 'name': 'م [أم] ف1', 'teacher_name': 'أ', 'levels': ['ل1'], 'room_type': 'صغيرة', 'course_nature': 'أعمال موجهة'}


def test_manual_days_respected_with_s2_e4():
    tc = {'أ': {'allowed_days': {3, 4}}}
    sp = {'أ': {'always_s2_to_s4': True}}
    assert not _placement(LEC, 0, 1, {}, tc, sp)     # الأحد غير مسموح
    assert _placement(LEC, 3, 1, {}, tc, sp)


def test_start_constraint_uses_the_actual_first_working_day():
    tc = {'أ': {'allowed_days': {0, 1, 2}}}
    sp = {'أ': {'start_d1_s3': True}}
    # يعمل الثلاثاء فقط حتى الآن: الإثنين سيصبح أول يوم عمل فلا يبدأ قبل ح3
    assert not _placement(LEC, 1, 0, {'أ': {(2, 2)}}, tc, sp)
    assert _placement(LEC, 1, 2, {'أ': {(2, 2)}}, tc, sp)
    # يوم بعد أول يوم عمل: لا قيد بدء
    assert _placement(LEC, 2, 0, {'أ': {(1, 2)}}, tc, sp)


# ---------------------------------------------------------------- المحرك كاملاً

def test_greedy_receives_hardest_lectures_first(app, make_tenant, monkeypatch):
    tid = make_tenant()
    teachers, courses = td()
    build(app, tid, teachers, courses,
          lambda ids: {'teacher_rules': {str(ids['أستاذ 3']): {'days': ['الأربعاء'], 'limits': [], 'rule': 'unspecified'}}})
    import app.routes.generation as G
    seen = {}
    orig = G.run_greedy_search_for_best_result
    def spy(**kw):
        seen['first'] = kw['lectures_sorted'][0]['teacher_name']
        return orig(**kw)
    monkeypatch.setattr(G, 'run_greedy_search_for_best_result', spy)
    run(app, tid)
    assert seen['first'] == 'أستاذ 3'


def test_manual_days_in_full_run(app, make_tenant):
    tid = make_tenant()
    teachers, courses = td()
    build(app, tid, teachers, courses,
          lambda ids: {'teacher_rules': {str(ids['أستاذ 1']): {'days': ['الأربعاء', 'الخميس'], 'limits': ['always_s2_e4'], 'rule': 'unspecified'}}})
    res, _ = run(app, tid)
    got = slots_of(res, 'أستاذ 1')
    assert got and all(d in (3, 4) and 1 <= s <= 3 for d, s in got)


def test_group2_means_two_consecutive_days(app, make_tenant):
    tid = make_tenant()
    teachers, courses = td(per_teacher=4)
    build(app, tid, teachers, courses,
          lambda ids: {'teacher_rules': {str(i): {'days': [], 'limits': [], 'rule': 'group2'} for i in ids.values()},
                       'global': {'max_slots': '2'}})
    res, _ = run(app, tid, settings={'lns_iterations': '40'})
    for t in teachers:
        days = sorted({d for d, s in slots_of(res, t)})
        assert len(days) <= 2 and (len(days) < 2 or days[1] - days[0] == 1), (t, days)


def test_unplaced_lecture_is_reported_as_missing(app, make_tenant):
    tid = make_tenant()
    # 5 حصص لأستاذ مسموح له يوم واحد من ح2 إلى ح4 (3 حصص): حصتان ناقصتان
    teachers = ['أستاذ 1']
    courses = [(f'مادة {k} [أم] ف{k + 1}', 'أستاذ 1', ['ل1'], 'صغيرة', 'أعمال موجهة') for k in range(5)]
    build(app, tid, teachers, courses,
          lambda ids: {'teacher_rules': {str(ids['أستاذ 1']): {'days': ['الأحد'], 'limits': ['always_s2_e4'], 'rule': 'unspecified'}}})
    res, logs = run(app, tid)
    missing = [f for f in res['final_failures'] if f.get('penalty', 0) >= 1000]
    assert len(missing) == 2
    assert any('غير المجدولة' in l for l in logs)


def test_stop_shows_the_best_solution(app, make_tenant, monkeypatch):
    tid = make_tenant()
    teachers, courses = td()
    build(app, tid, teachers, courses)
    import app.routes.generation as G
    from app.services.algorithms import StopByUserException
    def fake_lns(*a, **kw):
        best = kw['initial_solution']
        kw['progress_channel']['best_solution_so_far'] = best
        raise StopByUserException()
    monkeypatch.setattr(G, 'run_large_neighborhood_search', fake_lns)
    res, logs = run(app, tid)
    assert sum(len(slots_of(res, t)) for t in teachers) == len(courses)
    assert any('أفضل حل' in l for l in logs)


def test_stop_before_search_still_returns_the_initial_schedule(app, make_tenant):
    tid = make_tenant()
    teachers, courses = td()
    build(app, tid, teachers, courses)
    res, _ = run(app, tid, stop_before=True)
    assert sum(len(slots_of(res, t)) for t in teachers) == len(courses)


def test_consecutive_halls_all_blocks_two_different_amphis():
    from app.services.algorithms import calculate_schedule_cost
    a = {'id': 1, 'name': 'م1 [مح]', 'teacher_name': 'أ', 'room': 'مدرج أ', 'room_type': 'كبيرة', 'course_nature': 'محاضرة', 'levels': ['ل1']}
    b = {'id': 2, 'name': 'م2 [مح]', 'teacher_name': 'ب', 'room': 'مدرج ب', 'room_type': 'كبيرة', 'course_nature': 'محاضرة', 'levels': ['ل1']}
    grid = [[[] for _ in SLOTS] for _ in DAYS]
    grid[0][0], grid[0][1] = [a], [b]
    def cost(rule):
        errs = calculate_schedule_cost({'ل1': grid}, DAYS, [f'{x}-{y}' for x, y in SLOTS], [], [], ['ل1'], {}, {}, {}, 'allowed',
                                       {'__all_lectures__': [dict(a, levels=['ل1']), dict(b, levels=['ل1'])]}, set(), [], [],
                                       {d: i for i, d in enumerate(DAYS)}, [[[] for _ in SLOTS] for _ in DAYS], {}, {}, {},
                                       {'consecutive_halls': 'hard'}, consecutive_large_hall_rule=rule)
        return [e for e in errs if 'توالٍ' in e['reason']]
    assert cost('all')            # مدرجان مختلفان متتاليان: ممنوع مع «جميع المدرجات»
    assert not cost('مدرج أ')     # المنع الخاص بمدرج واحد لا يشمل الانتقال إلى مدرج آخر
    assert not cost('none')
