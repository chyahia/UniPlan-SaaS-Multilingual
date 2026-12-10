"""النسخة الاحتياطية للجداول الدراسية: الاستعادة تُبقي القيود مربوطة بأصحابها، وتفشل بأمان."""
import io
import json

from test_engines import teaching_tenant  # noqa: F401 (fixture)


def _snapshot(app, tid):
    from app.services.teaching_context import load_teaching_context
    with app.app_context():
        c = load_teaching_context(tid)
    return {
        'days': {k: sorted(v.get('allowed_days', [])) for k, v in c['teacher_constraints'].items() if k != '__GLOBAL__'},
        'special': c['special_constraints'], 'amphis': c['level_specific_large_rooms'],
        'small': c['specific_small_room_assignments'], 'last': c['last_slot_restrictions'],
        'domino': sorted(c['domino_teacher_names']), 'courses': sorted((l['name'], l['teacher_name']) for l in c['all_lectures']),
    }


def _restore(client, token, data):
    return client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                       data={'file': (io.BytesIO(data), 'b.json')})


def test_restore_keeps_constraints_when_ids_change(app, hod, teaching_tenant):
    client, token, tid = hod
    before = _snapshot(app, tid)
    assert before['special'] and before['domino'] and before['amphis']
    backup = client.get('/api/backup/export').data
    # قسم آخر يضيف أستاذاً وقاعة: معرّفات الاستعادة لن تطابق القديمة
    from app.database import db, Tenant, Teacher, Room
    with app.app_context():
        other = Tenant(name='قسم آخر')
        db.session.add(other)
        db.session.flush()
        db.session.add_all([Teacher(name='س', tenant_id=other.id), Room(name='ق-آخر', type='كبيرة', tenant_id=other.id)])
        db.session.commit()
    assert _restore(client, token, backup).json['success']
    assert _snapshot(app, tid) == before


def test_broken_file_leaves_the_data_untouched(app, hod, teaching_tenant):
    client, token, tid = hod
    before = _snapshot(app, tid)
    bad = json.loads(client.get('/api/backup/export').data)
    bad['courses'][0].pop('name')                       # ملف تالف في منتصفه
    r = _restore(client, token, json.dumps(bad).encode())
    assert r.status_code == 500
    assert _snapshot(app, tid) == before


def test_username_used_by_another_department_is_refused_before_erasing(app, hod, teaching_tenant, make_user, make_tenant):
    client, token, tid = hod
    backup = json.loads(client.get('/api/backup/export').data)
    taken = make_user('teacher', tenant_id=make_tenant())
    backup['users'].append({'username': taken, 'password_hash': 'x', 'old_teacher_id': None})
    before = _snapshot(app, tid)
    r = _restore(client, token, json.dumps(backup).encode())
    assert r.status_code == 400 and taken in r.json['error']
    assert _snapshot(app, tid) == before


def test_factory_reset_spares_the_exams_and_the_admin(app, hod, teaching_tenant):
    client, token, tid = hod
    from app.database import ExamTeacher, Teacher, User, db
    with app.app_context():
        db.session.add(ExamTeacher(name='م', tenant_id=tid))
        db.session.commit()
    r = client.post('/api/admin/factory_reset', headers={'X-CSRFToken': token})
    assert r.json['success']
    with app.app_context():
        assert Teacher.query.filter_by(tenant_id=tid).count() == 0
        assert ExamTeacher.query.filter_by(tenant_id=tid).count() == 1
        assert User.query.filter_by(tenant_id=tid, role='tenant_admin').count() == 1
