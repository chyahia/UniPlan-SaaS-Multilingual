"""مطابقة أسماء الأساتذة بين البرامج، وحساب المدير العام."""
import json

from werkzeug.security import check_password_hash

from app.database import db, Teacher, ExamTeacher, ExamSetting, User
from app.names import name_key, unlinked_names
from tests.conftest import login, PASSWORD


def test_name_key_ignores_spelling_noise():
    assert name_key('  أحمد   بن  علي ') == name_key('احمد بن علي')
    assert name_key('فاطمة الزهراء') == name_key('فاطمه الزهراء')
    assert name_key('مُصْطَفَى') == name_key('مصطفي')
    assert name_key('Dr. Ali') == name_key('dr ali')
    assert name_key('أحمد') != name_key('محمد')


def test_teacher_sees_exam_duties_despite_spelling(app, hod, make_user):
    _, _, tid = hod
    with app.app_context():
        t = Teacher(name='أحمد بن علي', tenant_id=tid)
        db.session.add(t)
        db.session.add(ExamTeacher(name='احمد  بن علي', tenant_id=tid))
        sched = {'2026-01-10': {'08:00': [{'subject': 'S', 'level': 'L', 'halls': [{'name': 'H'}],
                                           'guards': ['احمد  بن علي']}]}}
        db.session.add(ExamSetting(key='is_exam_published', value='1', tenant_id=tid))
        db.session.add(ExamSetting(key='published_exam_schedule', value=json.dumps(sched), tenant_id=tid))
        db.session.commit()
        t_id = t.id
    user = make_user('teacher', tenant_id=tid, teacher_id=t_id)
    c = app.test_client()
    login(c, user)
    data = c.get('/api/teacher/data').json
    assert len(data['my_exam_schedule']) == 1


def test_unlinked_names_lists_teachers_without_account(app, hod, make_user):
    _, _, tid = hod
    with app.app_context():
        t = Teacher(name='سعاد مراد', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        t_id = t.id
    make_user('teacher', tenant_id=tid, teacher_id=t_id)
    with app.app_context():
        linked = unlinked_names(tid, ['سعاد  مراد', 'كمال'])
        res = unlinked_names(tid, ['سعاد مرادي', 'كمال'])
    assert [r['name'] for r in linked] == ['كمال']   # «سعاد  مراد» يقابله حساب
    names = {r['name']: r['suggestion'] for r in res}
    assert names['سعاد مرادي'] == 'سعاد مراد'  # اسم قريب مقترح (الحساب غير مرتبط باسم آخر)
    assert names['كمال'] is None


def test_super_admin_change_needs_current_password(app, make_user):
    admin = make_user('super_admin')
    c = app.test_client()
    tok = login(c, admin)
    r = c.post('/api/super_admin/change_credentials', headers={'X-CSRFToken': tok},
               json={'username': admin, 'password': 'NewPassw0rd!', 'current_password': 'bad'})
    assert r.status_code == 400
    r = c.post('/api/super_admin/change_credentials', headers={'X-CSRFToken': tok},
               json={'username': admin, 'password': 'NewPassw0rd!', 'current_password': PASSWORD})
    assert r.json['success']


def test_operator_command_resets_super_admin(app):
    runner = app.test_cli_runner()
    r = runner.invoke(args=['reset-super-admin', '--username', 'rescued', '--password', 'Rescue123!'])
    assert r.exit_code == 0, r.output
    with app.app_context():
        u = User.query.filter_by(role='super_admin').order_by(User.id).first()
        assert u.username == 'rescued' and check_password_hash(u.password_hash, 'Rescue123!')
    r = runner.invoke(args=['reset-super-admin', '--password', '123'])
    assert r.exit_code != 0


def test_new_database_is_stamped_with_migration_head(app):
    import os
    from sqlalchemy import inspect, text
    versions = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'migrations', 'versions')
    with app.app_context():
        assert 'alembic_version' in inspect(db.engine).get_table_names()
        rev = db.session.execute(text('select version_num from alembic_version')).scalar()
    assert any(f.startswith(rev) for f in os.listdir(versions))


def test_unlinked_names_does_not_suggest_an_already_linked_account(app, hod, make_user):
    _, _, tid = hod
    with app.app_context():
        t = Teacher(name='أستاذ 01', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        t_id = t.id
    make_user('teacher', tenant_id=tid, teacher_id=t_id)
    with app.app_context():
        res = unlinked_names(tid, ['أستاذ 01', 'أستاذ 02'])
    assert res == [{'name': 'أستاذ 02', 'suggestion': None}]


def test_unlinked_names_never_suggests_a_different_number(app, hod, make_user):
    _, _, tid = hod
    with app.app_context():
        t = Teacher(name='أستاذ 48', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        t_id = t.id
    make_user('teacher', tenant_id=tid, teacher_id=t_id)
    with app.app_context():
        assert unlinked_names(tid, ['أستاذ 43']) == [{'name': 'أستاذ 43', 'suggestion': None}]
