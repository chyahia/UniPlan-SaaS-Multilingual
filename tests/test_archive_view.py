# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""عرض سداسٍ مؤرشف وتصديره دون استعادته: البيانات تأتي من الأرشيف، وفضاء العمل لا يتغير."""
import io
import json

import pytest
from docx import Document
from openpyxl import load_workbook

from conftest import load_fixture


def _post(c, token, url, payload=None):
    return c.post(url, json=payload or {}, headers={'X-CSRFToken': token})


def _docx_text(data):
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts += [cell.text for cell in row.cells]
    return '\n'.join(parts)


def _xlsx_text(data):
    wb = load_workbook(io.BytesIO(data))
    return '\n'.join(str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for v in row if v)


def _check_file(resp, must_contain=None):
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert 'attachment' in resp.headers.get('Content-Disposition', '')
    text = _xlsx_text(resp.data) if 'spreadsheet' in resp.mimetype else _docx_text(resp.data)
    if must_contain:
        assert must_contain in text, f"«{must_contain}» غير موجود في الملف"
    return text


def _archive(c, token, program):
    _post(c, token, f'/api/terms/{program}/label', {'year': '2026-2027', 'term': 'S1'})
    return _post(c, token, f'/api/terms/{program}/archive').json['archives'][0]


# ---------- الجداول الدراسية ----------
def test_teaching_archive_view_and_exports(app, hod):
    from app.database import Course
    from app.routes.generation import background_generation_task, get_log_queue
    c, token, tid = hod
    data = load_fixture('teaching.json')
    r = c.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
               data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'b.json')})
    assert r.status_code == 200
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        background_generation_task(tid, False, [], {}, 'ar')
        placed = next(l for grid in json.loads(next(x for x in q.get_logs(0) if str(x).startswith('DONE'))[4:])['schedule'].values()
                      for day in grid for slot in day for l in slot)

    a = _archive(c, token, 'teaching')
    # تغيير فضاء العمل بعد الأرشفة: سداسي جديد دون مواد
    assert _post(c, token, '/api/terms/teaching/start',
                 {'year': '2026-2027', 'term': 'S2', 'options': {'courses': 'empty'}}).status_code == 200
    with app.app_context():
        assert Course.query.filter_by(tenant_id=tid).count() == 0
    archives_before = len(c.get('/api/terms/teaching').json['archives'])

    page = c.get(f"/terms/teaching/archives/{a['id']}/view")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert placed['name'] in html and placed['teacher_name'] in html

    base = f"/api/terms/teaching/archives/{a['id']}/export/"
    _check_file(c.get(base + 'levels?lang=ar'), placed['name'])
    _check_file(c.get(base + 'professors?lang=ar'), placed['teacher_name'])
    _check_file(c.get(base + 'free_rooms?lang=ar'))
    _check_file(c.get(base + 'rooms?lang=en'), placed['teacher_name'])  # أسماء المواد تُترجم رموزها بالإنجليزية
    assert c.get(base + 'unknown').status_code == 404

    # لا تغيير في فضاء العمل ولا أرشفة إضافية
    with app.app_context():
        assert Course.query.filter_by(tenant_id=tid).count() == 0
    assert len(c.get('/api/terms/teaching').json['archives']) == archives_before
    assert c.get('/api/terms/teaching').json['current']['term'] == 'S2'


# ---------- الحراسة السداسية ----------
def test_exams_archive_exports_use_archived_assignments(app, hod):
    from app.database import db, ExamSetting, ExamSubject
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue
    c, token, tid = hod
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        background_exam_generation_task(tid, ['lns'], {'lnsIter': '20', 'lnsDestroy': '20'}, 'ar')
        schedule = json.loads(next(x for x in q.get_logs(0) if str(x).startswith('DONE:'))[5:])['schedule']
        db.session.add(ExamSetting(key='published_exam_schedule', value=json.dumps(schedule), tenant_id=tid))
        db.session.commit()
    exam = next(e for times in schedule.values() for exams in times.values() for e in exams)

    # التصدير الحالي (من الصفحة) ما يزال يعمل كما كان
    live = c.post('/exams/api/export/word/all-exams?lang=ar', json=schedule, headers={'X-CSRFToken': token})
    _check_file(live, exam['subject'])

    a = _archive(c, token, 'exams')
    # سداسي جديد دون استيراد: تُمسح المواد والإسنادات من فضاء العمل
    assert _post(c, token, '/api/terms/exams/start',
                 {'year': '2026-2027', 'term': 'S2', 'options': {'auto_import': False}}).status_code == 200
    with app.app_context():
        assert ExamSubject.query.filter_by(tenant_id=tid).count() == 0

    html = c.get(f"/terms/exams/archives/{a['id']}/view").get_data(as_text=True)
    assert exam['subject'] in html and exam['guards'][0] in html

    base = f"/api/terms/exams/archives/{a['id']}/export/"
    text = _check_file(c.get(base + 'exams?lang=ar'), exam['subject'])
    assert exam['professor'] in text          # أستاذ المادة جاء من إسنادات الأرشيف لا من فضاء العمل الفارغ
    _check_file(c.get(base + 'profs?lang=ar'), exam['guards'][0])
    _check_file(c.get(base + 'profs_anonymous?lang=ar'), exam['guards'][0])
    _check_file(c.get(base + 'excel'), exam['subject'])


def test_exams_archive_without_published_schedule(hod):
    c, token, _ = hod
    a = _archive(c, token, 'exams')
    page = c.get(f"/terms/exams/archives/{a['id']}/view")
    assert page.status_code == 200 and 'لا يوجد جدول حراسة في هذا السداسي' in page.get_data(as_text=True)
    assert c.get(f"/api/terms/exams/archives/{a['id']}/export/exams").status_code == 404


# ---------- الاستدراكي ----------
def test_resit_archive_view_and_exports(app, hod):
    from sqlalchemy.orm.attributes import flag_modified
    from app.database import db, ResitExamData
    from app.resit_solver import run_distribution
    c, token, tid = hod
    data = load_fixture('resit.json')
    dist, violations = run_distribution(data, duration=1)
    data['final_schedule'] = dist
    with app.app_context():
        db.session.add(ResitExamData(tenant_id=tid, db_dict=data))
        db.session.commit()
    day = next(iter(dist)); time = next(iter(dist[day])); lvl, info = next(iter(dist[day][time].items()))

    a = _archive(c, token, 'resit')
    assert _post(c, token, '/api/terms/resit/start',
                 {'year': '2026-2027', 'term': 'S2', 'options': {'auto_import': False}}).status_code == 200
    with app.app_context():
        assert not ResitExamData.query.filter_by(tenant_id=tid).first().db_dict.get('final_schedule')

    html = c.get(f"/terms/resit/archives/{a['id']}/view").get_data(as_text=True)
    assert info['subject'] in html

    base = f"/api/terms/resit/archives/{a['id']}/export/"
    _check_file(c.get(base + 'levels?lang=ar'), info['subject'])
    _check_file(c.get(base + 'teachers?lang=ar'))
    _check_file(c.get(base + 'excel'))


def test_view_requires_head_of_department(app, hod, make_user):
    from conftest import login
    from app.database import db, Teacher
    c, token, tid = hod
    a = _archive(c, token, 'resit')
    with app.app_context():
        t = Teacher(name='أستاذ', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        teacher_id = t.id
    other = app.test_client()
    login(other, make_user('teacher', tenant_id=tid, teacher_id=teacher_id))
    assert other.get(f"/terms/resit/archives/{a['id']}/view").status_code in (302, 403)
    assert other.get(f"/api/terms/resit/archives/{a['id']}/export/levels").status_code == 403


# ---------- حفظ آخر جدول حراسة مولَّد (قبل النشر) ----------
def test_generated_exam_schedule_is_saved_and_archived(app, hod):
    from app.database import ExamSetting
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue
    c, token, tid = hod
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    assert c.get('/exams/api/last-generation').json['success'] is False

    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        background_exam_generation_task(tid, ['lns'], {'lnsIter': '20', 'lnsDestroy': '20'}, 'ar')
        done = json.loads(next(x for x in q.get_logs(0) if str(x).startswith('DONE:'))[5:])

    saved = c.get('/exams/api/last-generation').json        # ما تطلبه الصفحة عند فتحها
    assert saved['success'] and saved['saved_at']
    assert saved['schedule'] == done['schedule'] and saved['stats'] and 'violations' in saved

    # أرشيف دون نشر: يُعرض الجدول المولَّد مع التنبيه، ويُصدَّر
    a = _archive(c, token, 'exams')
    html = c.get(f"/terms/exams/archives/{a['id']}/view").get_data(as_text=True)
    exam = next(e for times in done['schedule'].values() for exams in times.values() for e in exams)
    assert 'ولم يُنشر للأساتذة' in html and exam['subject'] in html
    _check_file(c.get(f"/api/terms/exams/archives/{a['id']}/export/exams?lang=ar"), exam['subject'])

    # السداسي الجديد يبدأ دون جدول قديم
    assert _post(c, token, '/api/terms/exams/start',
                 {'year': '2026-2027', 'term': 'S2', 'options': {'auto_import': False}}).status_code == 200
    assert c.get('/exams/api/last-generation').json['success'] is False


def test_final_excel_import_updates_saved_schedule(app, hod):
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue
    c, token, tid = hod
    assert c.post('/exams/api/restore', json=load_fixture('exams.json'), headers={'X-CSRFToken': token}).json['success']
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        background_exam_generation_task(tid, ['lns'], {'lnsIter': '20', 'lnsDestroy': '20'}, 'ar')
    schedule = c.get('/exams/api/last-generation').json['schedule']

    xlsx = c.post('/exams/api/export-final-excel', json=schedule, headers={'X-CSRFToken': token})
    assert xlsx.status_code == 200
    r = c.post('/exams/api/import-final-excel', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
               data={'file': (io.BytesIO(xlsx.data), 'final.xlsx')})
    assert r.status_code == 200 and r.json.get('success'), r.get_data(as_text=True)[:300]
    after = c.get('/exams/api/last-generation').json['schedule']
    assert after == json.loads(json.dumps(r.json['schedule']))   # النسخة المحفوظة = ما استُورد ونُشر


def test_teaching_archive_shows_published_version_not_last_generation(app, hod):
    """المحاولة المنشورة (مستعادة من الذاكرة أو معدّلة في Excel) هي التي تُعرض في الأرشيف."""
    from app.routes.generation import background_generation_task, get_log_queue
    c, token, tid = hod
    data = load_fixture('teaching.json')
    c.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
           data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'b.json')})
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        background_generation_task(tid, False, [], {}, 'ar')
        result = json.loads(next(x for x in q.get_logs(0) if str(x).startswith('DONE'))[4:])

    # الجدول الذي اختاره رئيس القسم ونشره: نسخة معدّلة من المولَّد
    chosen = json.loads(json.dumps(result['schedule']))
    lec = next(l for grid in chosen.values() for day in grid for slot in day for l in slot)
    lec['name'] = 'مادة النسخة المنشورة'
    r = _post(c, token, '/api/admin/publish_schedule', {'prof_schedules': {}, 'schedule': chosen,
                                                         'days': result.get('days'), 'slots': result.get('slots')})
    assert r.json['success']

    a = _archive(c, token, 'teaching')
    html = c.get(f"/terms/teaching/archives/{a['id']}/view").get_data(as_text=True)
    assert 'مادة النسخة المنشورة' in html
    assert 'لم يُحفظ له جدول منشور' not in html
    _check_file(c.get(f"/api/terms/teaching/archives/{a['id']}/export/levels?lang=ar"), 'مادة النسخة المنشورة')


def test_teaching_archive_without_publication_uses_last_generation(app, hod):
    from app.database import db, Setting
    c, token, tid = hod
    grid = [[[{'name': 'مادة مولدة', 'teacher_name': 'أستاذ', 'room': 'R1'}]]]
    with app.app_context():
        db.session.add(Setting(key='schedule_result', value=json.dumps({'L1': grid}), tenant_id=tid))
        db.session.commit()
    a = _archive(c, token, 'teaching')
    html = c.get(f"/terms/teaching/archives/{a['id']}/view").get_data(as_text=True)
    assert 'مادة مولدة' in html and 'لم يُحفظ له جدول منشور' in html
