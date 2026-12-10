# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""اختبارات الأمان: الصلاحيات، رمز CSRF، قفل الدخول، كلمات المرور."""
from app.database import Teacher, db

from conftest import PASSWORD, csrf_token, login, unique


# ---------- زائر غير مسجل ----------
def test_anonymous_is_redirected_or_refused(app):
    c = app.test_client()
    assert c.get('/').status_code == 302
    assert c.get('/teaching').status_code == 302
    assert c.get('/resit_exams/').status_code == 302
    assert c.get('/api/assignments/data').status_code == 401
    assert c.get('/exams/api/professors').status_code == 401


def test_csrf_token_required_for_changes(app, make_tenant, make_user):
    user = make_user('tenant_admin', tenant_id=make_tenant())
    c = app.test_client()
    r = c.post('/login', json={'username': user, 'password': PASSWORD})  # بلا رمز
    assert r.status_code == 400
    r = c.post('/login', json={'username': user, 'password': PASSWORD}, headers={'X-CSRFToken': 'wrong'})
    assert r.status_code == 400


def test_pages_carry_csrf_script(app):
    html = app.test_client().get('/login').get_data(as_text=True)
    assert 'name="csrf-token"' in html and 'X-CSRFToken' in html
    assert html.lower().find('csrf-token') < html.lower().find('</head>')


def test_shutdown_needs_login(app):
    c = app.test_client()
    r = c.post('/shutdown', headers={'X-CSRFToken': csrf_token(c)})
    assert r.status_code == 401


# ---------- قفل الدخول ----------
def test_login_lockout_after_five_failures(app):
    c = app.test_client()
    name = unique('nobody')
    codes = []
    for _ in range(6):
        codes.append(c.post('/login', json={'username': name, 'password': 'bad'},
                            headers={'X-CSRFToken': csrf_token(c)}).status_code)
    assert codes[:5] == [401] * 5
    assert codes[5] == 429


def test_session_is_renewed_on_login(app, make_tenant, make_user):
    user = make_user('tenant_admin', tenant_id=make_tenant())
    c = app.test_client()
    with c.session_transaction() as s:
        s['lang'] = 'en'
        s['planted'] = 'x'
    login(c, user)
    with c.session_transaction() as s:
        assert 'planted' not in s
        assert s.get('lang') == 'en'


# ---------- الأستاذ ----------
def test_teacher_only_reaches_own_portal(app, make_tenant, make_user):
    tid = make_tenant()
    with app.app_context():
        t = Teacher(name='أستاذ تجريبي', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        teacher_id = t.id
    user = make_user('teacher', tenant_id=tid, teacher_id=teacher_id)
    c = app.test_client()
    token = login(c, user)
    assert c.get('/teacher').status_code == 200
    assert c.get('/api/teacher/data').status_code == 200
    assert c.get('/api/assignments/data').status_code == 403
    assert c.get('/exams/api/professors').status_code == 403
    assert c.get('/resit_exams/').status_code == 302
    assert c.get('/api/super_admin/dashboard').status_code == 403
    assert c.post('/api/admin/requests/delete_all', headers={'X-CSRFToken': token}).status_code == 403


# ---------- المدير العام ----------
def test_super_admin_scope(app, make_user):
    user = make_user('super_admin')
    c = app.test_client()
    token = login(c, user)
    assert c.get('/super_admin').status_code == 200
    assert c.get('/api/super_admin/dashboard').status_code == 200
    assert c.get('/api/assignments/data').status_code == 403
    r = c.post('/api/super_admin/create_tenant', headers={'X-CSRFToken': token},
               json={'tenant_name': unique('قسم'), 'admin_username': unique('hod'), 'admin_password': '123'})
    assert r.status_code == 400  # كلمة مرور قصيرة
    r = c.post('/api/super_admin/create_tenant', headers={'X-CSRFToken': token},
               json={'tenant_name': unique('قسم'), 'admin_username': unique('hod'), 'admin_password': 'LongEnough1'})
    assert r.status_code == 200 and r.json['success']


# ---------- رئيس القسم ----------
def test_hod_reaches_all_three_programs(hod):
    c, token, _ = hod
    for url in ['/', '/teaching', '/exams', '/resit_exams/', '/resit_exams/manage_data',
                '/resit_exams/assign_subjects', '/resit_exams/assign_rooms', '/resit_exams/manage_schedule',
                '/resit_exams/manage_constraints', '/resit_exams/generate_schedule', '/resit_exams/phase7',
                '/api/assignments/data', '/api/admin/requests']:
        assert c.get(url).status_code == 200, url
    assert c.get('/api/super_admin/dashboard').status_code == 403
    assert c.post('/api/admin/requests_lock', json={}).status_code == 400              # بلا رمز
    assert c.post('/api/admin/requests_lock', json={}, headers={'X-CSRFToken': token}).status_code == 200


def test_disabled_module_is_blocked_server_side(app, make_tenant, make_user):
    tid = make_tenant(has_exams=False)
    c = app.test_client()
    login(c, make_user('tenant_admin', tenant_id=tid))
    assert c.get('/exams').status_code == 302
    assert c.get('/exams/api/professors').status_code == 403
    assert c.get('/resit_exams/').status_code == 302
    assert c.get('/teaching').status_code == 200


def test_tenants_are_isolated(app, make_tenant, make_user):
    t1, t2 = make_tenant(), make_tenant()
    with app.app_context():
        db.session.add(Teacher(name='أستاذ القسم الثاني', tenant_id=t2))
        db.session.commit()
    c = app.test_client()
    login(c, make_user('tenant_admin', tenant_id=t1))
    names = [t['name'] for t in c.get('/api/assignments/data').json['teachers']]
    assert 'أستاذ القسم الثاني' not in names


def test_settings_endpoints_reject_wrong_shapes(hod):
    client, token, _tid = hod
    h = {'X-CSRFToken': token}
    assert client.post('/api/structure', json={'a': 1}, headers=h).status_code == 400
    assert client.post('/exams/api/exam-schedule', json=[1], headers=h).status_code == 400
    assert client.post('/exams/api/settings', json='x', headers=h).status_code == 400
    assert client.post('/api/structure', json=[], headers=h).json['success']
