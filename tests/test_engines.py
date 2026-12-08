# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
اختبارات المحركات الثلاثة على بيانات قسم حقيقية مُخفاة الأسماء (tests/fixtures).
كل اختبار يشغّل الخوارزمية ثم يفحص نتيجتها فحصاً مستقلاً عن الخوارزمية نفسها:
لا أستاذ في مكانين في الوقت نفسه، لا قاعة لمادتين، وكل مادة إما مبرمجة وإما مُبلَّغ عنها.
"""
import io
import json
from collections import defaultdict

import pytest

from conftest import load_fixture


def _done_payload(log_queue, prefix):
    logs = [l for l in log_queue.get_logs(0) if isinstance(l, str)]
    done = [l for l in logs if l.startswith(prefix)]
    assert done, "لم تنته الخوارزمية:\n" + "\n".join(logs[-8:])
    return json.loads(done[-1][len(prefix):])


# ==========================================================
# 1. الجداول الدراسية
# ==========================================================
@pytest.fixture
def teaching_tenant(app, hod):
    client, token, tid = hod
    data = load_fixture('teaching.json')
    r = client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                    data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'backup.json')})
    assert r.status_code == 200, r.get_data(as_text=True)
    return tid, data


@pytest.mark.parametrize('algorithms,settings', [
    ([], {}),                                                                     # البناء الجشع وحده
    (['lns'], {'lns_iterations': '15', 'lns_stagnation_threshold': '8'}),
    (['vns'], {'vns_iterations': '10', 'vns_stagnation_threshold': '8'}),
], ids=['greedy', 'lns', 'vns'])
def test_teaching_engine(app, teaching_tenant, algorithms, settings):
    tid, data = teaching_tenant
    from app.database import Course
    from app.routes.generation import background_generation_task, get_log_queue

    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(False)
        background_generation_task(tid, False, algorithms, settings, 'ar')
        result = _done_payload(q, 'DONE')
        courses = Course.query.filter_by(tenant_id=tid).all()

    schedule, failures = result['schedule'], result['final_failures']
    assert result['total_lectures'] == len(courses)

    # جمع كل محاضرة مرة واحدة (المادة المشتركة بين مستويين تظهر في جدولي المستويين)
    placed = {}          # id -> (day, slot)
    per_slot = defaultdict(dict)
    for level, grid in schedule.items():
        for d, day in enumerate(grid):
            for s, slot in enumerate(day):
                for lec in slot:
                    assert placed.setdefault(lec['id'], (d, s)) == (d, s), f"المحاضرة {lec['name']} في وقتين"
                    per_slot[(d, s)][lec['id']] = lec

    for (d, s), lectures in per_slot.items():
        teachers = [l['teacher_name'] for l in lectures.values() if l.get('teacher_name')]
        rooms = [l['room'] for l in lectures.values() if l.get('room')]
        assert len(teachers) == len(set(teachers)), f"أستاذ في مكانين: يوم {d} حصة {s}"
        assert len(rooms) == len(set(rooms)), f"قاعة لمادتين: يوم {d} حصة {s}"

    reported = {f.get('course_name') for f in failures}
    for c in courses:
        assert c.id in placed or c.name in reported, f"المادة {c.name} اختفت دون تبليغ"


# ==========================================================
# 2. حراسة الامتحانات السداسية
# ==========================================================
@pytest.fixture
def exams_tenant(app, hod):
    client, token, tid = hod
    data = load_fixture('exams.json')
    r = client.post('/exams/api/restore', json=data, headers={'X-CSRFToken': token})
    assert r.status_code == 200 and r.json['success'], r.get_data(as_text=True)
    return tid, data


@pytest.mark.parametrize('algorithms,params', [
    (['lns'], {'lnsIter': '30', 'lnsDestroy': '20'}),
    (['vns'], {'vnsIter': '30', 'vnsK': '5'}),
    (['unified'], {'unifiedIter': '30', 'unifiedDestroy': '20'}),
], ids=['lns', 'vns', 'unified'])
def test_exams_engine(app, exams_tenant, algorithms, params):
    tid, data = exams_tenant
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue

    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(False)
        background_exam_generation_task(tid, algorithms, params, 'ar')
        result = _done_payload(q, 'DONE:')

    assert result['success'], result
    seen_subjects = []
    for date, times in result['schedule'].items():
        for time_val, exams in times.items():
            guards = [g for e in exams for g in e.get('guards', [])]
            halls = [h['name'] for e in exams for h in e.get('halls', [])]
            assert len(guards) == len(set(guards)), f"حارس في قاعتين: {date} {time_val}"
            assert len(halls) == len(set(halls)), f"قاعة لامتحانين: {date} {time_val}"
            seen_subjects += [e['subject'] for e in exams]

    assert len(seen_subjects) == len(set(seen_subjects)), "مادة مبرمجة مرتين"
    unscheduled = result['stats']['unscheduled_subjects_report']
    expected = {s['name'] for s in data['subjects']}
    assert expected <= set(seen_subjects) | {u if isinstance(u, str) else u.get('subject', u.get('name')) for u in unscheduled}
    assert result['violations']['strict'] == []


# ==========================================================
# 3. الامتحانات الاستدراكية
# ==========================================================
@pytest.mark.parametrize('teacher_focused', [False, True], ids=['students', 'teachers'])
def test_resit_engine(teacher_focused):
    from app.resit_solver import run_distribution

    data = load_fixture('resit.json')
    dist, violations = run_distribution(data, duration=2, destruction_rate=25, is_teacher_focused=teacher_focused)

    allowed = {}  # (day, time) -> المستويات المسموح بها في تلك الفترة
    for day, slots in data['schedule'].items():
        for slot in slots:
            allowed[(day, slot['time'])] = set(slot.get('primary_levels', [])) | set(slot.get('reserve_levels', []))

    incompatible = [tuple(p) for p in data['constraints'].get('incompatible_levels', [])]
    placed = []
    for day, times in dist.items():
        for time_val, levels in times.items():
            assert set(levels) <= allowed[(day, time_val)], f"مستوى خارج فترته: {day} {time_val}"
            for a, b in incompatible:
                assert not (a in levels and b in levels), f"مستويان متعارضان معاً: {a} / {b}"
            # الحارس نفسه قد يحرس قاعة مشتركة بين مستويين: نعدّ القاعات لا المستويات
            by_room = {}
            for info in levels.values():
                for room, room_guards in info['rooms'].items():
                    by_room[room] = tuple(sorted(room_guards))
            unique_guards = [g for gs in by_room.values() for g in gs]
            assert len(unique_guards) == len(set(unique_guards)), f"حارس في قاعتين: {day} {time_val}"
            placed += [(info['subject'], lvl) for lvl, info in levels.items()]

    placed_names = {s for s, _ in placed}
    not_placed = [v for v in violations if 'لم تُبرمج' in v]
    for sub in data['subjects']:
        assert sub['name'] in placed_names or any(sub['name'] in v for v in not_placed), \
            f"المادة {sub['name']} اختفت دون تبليغ"
    assert not [v for v in violations if v.startswith('❌') and 'لم تُبرمج' not in v]
