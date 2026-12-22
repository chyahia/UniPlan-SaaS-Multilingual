"""فحص ما قبل التوليد في الجداول الدراسية."""


def _ctx(lectures=4, allowed=None, rule=None, exact=False, dist='hard', max_day=None, rooms=None, need=None,
         unavailable=()):
    days, slots = ['ح', 'ن', 'ث'], ['1', '2', '3']
    lecs = [{'id': i, 'teacher_name': 'أ', 'room_type': 'صغيرة'} for i in range(lectures)]
    for rt, k in (need or {}).items():
        lecs += [{'id': 100 + j, 'teacher_name': None, 'room_type': rt} for j in range(k)]
    return {
        'days': days, 'slots': slots, 'day_to_idx': {d: i for i, d in enumerate(days)},
        'globally_unavailable_slots': set(unavailable),
        'constraint_severities': {'restricted_day': 'السبت', 'saturday_work': 'medium', 'distribution': dist,
                                  'max_sessions': 'medium'},
        'max_sessions_per_day': max_day, 'teachers': [{'id': 1, 'name': 'أ'}],
        'lectures_by_teacher_map': {'أ': lecs[:lectures]},
        'teacher_constraints': {'أ': {'allowed_days': allowed}} if allowed is not None else {},
        'special_constraints': {'أ': {'distribution_rule': rule}} if rule else {},
        'saturday_teachers': [], 'distribution_rule_type': 'strict' if exact else 'allowed',
        'rooms_data': [{'name': f'r{i}', 'type': t} for i, t in enumerate(rooms or ['صغيرة'] * 3)],
        'all_lectures': lecs,
    }


def tr(s):
    return s


def test_teacher_capacity_and_distribution_modes():
    from app.services.teaching_context import teaching_pre_check
    assert teaching_pre_check(_ctx(), tr) == []
    out = teaching_pre_check(_ctx(lectures=4, allowed={0}, unavailable={(0, 2)}), tr)
    assert out[0][0] == 'error' and 'فستبقى 2 حصة' in out[0][1]
    # على الأكثر يومان: 7 حصص في يومين من 3 فترات لا تتسع
    out = teaching_pre_check(_ctx(lectures=7, rule='يومان متتاليان'), tr)
    assert len(out) == 1 and out[0][0] == 'error' and 'لا يتسع لحصصه (7)' in out[0][1]
    # على الأكثر: حصة واحدة لا مشكلة؛ بالضبط: حصة واحدة لا تملأ يومين
    assert teaching_pre_check(_ctx(lectures=1, rule='يومان منفصلان'), tr) == []
    out = teaching_pre_check(_ctx(lectures=1, rule='يومان منفصلان', exact=True, dist='medium'), tr)
    assert out[0][0] == 'warn' and 'بالضبط' in out[0][1]
    out = teaching_pre_check(_ctx(lectures=2, rule='يومان منفصلان', exact=True, allowed={1}), tr)
    assert 'وأيامه المسموحة 1' in out[0][1]


def test_max_per_day_and_room_types():
    from app.services.teaching_context import teaching_pre_check
    out = teaching_pre_check(_ctx(lectures=4, allowed={0, 1}, max_day=1), tr)
    assert len(out) == 1 and out[0][0] == 'warn' and 'الحد الأقصى 1' in out[0][1]
    out = teaching_pre_check(_ctx(lectures=0, rooms=['كبيرة'], need={'كبيرة': 10}), tr)
    assert len(out) == 1 and 'من نوع «كبيرة»' in out[0][1] and '9 موضعاً' in out[0][1]


def test_pre_check_route(app, hod):
    client, token, tid = hod
    r = client.get('/api/pre-check').json
    assert r['success'] and r['items'] == [] and r['has_structure'] is False
