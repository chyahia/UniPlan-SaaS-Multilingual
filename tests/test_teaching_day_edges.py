"""قيد «فترات اليوم»: منع أول/آخر فترة أو فترتين أو 3 فترات من كل يوم، بعدد فترات اليوم نفسه."""

STRUCT = [{'name': 'ح', 'slots': [{}] * 5}, {'name': 'ن', 'slots': [{}] * 4}, {'name': 'ث', 'slots': [{}] * 2}]


def test_blocked_slots_follow_each_day_length():
    from app.services.teaching_context import day_edge_blocked_slots
    last2 = day_edge_blocked_slots(STRUCT, None, '2')
    assert last2 == {(0, 3), (0, 4), (1, 2), (1, 3), (2, 0), (2, 1)}
    first1_last1 = day_edge_blocked_slots(STRUCT, '1', '1')
    assert first1_last1 == {(0, 0), (0, 4), (1, 0), (1, 3), (2, 0), (2, 1)}
    first3 = day_edge_blocked_slots(STRUCT, '3', 'none')
    assert (0, 2) in first3 and (0, 3) not in first3 and (2, 1) in first3   # يوم من فترتين: يُمنع كله
    assert day_edge_blocked_slots(STRUCT, 'none', None) == frozenset()
    assert day_edge_blocked_slots(STRUCT, '7', 'x') == frozenset()


def test_penalty_and_failures_use_the_blocked_slots():
    from app.services.algorithms import _make_repair_penalty, validate_teacher_constraints_in_solution, edge_blocked
    from app.services.teaching_context import day_edge_blocked_slots
    blocked = day_edge_blocked_slots(STRUCT, '3', None)        # يدرّس في آخر فترتين فقط
    sev = {'last_slot': 'medium', 'max_sessions': 'disabled', 'distribution': 'disabled', 'non_sharing_days': 'disabled',
           'teacher_pairs': 'disabled', 'saturday_work': 'disabled'}
    ts = {'أ': {(1, 3)}}
    pen = _make_repair_penalty({}, {}, 'allowed', [], [], {'أ': blocked}, None, 5, sev, set(), {}, ts)
    assert pen('أ', 0, 4) == 0 and pen('أ', 0, 2) == 10 and pen('أ', 1, 2) == 10 and pen('أ', 1, 3) == 0
    fails = validate_teacher_constraints_in_solution({'أ': {(0, 1), (0, 4), (1, 0)}}, {}, {}, {'أ': []}, 'allowed', [],
                                                     [], {}, {'أ': blocked}, 5, sev)
    edge = [f for f in fails if f['course_name'] == 'قيد فترات اليوم']
    assert len(edge) == 1 and '(2 مرة)' in edge[0]['reason']
    # الصيغة القديمة ما زالت تُفهم: آخر فترتين من كل يوم بترقيم الأسبوع
    assert (3, 4) in edge_blocked('last_2', 5) and (3, 2) not in edge_blocked('last_2', 5)


def test_context_and_pre_check(app, hod):
    import json
    from app.database import db, Setting, Teacher
    from app.services.teaching_context import load_teaching_context, teaching_pre_check
    client, token, tid = hod
    with app.app_context():
        t = Teacher(name='أ', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        struct = [{'name': d, 'slots': [{'start': '08:00', 'end': '09:30'}] * n} for d, n in (('الأحد', 5), ('الإثنين', 5))]
        db.session.add(Setting(key='schedule_structure', value=json.dumps(struct), tenant_id=tid))
        cond = {'special_teachers': {str(t.id): {'prevent_first': '3', 'prevent_last': 'none'}},
                'weights': {'last_slot': 'strict'}}
        db.session.add(Setting(key='schedule_conditions', value=json.dumps(cond), tenant_id=tid))
        db.session.commit()
        ctx = load_teaching_context(tid)
        assert ctx['last_slot_restrictions']['أ'] == {(0, 3), (0, 4), (1, 3), (1, 4)} ^ {(d, s) for d in (0, 1) for s in range(5)}
        # 5 حصص ولا يبقى له إلا 4 فترات (فترتان في كل يوم)
        ctx['lectures_by_teacher_map']['أ'] = [{'id': i} for i in range(5)]
        out = teaching_pre_check(ctx, lambda s: s)
        assert out and out[0][0] == 'error' and 'المسموحة 4 فقط' in out[0][1]


def test_pre_check_warns_when_soft_edges_cannot_hold_the_lectures():
    from app.services.teaching_context import teaching_pre_check, day_edge_blocked_slots
    struct = [{'name': d, 'slots': [{}] * 5} for d in ('ح', 'ن')]
    ctx = {'days': ['ح', 'ن'], 'slots': ['1', '2', '3', '4', '5'], 'day_to_idx': {'ح': 0, 'ن': 1},
           'globally_unavailable_slots': set(), 'max_sessions_per_day': None,
           'constraint_severities': {'restricted_day': 'السبت', 'saturday_work': 'medium', 'distribution': 'medium',
                                     'max_sessions': 'medium', 'last_slot': 'medium'},
           'teachers': [{'id': 1, 'name': 'أ'}], 'lectures_by_teacher_map': {'أ': [{'id': i} for i in range(5)]},
           'teacher_constraints': {}, 'special_constraints': {}, 'saturday_teachers': [],
           'distribution_rule_type': 'allowed', 'rooms_data': [], 'all_lectures': [],
           'last_slot_restrictions': {'أ': day_edge_blocked_slots(struct, None, '3')}}
    out = teaching_pre_check(ctx, lambda s: s)
    assert len(out) == 1 and out[0][0] == 'warn' and 'فترة ممنوعة عليه 1 مرة' in out[0][1]
    ctx['lectures_by_teacher_map']['أ'] = [{'id': i} for i in range(4)]
    assert teaching_pre_check(ctx, lambda s: s) == []
