"""إصلاحات المراجعة العامة: حذف الأساتذة، تغيير الأسماء، حذف قسم، الرغبات، الاستيراد."""
import io
import json

from app.database import (db, Teacher, Course, User, Level, Setting, TeacherRequest, ExamTeacher,
                          ExamLevel, ExamSetting, ResitExamData, ProgramTerm, TermArchive)
from tests.conftest import csrf_token, login


def _set(app, tid, key, value, model=Setting):
    with app.app_context():
        s = model.query.filter_by(key=key, tenant_id=tid).first()
        if s:
            s.value = json.dumps(value)
        else:
            db.session.add(model(key=key, value=json.dumps(value), tenant_id=tid))
        db.session.commit()


def _get(app, tid, key, model=Setting):
    with app.app_context():
        return json.loads(model.query.filter_by(key=key, tenant_id=tid).first().value)


def test_deleted_teacher_leaves_nothing_for_a_new_one(app, hod, make_user):
    c, tok, tid = hod
    with app.app_context():
        t = Teacher(name='Old', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        old = t.id
        db.session.add(Course(name='M1', room_type='عادية', tenant_id=tid, teacher_id=old))
        db.session.add(TeacherRequest(teacher_id=old, tenant_id=tid, requested_courses='[]', requested_days='[]'))
        db.session.commit()
    make_user('teacher', tenant_id=tid, teacher_id=old)
    _set(app, tid, 'schedule_conditions', {'teacher_rules': {str(old): {'days': ['الأحد']}},
                                          'pairs': {'share': [[str(old), '99']], 'noshare': []},
                                          'domino_teachers': [str(old)]})

    assert c.delete(f'/api/teachers/{old}', headers={'X-CSRFToken': tok}).status_code == 200
    with app.app_context():
        new = Teacher(name='New', tenant_id=tid)
        db.session.add(new)
        db.session.commit()
        assert Course.query.filter_by(name='M1').first().teacher_id is None
        assert User.query.filter_by(teacher_id=new.id).count() == 0
        assert TeacherRequest.query.filter_by(teacher_id=new.id).count() == 0
    cond = _get(app, tid, 'schedule_conditions')
    assert str(old) not in cond['teacher_rules']
    assert cond['pairs']['share'] == [] and cond['domino_teachers'] == []


def test_teaching_level_rename_keeps_constraints(app, hod):
    c, tok, tid = hod
    with app.app_context():
        db.session.add_all([Level(name='L1', tenant_id=tid), Level(name='L2', tenant_id=tid)])
        db.session.commit()
    _set(app, tid, 'schedule_conditions', {'identifiers': {'L1': ['G1']}, 'level_amphis': {'L1': '3'}})
    _set(app, tid, 'schedule_structure', [{'id': 'd', 'slots': [{'id': 's', 'constraints': [{'levels': ['L1', 'L2']}]}]}])

    r = c.put('/api/levels/L2', json={'name': 'L1'}, headers={'X-CSRFToken': tok})
    assert r.status_code == 400 and not r.json['success']  # اسم مكرر

    r = c.put('/api/levels/L1', json={'name': 'L1-new'}, headers={'X-CSRFToken': tok})
    assert r.json['success']
    cond = _get(app, tid, 'schedule_conditions')
    assert cond['identifiers'] == {'L1-new': ['G1']} and cond['level_amphis'] == {'L1-new': '3'}
    struct = _get(app, tid, 'schedule_structure')
    assert struct[0]['slots'][0]['constraints'][0]['levels'] == ['L1-new', 'L2']


def test_bad_backup_file_keeps_current_data(app, hod):
    c, tok, tid = hod
    with app.app_context():
        db.session.add(Teacher(name='Keep me', tenant_id=tid))
        db.session.commit()
    bad = json.dumps({'teachers': [{'name': 'X'}]}).encode()  # ينقصه old_id
    r = c.post('/api/backup/import', headers={'X-CSRFToken': tok},
               data={'file': (io.BytesIO(bad), 'b.json')}, content_type='multipart/form-data')
    assert r.status_code == 500
    with app.app_context():
        assert Teacher.query.filter_by(name='Keep me', tenant_id=tid).count() == 1


def test_exams_renames_keep_constraints_and_days(app, hod):
    c, tok, tid = hod
    with app.app_context():
        p = ExamTeacher(name='P1', tenant_id=tid)
        lv = ExamLevel(name='LV1', tenant_id=tid)
        db.session.add_all([p, lv])
        db.session.commit()
        pid, lid = p.id, lv.id
    _set(app, tid, 'main_settings', {'dutyPatterns': {'P1': 'one_day_only'}, 'unavailableDays': {'P1': ['d1']},
                                     'professorPartnerships': [['P1', 'P2']], 'exclusiveProfessors': [['P3', 'P1']],
                                     'isolation_groups': {'G': ['LV1', 'LV2']}}, ExamSetting)
    _set(app, tid, 'exam_schedule', {'2026-01-10': [{'time': '08:00-09:30', 'primary_levels': ['LV1'],
                                                     'reserve_levels': ['LV1', 'LV3']}]}, ExamSetting)

    assert c.put(f'/exams/api/edit-professor/{pid}', json={'name': 'P1x'}, headers={'X-CSRFToken': tok}).json['success']
    assert c.put(f'/exams/api/edit-level/{lid}', json={'name': 'LV1x'}, headers={'X-CSRFToken': tok}).json['success']

    st = _get(app, tid, 'main_settings', ExamSetting)
    assert st['dutyPatterns'] == {'P1x': 'one_day_only'} and st['unavailableDays'] == {'P1x': ['d1']}
    assert st['professorPartnerships'] == [['P1x', 'P2']] and st['exclusiveProfessors'] == [['P3', 'P1x']]
    assert st['isolation_groups'] == {'G': ['LV1x', 'LV2']}
    slot = _get(app, tid, 'exam_schedule', ExamSetting)['2026-01-10'][0]
    assert slot['primary_levels'] == ['LV1x'] and slot['reserve_levels'] == ['LV1x', 'LV3']


def test_delete_tenant_removes_all_programs(app, make_tenant, make_user):
    tid = make_tenant()
    with app.app_context():
        db.session.add_all([ExamTeacher(name='P', tenant_id=tid), ExamSetting(key='main_settings', value='{}', tenant_id=tid),
                            ResitExamData(tenant_id=tid, db_dict={}),
                            ProgramTerm(tenant_id=tid, program='exams', year='2026-2027', term='S1'),
                            TermArchive(tenant_id=tid, program='exams', year='2026-2027', term='S1', data='{}')])
        db.session.commit()
    admin = make_user('super_admin')
    c = app.test_client()
    tok = login(c, admin)
    r = c.delete(f'/api/super_admin/tenant/{tid}', headers={'X-CSRFToken': tok})
    assert r.status_code == 200, r.get_data(as_text=True)
    with app.app_context():
        for model in (ExamTeacher, ExamSetting, ResitExamData, ProgramTerm, TermArchive):
            assert model.query.filter_by(tenant_id=tid).count() == 0, model.__name__


def test_teacher_requests_respect_lock_and_are_cleaned(app, hod, make_user):
    _, _, tid = hod
    with app.app_context():
        t = Teacher(name='T', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        co = Course(name='C', room_type='عادية', tenant_id=tid)
        db.session.add(co)
        db.session.commit()
        t_id, c_id = t.id, co.id
    _set(app, tid, 'schedule_structure', [{'id': 'd1', 'name': 'الأحد', 'slots': []}])
    user = make_user('teacher', tenant_id=tid, teacher_id=t_id)
    tc = app.test_client()
    tok = login(tc, user)

    r = tc.post('/api/teacher/submit', headers={'X-CSRFToken': tok},
                json={'courses': [c_id, 'x', 999999, c_id], 'days': ['الأحد', 5, '<img src=x onerror=alert(1)>']})
    assert r.json['success']
    with app.app_context():
        req = TeacherRequest.query.filter_by(teacher_id=t_id).first()
        assert json.loads(req.requested_courses) == [str(c_id)]
        assert json.loads(req.requested_days) == ['الأحد']

    with app.app_context():
        db.session.add(Setting(key='requests_locked', value='true', tenant_id=tid))
        db.session.commit()
    r = tc.post('/api/teacher/submit', headers={'X-CSRFToken': tok}, json={'courses': [], 'days': []})
    assert r.status_code == 403


def test_resit_import_rejects_other_files(app, hod):
    c, tok, tid = hod
    c.get('/resit_exams/manage_data')
    wrong = json.dumps({'settings': [], 'teachers': [{'name': 'x'}]}).encode()
    c.post('/resit_exams/import_smart', headers={'X-CSRFToken': tok},
           data={'data_file': (io.BytesIO(wrong), 'x.json')}, content_type='multipart/form-data')
    with app.app_context():
        state = ResitExamData.query.filter_by(tenant_id=tid).first()
        assert 'settings' not in state.db_dict


def test_sqlite_foreign_keys_are_enforced(app):
    from sqlalchemy import text
    with app.app_context():
        assert db.session.execute(text('PRAGMA foreign_keys')).scalar() == 1


def test_rename_endpoints_reject_missing_or_duplicate_names(app, hod):
    from app.database import Room, ExamRoom
    c, tok, tid = hod
    with app.app_context():
        r1, r2 = Room(name='R1', type='عادية', tenant_id=tid), Room(name='R2', type='عادية', tenant_id=tid)
        h = ExamRoom(name='H1', type='صغيرة', tenant_id=tid)
        db.session.add_all([r1, r2, h])
        db.session.commit()
        r1_id, h_id = r1.id, h.id
    assert c.post(f'/api/rooms/rename/{r1_id}', json={'name': 'R2'}, headers={'X-CSRFToken': tok}).status_code == 400
    assert c.put(f'/exams/api/edit-hall/{h_id}', json={}, headers={'X-CSRFToken': tok}).status_code == 400
    assert c.put(f'/exams/api/edit-hall/{h_id}', json={'name': 'H1', 'type': 'Grande'},
                 headers={'X-CSRFToken': tok}).status_code == 400
    assert c.put(f'/exams/api/edit-hall/{h_id}', json={'name': 'H1', 'type': 'كبيرة'},
                 headers={'X-CSRFToken': tok}).json['success']
