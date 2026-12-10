# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""تعديل الأسماء والحذف لا يتركان مراجع معلقة في القيود (البرامج الثلاثة)."""
import io
import json

from conftest import load_fixture


# ---------- التوقيت ----------
def _seed_teaching(client, token):
    data = load_fixture('teaching.json')
    r = client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                    data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'b.json')})
    assert r.status_code == 200


def _setting(app, tid, key):
    from app.database import Setting
    with app.app_context():
        s = Setting.query.filter_by(key=key, tenant_id=tid).first()
        return json.loads(s.value)


def _room(app, tid, name):
    from app.database import Room
    with app.app_context():
        return Room.query.filter_by(name=name, tenant_id=tid).first().id


def _halls(struct):
    return [h for day in struct for sl in day.get('slots', []) for c in sl.get('constraints', [])
            for h in c.get('specific_halls', [])]


def test_teaching_rename_room_updates_structure_and_hall_ban(app, hod):
    client, token, tid = hod
    _seed_teaching(client, token)
    rid = _room(app, tid, 'مدرج مغربي')
    assert 'مدرج مغربي' in _halls(_setting(app, tid, 'schedule_structure'))
    r = client.post(f'/api/rooms/rename/{rid}', json={'name': 'مدرج جديد'}, headers={'X-CSRFToken': token})
    assert r.json['success']
    halls = _halls(_setting(app, tid, 'schedule_structure'))
    assert 'مدرج جديد' in halls and 'مدرج مغربي' not in halls
    assert _setting(app, tid, 'schedule_conditions')['global']['consecutive_hall_ban'] == 'مدرج جديد'
    # التعديل الكامل (الاسم والنوع) يمر بالمسار نفسه
    r = client.put(f'/api/rooms/{rid}', json={'name': 'مدرج ثالث', 'type': 'مدرج'}, headers={'X-CSRFToken': token})
    assert r.json['success']
    assert 'مدرج ثالث' in _halls(_setting(app, tid, 'schedule_structure'))


def test_teaching_delete_room_purges_refs(app, hod):
    client, token, tid = hod
    _seed_teaching(client, token)
    rid = _room(app, tid, 'مدرج مغربي')
    assert str(rid) in map(str, _setting(app, tid, 'schedule_conditions')['level_amphis'].values())
    assert client.delete(f'/api/rooms/{rid}', headers={'X-CSRFToken': token}).json['success']
    cond = _setting(app, tid, 'schedule_conditions')
    assert str(rid) not in map(str, cond['level_amphis'].values())
    assert cond['global']['consecutive_hall_ban'] == 'none'
    assert 'مدرج مغربي' not in _halls(_setting(app, tid, 'schedule_structure'))


def test_teaching_delete_level_purges_refs(app, hod):
    client, token, tid = hod
    _seed_teaching(client, token)
    lvl = 'سنة2 ليسانس'
    assert client.delete(f'/api/levels/{lvl}', headers={'X-CSRFToken': token}).json['success']
    cond = _setting(app, tid, 'schedule_conditions')
    for key in ('identifiers', 'level_amphis', 'level_small_rooms', 'level_exclusive_rooms'):
        assert lvl not in (cond.get(key) or {})
    struct = _setting(app, tid, 'schedule_structure')
    cons = [c for day in struct for sl in day.get('slots', []) for c in sl.get('constraints', [])]
    assert not any(lvl in c.get('levels', []) for c in cons)
    assert not any(c.get('levels') == [] for c in cons)


def test_teaching_delete_course_purges_requests(app, hod):
    from app.database import db, Course, Teacher, TeacherRequest
    client, token, tid = hod
    _seed_teaching(client, token)
    with app.app_context():
        c1, c2 = Course.query.filter_by(tenant_id=tid).limit(2).all()
        t = Teacher.query.filter_by(tenant_id=tid).first()
        TeacherRequest.query.filter_by(teacher_id=t.id, tenant_id=tid).delete()
        db.session.add(TeacherRequest(teacher_id=t.id, tenant_id=tid, requested_days='[]',
                                      requested_courses=json.dumps([str(c1.id), str(c2.id)])))
        db.session.commit()
        cid, keep, teacher_id = c1.id, c2.id, t.id
    assert client.delete(f'/api/courses/{cid}', headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        req = TeacherRequest.query.filter_by(teacher_id=teacher_id, tenant_id=tid).first()
        assert json.loads(req.requested_courses) == [str(keep)]


# ---------- الحراسة ----------
def _seed_exams(client, token):
    assert client.post('/exams/api/restore', json=load_fixture('exams.json'),
                       headers={'X-CSRFToken': token}).json['success']


def test_exams_delete_professor_purges_settings(app, hod):
    from app.database import db, ExamSetting, ExamTeacher
    client, token, tid = hod
    _seed_exams(client, token)
    with app.app_context():
        a, b = ExamTeacher.query.filter_by(tenant_id=tid).limit(2).all()
        s = ExamSetting.query.filter_by(key='main_settings', tenant_id=tid).first()
        st = json.loads(s.value)
        st['professorPartnerships'] = [[a.name, b.name]]
        st['exclusiveProfessors'] = [[a.name, b.name]]
        st.setdefault('dutyPatterns', {})[a.name] = 'flexible_2_days'
        s.value = json.dumps(st)
        db.session.commit()
        aid, aname = a.id, a.name
    assert client.delete(f'/exams/api/delete-professor/{aid}', headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        st = json.loads(ExamSetting.query.filter_by(key='main_settings', tenant_id=tid).first().value)
    assert st['professorPartnerships'] == [] and st['exclusiveProfessors'] == []
    assert aname not in st['dutyPatterns']


def test_exams_delete_level_purges_schedule(app, hod):
    from app.database import ExamSetting, ExamLevel
    client, token, tid = hod
    _seed_exams(client, token)
    with app.app_context():
        sched = json.loads(ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first().value)
        used = {l for slots in sched.values() for sl in slots for l in sl.get('primary_levels', [])}
        lvl = ExamLevel.query.filter(ExamLevel.tenant_id == tid, ExamLevel.name.in_(used)).first()
        lid, lname = lvl.id, lvl.name
    assert client.delete(f'/exams/api/delete-level/{lid}', headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        sched = json.loads(ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tid).first().value)
    assert not any(lname in sl.get(k, []) for slots in sched.values() for sl in slots
                   for k in ('primary_levels', 'reserve_levels'))


# ---------- الاستدراكي ----------
def _resit(app, tid, data=None):
    from app.database import db, ResitExamData
    with app.app_context():
        if data is not None:
            db.session.add(ResitExamData(tenant_id=tid, db_dict=data))
            db.session.commit()
        return ResitExamData.query.filter_by(tenant_id=tid).first().db_dict


def _post(client, token, **form):
    return client.post('/resit_exams/manage_data', headers={'X-CSRFToken': token}, data=form)


def test_resit_teacher_rename_and_delete_update_constraints(app, hod):
    client, token, tid = hod
    _resit(app, tid, load_fixture('resit.json'))
    _post(client, token, action='edit_teacher', old_name='أستاذ 29', new_name='أستاذ 29 ب')
    c = _resit(app, tid)['constraints']
    assert ['أستاذ 29 ب', 'أستاذ 32'] in c['carpool_pairs']
    assert c['prioritized_teachers'].get('أستاذ 29 ب') == 'consecutive' and 'أستاذ 29' not in c['prioritized_teachers']
    _post(client, token, action='delete_teacher', teacher_name='أستاذ 41')
    c = _resit(app, tid)['constraints']
    assert c['conflict_pairs'] == [] and 'أستاذ 41' not in c['prioritized_teachers']


def test_resit_rename_teacher_refuses_existing(app, hod):
    client, token, tid = hod
    _resit(app, tid, load_fixture('resit.json'))
    _post(client, token, action='edit_teacher', old_name='أستاذ 29', new_name='أستاذ 32')
    st = _resit(app, tid)
    assert 'أستاذ 29' in st['teachers'] and st['teachers'].count('أستاذ 32') == 1


def test_resit_level_rename_and_delete_update_schedule(app, hod):
    client, token, tid = hod
    _resit(app, tid, load_fixture('resit.json'))
    _post(client, token, action='edit_level', old_name='سنة1 ليسانس', new_name='سنة أولى')
    sched = _resit(app, tid)['schedule']
    levels = [l for slots in sched.values() for sl in slots for k in ('primary_levels', 'reserve_levels') for l in sl[k]]
    assert 'سنة أولى' in levels and 'سنة1 ليسانس' not in levels
    _post(client, token, action='delete_level', level_name='سنة2 ليسانس')
    st = _resit(app, tid)
    levels = [l for slots in st['schedule'].values() for sl in slots for k in ('primary_levels', 'reserve_levels') for l in sl[k]]
    assert 'سنة2 ليسانس' not in levels and 'سنة2 ليسانس' not in st['level_rooms']


def test_resit_delete_room_exact_match(app, hod):
    client, token, tid = hod
    data = load_fixture('resit.json')
    data['rooms']['ق2'] = 'صغيرة'
    _resit(app, tid, data)
    st = _resit(app, tid)
    assert any(r.startswith('ق2') for rooms in st['level_rooms'].values() for r in rooms)
    before = {l: list(r) for l, r in st['level_rooms'].items()}
    _post(client, token, action='delete_room', room_name='ق2')
    after = _resit(app, tid)['level_rooms']
    # «ق2» لم تُسند لأي مستوى، فلا يُحذف شيء من قاعات «ق28» وأمثالها
    assert after == before


def test_resit_assign_page_survives_apostrophes(app, hod):
    import html
    import re
    client, token, tid = hod
    data = load_fixture('resit.json')
    data['teachers'].append("D'Alembert")
    data['teacher_subjects']["D'Alembert"] = []
    _resit(app, tid, data)
    page = client.get('/resit_exams/assign_subjects').get_data(as_text=True)
    attrs = re.findall(r"onclick='selectTeacher\((.*?)\)'", page)
    assert attrs
    for a in attrs:
        js = html.unescape(a)
        assert js.count('"') >= 2 and "'" not in js.split(',')[0]   # الاسم سلسلة JSON سليمة
    assert any('\\u0027' in a or "D\\u0027Alembert" in a for a in attrs)
