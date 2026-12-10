# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""هيكل الجدول: أيام بعدد فترات مختلف، وقيد «المدرجات المحددة» بأكثر من مدرج."""
import json


def _struct(*counts):
    times = [('08:00', '09:30'), ('09:40', '11:10'), ('11:20', '12:50'), ('13:00', '14:30'), ('14:40', '16:10')]
    return [{'name': n, 'slots': [{'start': a, 'end': b, 'constraints': []} for a, b in times[:c]]}
            for n, c in zip(['الأحد', 'الإثنين', 'الثلاثاء'], counts)]


def test_slots_come_from_the_longest_day():
    from app.services.teaching_context import structure_days_slots
    days, slots = structure_days_slots(_struct(3, 5, 4))
    assert days == ['الأحد', 'الإثنين', 'الثلاثاء'] and len(slots) == 5


def test_missing_periods_of_a_shorter_day_are_blocked(app, hod):
    from app.database import db, Setting
    from app.services.teaching_context import load_teaching_context
    _c, _t, tid = hod
    with app.app_context():
        db.session.add(Setting(key='schedule_structure', tenant_id=tid, value=json.dumps(_struct(3, 5, 4))))
        db.session.commit()
        ctx = load_teaching_context(tid)
    blocked = ctx['globally_unavailable_slots']
    assert {(0, 3), (0, 4), (2, 4)} <= blocked
    assert (1, 4) not in blocked and (0, 2) not in blocked


def test_every_selected_specific_hall_is_allowed():
    from app.services.algorithms import _find_valid_and_available_room
    rooms = [{'name': 'م1', 'type': 'كبيرة'}, {'name': 'م2', 'type': 'كبيرة'}, {'name': 'م3', 'type': 'كبيرة'}]
    rules = [[[{'rule_type': 'SPECIFIC_LARGE_HALL', 'levels': ['ل1'], 'hall_name': 'م1', 'hall_names': ['م1', 'م2']}]]]
    sched = {'ل1': [[[]]]}
    lec = {'name': 'مادة', 'levels': ['ل1'], 'room_type': 'كبيرة', 'course_nature': 'محاضرة'}
    busy_m1 = {'م1': {(0, 0)}}
    # المدرج الأول مشغول: كان يُرفض الوضع، والصحيح أن يُستعمل المدرج الثاني المحدد
    assert _find_valid_and_available_room(lec, 0, 0, sched, busy_m1, rooms, rules, {}, {}, {}) == 'م2'
    # ولا يُستعمل مدرج غير محدد ولو كان شاغراً
    busy_both = {'م1': {(0, 0)}, 'م2': {(0, 0)}}
    assert _find_valid_and_available_room(lec, 0, 0, sched, busy_both, rooms, rules, {}, {}, {}) is None
