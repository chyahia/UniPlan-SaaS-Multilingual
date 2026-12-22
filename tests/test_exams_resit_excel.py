"""الحراسة والاستدراكي: التصدير ثم الاستيراد يعيد الجدول نفسه، والوثائق لا تُسقط امتحاناً."""
import io
import json

import pytest

from test_engines import exams_tenant  # noqa: F401 (fixture)


def _gen_exams(app, tid):
    from app.routes.exams_routes.exams_generation import background_exam_generation_task, get_log_queue
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(False)
        background_exam_generation_task(tid, ['lns'], {'lnsIter': '20'}, 'ar')
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    return json.loads([l for l in logs if l.startswith('DONE:')][-1][5:])


def _exam_keys(sched):
    return {(d, t, e['subject'], e['level'], e['professor'], tuple((h['name'], h['type']) for h in e['halls']), tuple(e['guards']))
            for d, slots in sched.items() for t, exs in slots.items() for e in exs}


@pytest.mark.parametrize('lang', ['ar', 'en', 'fr'])
def test_exams_final_excel_roundtrip(app, hod, exams_tenant, lang):
    client, token, tid = hod
    res = _gen_exams(app, tid)
    client.get('/set_lang/' + lang)
    r = client.post('/exams/api/export-final-excel', json=res['schedule'], headers={'X-CSRFToken': token})
    assert r.status_code == 200
    r2 = client.post('/exams/api/import-final-excel', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                     data={'file': (io.BytesIO(r.data), 'x.xlsx')})
    assert r2.json['success']
    assert _exam_keys(r2.json['schedule']) == _exam_keys(res['schedule'])   # بأنواع القاعات أيضاً


def test_manual_distribution_template_roundtrip(app, hod, exams_tenant):
    client, token, tid = hod
    r = client.post('/exams/api/export-manual-distribution-template', headers={'X-CSRFToken': token})
    r2 = client.post('/exams/api/import-manual-distribution', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                     data={'file': (io.BytesIO(r.data), 'x.xlsx')})
    assert r2.json['success'] and r2.json['conflicts'] == []
    from app.database import ExamSetting, ExamSubject, ExamLevel
    with app.app_context():
        pinned = json.loads(ExamSetting.query.filter_by(key='pinned_subject_schedule', tenant_id=tid).first().value)
        subjects = ExamSubject.query.filter_by(tenant_id=tid).all()
        level_rooms = {l.name: {r.name for r in l.rooms} for l in ExamLevel.query.filter_by(tenant_id=tid).all()}
        shared = [(s.name, sorted(l.name for l in s.levels)) for s in subjects if len(s.levels) > 1]
    exams = [e for d in pinned.values() for s in d.values() for e in s]
    assert len(exams) == len(subjects)                       # المادة المشتركة لا تتكرر
    for name, levels in shared:
        exam = next(e for e in exams if e['subject'] == name)
        assert {h['name'] for h in exam['halls']} == set().union(*(level_rooms[l] for l in levels))


RESIT = {
    'السبت (2027-01-09)': {'09:00-10:30': {'L1': {'subject': 'م1', 'subject_teachers': ['أ'], 'rooms': {'ق1': ['أ', 'ب'], 'ق2': []}},
                                           'L2 (فوج)': {'subject': 'م2', 'subject_teachers': ['ج', 'د'], 'rooms': {'مدرج': ['ج']}}}},
    'الأحد (2027-01-10)': {'11:00-12:30': {'L1': {'subject': 'م3', 'subject_teachers': [], 'rooms': {'ق1': ['هـ']}}}},
}


@pytest.mark.parametrize('export_lang,import_lang', [('ar', 'ar'), ('en', 'en'), ('fr', 'fr'), ('en', 'ar'), ('fr', 'en')])
def test_resit_excel_roundtrip(app, hod, export_lang, import_lang):
    client, token, tid = hod
    from app.resit_data_manager import update_complex_state, load_full_db
    with app.app_context():
        update_complex_state('final_schedule', RESIT, tenant_id_override=tid)
    client.get('/set_lang/' + export_lang)
    data = client.get('/resit_exams/export_excel').data
    client.get('/set_lang/' + import_lang)
    client.post('/resit_exams/import_excel', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                data={'excel_file': (io.BytesIO(data), 'x.xlsx')})
    with app.app_context():
        assert load_full_db(tenant_id_override=tid)['final_schedule'] == RESIT



def test_resit_excel_import_warns_about_absent_guard(app, hod):
    client, token, tid = hod
    from app.resit_data_manager import update_complex_state
    day = 'السبت (2027-01-09)'
    with app.app_context():
        update_complex_state('final_schedule', RESIT, tenant_id_override=tid)
        update_complex_state('schedule', {day: []}, tenant_id_override=tid)
        update_complex_state('constraints', {'teacher_absences': {'ب': [day]}}, tenant_id_override=tid)
    data = client.get('/resit_exams/export_excel').data
    client.post('/resit_exams/import_excel', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                data={'excel_file': (io.BytesIO(data), 'x.xlsx')})
    with client.session_transaction() as s:
        flashes = ' '.join(m for _c, m in s.get('_flashes', []))
    assert 'الأستاذ ب يحرس يوم غيابه' in flashes

@pytest.mark.parametrize('kind', ['levels', 'teachers'])
def test_resit_word_keeps_every_exam(app, hod, kind):
    """أيام أو مستويات أو حراس غير موجودين في الهيكل الحالي لا يسقطون من الوثيقة."""
    import docx
    client, _token, tid = hod
    from app.resit_data_manager import update_complex_state
    with app.app_context():
        update_complex_state('final_schedule', RESIT, tenant_id_override=tid)
    r = client.get(f'/resit_exams/download/{kind}?lang=ar')
    d = docx.Document(io.BytesIO(r.data))
    text = '\n'.join([p.text for p in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])
    assert all(s in text for s in ('م1', 'م2', 'م3'))
    assert all(g in text for g in ('أ', 'ب', 'ج', 'هـ'))
