"""نافذة مراجعة الرغبات وحساب رئيس القسم."""
import json

from werkzeug.security import check_password_hash

from app.database import db, Teacher, Course, TeacherRequest, User, Setting
from tests.conftest import login, PASSWORD


def _req(app, tid, teacher_id, course_ids, days=('الأحد',), status='قيد المراجعة'):
    with app.app_context():
        db.session.add(TeacherRequest(teacher_id=teacher_id, tenant_id=tid, status=status,
                                      requested_courses=json.dumps([str(c) for c in course_ids]),
                                      requested_days=json.dumps(list(days))))
        db.session.commit()


def _setup(app, tid):
    with app.app_context():
        a, b, c = Teacher(name='A', tenant_id=tid), Teacher(name='B', tenant_id=tid), Teacher(name='C', tenant_id=tid)
        db.session.add_all([a, b, c])
        db.session.commit()
        free = Course(name='Free', room_type='عادية', tenant_id=tid)
        taken = Course(name='Taken', room_type='عادية', tenant_id=tid, teacher_id=c.id)
        db.session.add_all([free, taken])
        db.session.commit()
        return a.id, b.id, c.id, free.id, taken.id


def test_requests_list_shows_conflicts_before_approval(app, hod):
    client, tok, tid = hod
    a, b, c, free, taken = _setup(app, tid)
    _req(app, tid, a, [free, taken])
    _req(app, tid, b, [free])
    data = client.get('/api/admin/requests').json
    assert data['new_count'] == 2
    card = next(r for r in data['requests'] if r['teacher_id'] == a)
    states = {x['name']: x['state'] for x in card['courses']}
    assert states == {'Free': 'contested', 'Taken': 'taken'}
    assert all(isinstance(x.get('id'), int) for x in card['courses'])


def test_single_approval_assigns_free_courses_only(app, hod):
    client, tok, tid = hod
    a, b, c, free, taken = _setup(app, tid)
    _req(app, tid, a, [free, taken])
    r = client.post(f'/api/admin/requests/approve/{a}', headers={'X-CSRFToken': tok})
    assert r.json['success'] and r.json['new_conflicts']
    with app.app_context():
        assert Course.query.get(free).teacher_id == a
        assert Course.query.get(taken).teacher_id == c
        # الأيام المطلوبة لا تُكتب في القيود: يقرر رئيس القسم بنفسه
        row = Setting.query.filter_by(key='schedule_conditions', tenant_id=tid).first()
        cond = json.loads(row.value) if row else {}
        assert 'days' not in (cond.get('teacher_rules') or {}).get(str(a), {})
        assert TeacherRequest.query.filter_by(teacher_id=a).first().status == 'معتمد'
    assert client.get('/api/admin/requests').json['new_count'] == 0


def test_account_change_needs_current_password(app, hod):
    client, tok, tid = hod
    with client.session_transaction() as s:
        username = s['username']
    r = client.post('/api/admin/credentials', headers={'X-CSRFToken': tok},
                    json={'username': username, 'password': 'NewPassw0rd!', 'current_password': 'wrong'})
    assert r.status_code == 400
    # تغيير الاسم وحده (كلمة المرور فارغة) مع كلمة المرور الحالية الصحيحة
    r = client.post('/api/admin/credentials', headers={'X-CSRFToken': tok},
                    json={'username': username + '_x', 'password': '', 'current_password': PASSWORD})
    assert r.json['success']
    with app.app_context():
        u = User.query.filter_by(username=username + '_x').first()
        assert u and check_password_hash(u.password_hash, PASSWORD)


def test_account_button_moved_to_hod_portal(hod):
    client, _, _ = hod
    assert 'openAccountModal' in client.get('/').get_data(as_text=True)
    assert 'openAdminSettingsModal' not in client.get('/teaching').get_data(as_text=True)


def test_super_admin_reset_unlocks_and_shows_username(app, make_tenant, make_user):
    from app.security import register_login_failure, login_wait_seconds
    tid = make_tenant()
    hod_name = make_user('tenant_admin', tenant_id=tid)
    hod_ip = {'REMOTE_ADDR': '10.0.0.7'}
    with app.test_request_context(environ_base=hod_ip):
        for _ in range(6):
            register_login_failure(hod_name)
        assert login_wait_seconds(hod_name) > 0
    admin = make_user('super_admin')
    c = app.test_client()
    tok = login(c, admin)
    r = c.post(f'/api/super_admin/tenant/{tid}/reset_password', headers={'X-CSRFToken': tok},
               json={'new_password': 'Reset123!x'})
    assert r.json['success'] and hod_name in r.json['message']
    with app.test_request_context(environ_base=hod_ip):
        assert login_wait_seconds(hod_name) == 0
