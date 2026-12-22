# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""استبدال حارس في الجدول الاستدراكي النهائي، وفحص الجدول المستورد."""
import json

from app.services.resit_guard_replacement import (
    replace_guard, room_assignments, schedule_conflicts, slot_rooms, teacher_duties)

DAY1, DAY2, T1 = 'السبت (2027-06-05)', 'الأحد (2027-06-06)', '09:00 - 10:30'


def _final():
    return {
        DAY1: {T1: {
            'ل1': {'subject': 'م1', 'subject_teachers': ['أ'], 'rooms': {'مدرج': ['أ']}},
            'ل2': {'subject': 'م1', 'subject_teachers': ['أ'], 'rooms': {'مدرج': ['أ']}},   # قاعة مدمجة
            'ل3': {'subject': 'م2', 'subject_teachers': ['ب'], 'rooms': {'ق1': ['ب'], 'ق2': []}},
        }},
        DAY2: {T1: {'ل1': {'subject': 'م3', 'subject_teachers': ['ج'], 'rooms': {'ق1': ['ج']}}}},
    }


def test_assignments_merge_unified_rooms_and_show_empty_rooms():
    rows = room_assignments(_final())
    merged = [r for r in rows if r['room'] == 'مدرج'][0]
    assert sorted(merged['levels']) == ['ل1', 'ل2'] and merged['guard'] == 'أ'
    assert any(r['room'] == 'ق2' and r['guard'] == '' for r in rows)
    assert teacher_duties(_final())['أ']['count'] == 1


def test_replace_in_unified_room_and_fill_empty_room():
    fs = _final()
    assert replace_guard(fs, DAY1, T1, 'مدرج', 'أ', 'د') == 2
    assert fs[DAY1][T1]['ل1']['rooms']['مدرج'] == ['د'] == fs[DAY1][T1]['ل2']['rooms']['مدرج']
    assert fs[DAY1][T1]['ل1']['subject_teachers'] == ['أ']          # صاحب المادة لا يتغير
    assert replace_guard(fs, DAY1, T1, 'ق2', '', 'هـ') == 1 and fs[DAY1][T1]['ل3']['rooms']['ق2'] == ['هـ']
    assert replace_guard(fs, DAY1, T1, 'ق1', 'غير موجود', 'هـ') == 0


def test_conflicts_report_double_rooms_and_unknown_names():
    fs = _final()
    fs[DAY1][T1]['ل3']['rooms']['ق2'] = ['أ']
    fs[DAY2][T1]['ل1']['rooms']['ق1'] = ['مجهول']
    kinds = schedule_conflicts(fs, ['أ', 'ب', 'ج'])
    assert ('double', {'teacher': 'أ', 'day': DAY1, 'time': T1, 'rooms': 'ق2، مدرج'}) in kinds
    assert ('unknown', {'teacher': 'مجهول'}) in kinds


def _setup(app, hod):
    from app.resit_data_manager import save_full_db, load_full_db
    client, token, tid = hod
    with app.test_request_context():
        from flask import session
        session['tenant_id'] = tid
        d = load_full_db()
        d = dict(d)
        d['teachers'] = ['أ', 'ب', 'ج', 'د', 'هـ']
        d['final_schedule'] = _final()
        save_full_db(d)
    return client, token, tid


def _state(app, tid):
    from app.database import ResitExamData
    with app.app_context():
        return ResitExamData.query.filter_by(tenant_id=tid).first().db_dict


def test_route_replaces_logs_and_updates_published(app, hod):
    client, token, tid = _setup(app, hod)
    assert client.post('/resit_exams/publish_resit', data={'action': 'publish', 'csrf_token': token}).status_code in (200, 302)
    form = {'day': DAY1, 'time': T1, 'room': 'مدرج', 'old': 'أ', 'new_guard': 'د', 'csrf_token': token}
    r = client.post('/resit_exams/replace_guard', data=form, follow_redirects=True)
    assert r.status_code == 200 and 'وحُدّث الجدول المنشور' in r.get_data(as_text=True)
    st = _state(app, tid)
    assert st['final_schedule'][DAY1][T1]['ل2']['rooms']['مدرج'] == ['د']
    assert st['final_replacements'][-1]['old'] == 'أ' and st['final_replacements'][-1]['new'] == 'د'
    from app.database import ExamSetting
    with app.app_context():
        pub = json.loads(ExamSetting.query.filter_by(key='published_resit_schedule', tenant_id=tid).first().value)
    assert pub[DAY1][T1]['ل1']['rooms']['مدرج'] == ['د']
    page = client.get('/resit_exams/phase7').get_data(as_text=True)
    assert 'id="rg-data"' in page and 'سجل الاستبدالات اليدوية' in page


def test_route_refuses_busy_and_unknown(app, hod):
    client, token, tid = _setup(app, hod)
    busy = {'day': DAY1, 'time': T1, 'room': 'مدرج', 'old': 'أ', 'new_guard': 'ب', 'csrf_token': token}
    client.post('/resit_exams/replace_guard', data=busy)
    client.post('/resit_exams/replace_guard', data={**busy, 'new_guard': 'لا أحد'})
    assert _state(app, tid)['final_schedule'] == _final()


def test_absence_route_adds_removes_and_follows_renames(app, hod):
    from app.resit_data_manager import save_full_db, load_full_db, sync_teacher_refs
    client, token, tid = _setup(app, hod)
    with app.test_request_context():
        from flask import session
        session['tenant_id'] = tid
        d = dict(load_full_db())
        d['schedule'] = {'2027-06-01': [], '2027-06-02': []}
        save_full_db(d)
    url = '/resit_exams/manage_constraints'
    h = {'X-CSRFToken': token}
    client.post(url, data={'action': 'add_absence', 'teacher': 'أ', 'days': ['2027-06-01', 'not-a-day']}, headers=h)
    assert _state(app, tid)['constraints']['teacher_absences'] == {'أ': ['2027-06-01']}
    with app.test_request_context():
        from flask import session
        session['tenant_id'] = tid
        sync_teacher_refs('أ', 'أأ')
    assert _state(app, tid)['constraints']['teacher_absences'] == {'أأ': ['2027-06-01']}
    client.post(url, data={'action': 'del_absence', 'teacher': 'أأ', 'day': '2027-06-01'}, headers=h)
    assert _state(app, tid)['constraints']['teacher_absences'] == {}


def test_undo_restores_before_replacement_and_published(app, hod):
    client, token, tid = _setup(app, hod)
    r = client.post('/resit_exams/undo_last_change', data={'csrf_token': token}, follow_redirects=True)
    assert 'لا يوجد تغيير يمكن التراجع عنه' in r.get_data(as_text=True)
    assert client.post('/resit_exams/publish_resit', data={'action': 'publish', 'csrf_token': token}).status_code in (200, 302)
    form = {'day': DAY1, 'time': T1, 'room': 'مدرج', 'old': 'أ', 'new_guard': 'د', 'csrf_token': token}
    client.post('/resit_exams/replace_guard', data=form)
    page = client.get('/resit_exams/phase7').get_data(as_text=True)
    assert '↩️ تراجع' in page and 'استبدال حارس' in page
    r = client.post('/resit_exams/undo_last_change', data={'csrf_token': token}, follow_redirects=True)
    text = r.get_data(as_text=True)
    assert 'تم التراجع عن: استبدال حارس' in text and 'وحُدّث الجدول المنشور' in text
    st = _state(app, tid)
    assert st['final_schedule'] == _final() and st['final_replacements'] == [] and st['final_history'] == []
    from app.database import ExamSetting
    with app.app_context():
        pub = json.loads(ExamSetting.query.filter_by(key='published_resit_schedule', tenant_id=tid).first().value)
    assert pub == _final()
    # النسخة الاحتياطية لا تحمل سجل التراجع
    client.post('/resit_exams/replace_guard', data=form)
    backup = json.loads(client.get('/resit_exams/export_data').data)
    assert 'final_history' not in backup and _state(app, tid)['final_history']


def test_history_keeps_the_last_five(app, hod):
    from app.resit_data_manager import HISTORY_LIMIT, push_resit_history, load_full_db
    client, token, tid = _setup(app, hod)
    with app.app_context():
        for i in range(HISTORY_LIMIT + 3):
            push_resit_history(f'x{i}', tenant_id_override=tid)
        hist = load_full_db(tenant_id_override=tid)['final_history']
    assert len(hist) == HISTORY_LIMIT and hist[-1]['label'] == f'x{HISTORY_LIMIT + 2}'
