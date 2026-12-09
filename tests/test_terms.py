# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""السنة الجامعية والسداسي، الأرشيف، والاستيراد من السداسي نفسه."""
import io
import json

import pytest

from conftest import PASSWORD, load_fixture, login


def _post(client, token, url, payload=None):
    return client.post(url, json=payload or {}, headers={'X-CSRFToken': token})


def _import_teaching(client, token, data=None):
    data = data or load_fixture('teaching.json')
    r = client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                    data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'b.json')})
    assert r.status_code == 200, r.get_data(as_text=True)
    return data


def _courses(app, tid):
    from app.database import Course
    with app.app_context():
        return {c.name: c.teacher_id for c in Course.query.filter_by(tenant_id=tid)}


def _settings(app, tid):
    from app.database import Setting
    with app.app_context():
        return {s.key for s in Setting.query.filter_by(tenant_id=tid)}


# ---------- التسمية ----------
def test_label_validation_and_state(hod):
    c, token, _ = hod
    assert c.get('/api/terms/teaching').json['current'] is None
    assert _post(c, token, '/api/terms/teaching/label', {'year': '2026', 'term': 'S1'}).status_code == 400
    assert _post(c, token, '/api/terms/teaching/label', {'year': '2026-2028', 'term': 'S1'}).status_code == 400
    assert _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S3'}).status_code == 400
    r = _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    assert r.status_code == 200 and r.json['current'] == {'year': '2026-2027', 'term': 'S1'}
    assert 'السداسي الأول' in r.json['label']
    # كل برنامج مستقل بسداسيه
    assert c.get('/api/terms/exams').json['current'] is None


def test_archive_requires_label(hod):
    c, token, _ = hod
    r = _post(c, token, '/api/terms/teaching/archive')
    assert r.status_code == 400 and r.json['code'] == 'no_label'


def test_only_head_of_department(app, hod, make_user):
    from app.database import db, Teacher
    _c, _t, tid = hod
    with app.app_context():
        t = Teacher(name='أستاذ', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        teacher_id = t.id
    c = app.test_client()
    login(c, make_user('teacher', tenant_id=tid, teacher_id=teacher_id))
    assert c.get('/api/terms/teaching').status_code == 403


# ---------- بدء سداسٍ جديد في الجداول الدراسية ----------
def test_new_term_needs_previous_year_archive(hod):
    c, token, _ = hod
    _import_teaching(c, token)
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    r = _post(c, token, '/api/terms/teaching/start', {'year': '2026-2027', 'term': 'S2'})
    assert r.status_code == 400 and r.json['code'] == 'no_previous'
    # لم يتغير شيء
    assert c.get('/api/terms/teaching').json['current']['term'] == 'S1'
    assert c.get('/api/terms/teaching').json['archives'] == []


def test_new_term_keep_courses_archives_and_clears_results(app, hod):
    c, token, tid = hod
    data = _import_teaching(c, token)
    before = _courses(app, tid)
    assert 'schedule_conditions' in _settings(app, tid)
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    from app.database import db, Setting
    with app.app_context():
        db.session.add(Setting(key='published_schedule', value='{"x": 1}', tenant_id=tid))
        db.session.commit()

    r = _post(c, token, '/api/terms/teaching/start',
              {'year': '2026-2027', 'term': 'S2', 'options': {'courses': 'keep'}})
    assert r.status_code == 200, r.json
    assert r.json['current'] == {'year': '2026-2027', 'term': 'S2'}
    assert [a['term'] for a in r.json['archives']] == ['S1']
    assert _courses(app, tid) == before                       # المواد والإسنادات باقية
    settings = _settings(app, tid)
    assert 'published_schedule' not in settings              # نتائج السداسي المنتهي مُسحت
    assert 'schedule_conditions' in settings                 # القيود باقية

    archived = json.loads(c.get(f"/api/terms/teaching/archives/{r.json['archives'][0]['id']}/download").data)
    assert len(archived['courses']) == len(data['courses'])
    assert any(s['key'] == 'published_schedule' for s in archived['settings'])


def test_new_term_copies_same_term_from_previous_year(app, hod):
    c, token, tid = hod
    _import_teaching(c, token)
    s1_courses = _courses(app, tid)
    _post(c, token, '/api/terms/teaching/label', {'year': '2025-2026', 'term': 'S1'})
    # الانتقال إلى السداسي الثاني ببدء فارغ، ثم إلى السداسي الأول من السنة التالية بالنسخ
    assert _post(c, token, '/api/terms/teaching/start',
                 {'year': '2025-2026', 'term': 'S2', 'options': {'courses': 'empty'}}).status_code == 200
    assert _courses(app, tid) == {}
    r = _post(c, token, '/api/terms/teaching/start', {'year': '2026-2027', 'term': 'S1'})  # الافتراضي: previous_year
    assert r.status_code == 200, r.json
    copied = _courses(app, tid)
    assert set(copied) == set(s1_courses)
    # الإسناد يُنقل بالاسم (المعرّفات نفسها لأن الأساتذة لم يُحذفوا)
    assert copied == s1_courses


def test_new_term_copy_without_assignments(app, hod):
    c, token, tid = hod
    _import_teaching(c, token)
    _post(c, token, '/api/terms/teaching/label', {'year': '2025-2026', 'term': 'S1'})
    _post(c, token, '/api/terms/teaching/start', {'year': '2025-2026', 'term': 'S2', 'options': {'courses': 'empty'}})
    r = _post(c, token, '/api/terms/teaching/start',
              {'year': '2026-2027', 'term': 'S1', 'options': {'keep_assignments': False}})
    assert r.status_code == 200
    assert set(_courses(app, tid).values()) == {None}


# ---------- الأرشيف ----------
def test_restore_archive_keeps_teacher_accounts(app, hod):
    from app.database import db, Teacher, User, Course
    from werkzeug.security import generate_password_hash
    c, token, tid = hod
    _import_teaching(c, token)
    with app.app_context():
        teacher = Teacher.query.filter_by(tenant_id=tid).first()
        teacher_id = teacher.id
        db.session.add(User(username='prof_x', password_hash=generate_password_hash(PASSWORD),
                            role='teacher', tenant_id=tid, teacher_id=teacher_id))
        db.session.commit()
    original = _courses(app, tid)
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    a = _post(c, token, '/api/terms/teaching/archive').json['archives'][0]

    with app.app_context():  # تغييرات بعد الأرشفة
        Course.query.filter_by(tenant_id=tid).first().name = 'مادة معدلة'
        db.session.commit()

    r = _post(c, token, f"/api/terms/teaching/archives/{a['id']}/restore")
    assert r.status_code == 200, r.json
    assert set(_courses(app, tid)) == set(original)
    kinds = sorted(x['kind'] for x in r.json['archives'])
    assert kinds == ['before_restore', 'manual']              # الفضاء المعدَّل حُفظ قبل الاستعادة
    with app.app_context():
        u = User.query.filter_by(username='prof_x').first()
        assert u.teacher_id == teacher_id and Teacher.query.get(teacher_id) is not None
    t = app.test_client()
    login(t, 'prof_x')                                       # كلمة المرور لم تتغير
    assert t.get('/api/teacher/data').status_code == 200


def test_delete_archive(hod):
    c, token, _ = hod
    _post(c, token, '/api/terms/resit/label', {'year': '2026-2027', 'term': 'S1'})
    a = _post(c, token, '/api/terms/resit/archive').json['archives'][0]
    r = c.delete(f"/api/terms/resit/archives/{a['id']}", headers={'X-CSRFToken': token})
    assert r.status_code == 200 and r.json['archives'] == []
    assert c.get(f"/api/terms/resit/archives/{a['id']}/download").status_code == 400


# ---------- الاستيراد من السداسي نفسه ----------
def test_exams_import_uses_same_term(app, hod):
    from app.database import db, Course, ExamSubject
    c, token, tid = hod
    _import_teaching(c, token)
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    _post(c, token, '/api/terms/teaching/start', {'year': '2026-2027', 'term': 'S2', 'options': {'courses': 'keep'}})
    with app.app_context():   # مادة لا توجد إلا في السداسي الثاني
        lvl = Course.query.filter_by(tenant_id=tid).first().levels[0]
        s2 = Course(name='مادة السداسي الثاني [مح]', room_type='كبيرة', tenant_id=tid)
        s2.levels = [lvl]
        db.session.add(s2)
        db.session.commit()

    _post(c, token, '/api/terms/exams/label', {'year': '2026-2027', 'term': 'S1'})
    r = _post(c, token, '/exams/api/sync-from-teaching')
    assert r.json['success'], r.json
    with app.app_context():
        names = {s.name for s in ExamSubject.query.filter_by(tenant_id=tid)}
    assert names and 'مادة السداسي الثاني [مح]' not in names  # جاءت من أرشيف السداسي الأول

    _post(c, token, '/api/terms/exams/label', {'year': '2026-2027', 'term': 'S2'})
    assert _post(c, token, '/exams/api/sync-from-teaching').json['success']
    with app.app_context():
        assert ExamSubject.query.filter_by(tenant_id=tid, name='مادة السداسي الثاني [مح]').first()

    _post(c, token, '/api/terms/exams/label', {'year': '2030-2031', 'term': 'S1'})
    r = _post(c, token, '/exams/api/sync-from-teaching')
    assert r.json['success'] is False and ('2030/2031' in r.json['error'] or '2031/2030' in r.json['error'])


def test_exams_new_term_auto_imports_and_keeps_resit_publication(app, hod):
    from app.database import db, ExamSetting, ExamDay, ExamSubject
    c, token, tid = hod
    _import_teaching(c, token)
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        db.session.add(ExamSetting(key='is_resit_published', value='1', tenant_id=tid))
        db.session.add(ExamDay(day_order=1, date_text='2027-01-09', morning_slots=2, afternoon_slots=1, tenant_id=tid))
        db.session.commit()
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S2'})
    _post(c, token, '/api/terms/exams/label', {'year': '2026-2027', 'term': 'S1'})

    r = _post(c, token, '/api/terms/exams/start', {'year': '2026-2027', 'term': 'S2'})
    assert r.status_code == 200, r.json
    with app.app_context():
        assert ExamDay.query.filter_by(tenant_id=tid).count() == 0
        assert ExamSubject.query.filter_by(tenant_id=tid).count() > 0          # استيراد تلقائي من السداسي الثاني
        assert ExamSetting.query.filter_by(tenant_id=tid, key='is_resit_published').first()

    # استعادة نسخة سداسية لا تمسّ حالة نشر الاستدراكي
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        assert ExamSetting.query.filter_by(tenant_id=tid, key='is_resit_published').first()


def test_resit_import_and_new_term(app, hod):
    from app.database import ResitExamData
    c, token, tid = hod
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    _post(c, token, '/api/terms/exams/label', {'year': '2026-2027', 'term': 'S1'})
    _post(c, token, '/api/terms/resit/label', {'year': '2026-2027', 'term': 'S1'})
    r = c.post('/resit_exams/import_from_exams', headers={'X-CSRFToken': token})
    assert r.status_code == 302
    with app.app_context():
        d = ResitExamData.query.filter_by(tenant_id=tid).first().db_dict
    exams = load_fixture('exams.json')
    assert len(d['subjects']) == len(exams['subjects'])
    assert sum(len(v) for v in d['teacher_subjects'].values()) == sum(len(t['subject_ids']) for t in exams['teachers'])

    # استدراكي السداسي الثاني: الحراسة ما تزال على السداسي الأول ولا أرشيف للثاني
    r = _post(c, token, '/api/terms/resit/start', {'year': '2026-2027', 'term': 'S2'})
    assert r.status_code == 200, r.json
    assert any('2026/2027' in n or '2027/2026' in n for n in r.json['notes'])                     # رسالة: لا مصدر
    with app.app_context():
        d = ResitExamData.query.filter_by(tenant_id=tid).first().db_dict
    assert d['subjects'] == [] and d['teachers']                               # الأساتذة باقون
    assert 'استدراكي السداسي الثاني' in r.json['label']


# ---------- الواجهة ----------
@pytest.mark.parametrize('lang,expected', [('ar', 'السداسي الأول — 2027/2026'), ('en', 'Semester 1 — 2026/2027')])
def test_panel_and_portal_badges_render(hod, lang, expected):
    c, token, _ = hod
    _post(c, token, '/api/terms/teaching/label', {'year': '2026-2027', 'term': 'S1'})
    with c.session_transaction() as s:
        s['lang'] = lang
    for url, program in [('/teaching', 'teaching'), ('/exams', 'exams'), ('/resit_exams/phase7', 'resit')]:
        html = c.get(url).get_data(as_text=True)
        assert f'data-program="{program}"' in html, url
    portal = c.get('/').get_data(as_text=True)
    assert portal.count('term-badge') >= 3 and expected in portal
    assert c.get('/api/terms/teaching').json['label'] == expected


@pytest.mark.parametrize('typed', [
    '⁦2026-2027⁩',      # منسوخة من الصفحة مع علامات الاتجاه
    '2027-2026',                  # معكوسة
    '٢٠٢٦-٢٠٢٧',                  # أرقام عربية
    '2026 – 2027',                # شرطة أخرى ومسافات
    '2026/2027',
])
def test_year_label_accepts_pasted_or_reversed_forms(hod, typed):
    c, token, _ = hod
    r = _post(c, token, '/api/terms/teaching/label', {'year': typed, 'term': 'S1'})
    assert r.status_code == 200 and r.json['current']['year'] == '2026-2027'


def test_term_panel_on_home_and_archive_in_tab7(hod):
    """السداسي وبدء سداسٍ جديد في الواجهة الأولى، والأرشيف في التبويب 7 (البرامج الثلاثة)."""
    c, _, _ = hod
    for url in ['/teaching', '/exams/']:
        html = c.get(url).get_data(as_text=True)
        assert html.count('data-section="term"') == 1 and html.count('data-section="archive"') == 1, url
        assert html.index('data-section="term"') < html.index('data-section="archive"'), url
    home = c.get('/resit_exams/').get_data(as_text=True)
    assert 'data-section="term"' in home and 'id="up-start-btn"' in home
    phase7 = c.get('/resit_exams/phase7').get_data(as_text=True)
    assert 'data-section="archive"' in phase7 and 'id="up-start-btn"' not in phase7
