"""عدّاد العبء (المحاضرة 1.5 وحدة) وتلميح السنة الماضية في جدول الإسناد."""
import json


def test_units_and_last_year_hint(app, hod):
    from app.database import db, Teacher, Course, TermArchive
    from app.terms import set_current
    client, token, tid = hod
    with app.app_context():
        a = Teacher(name='أ', tenant_id=tid)
        db.session.add(a)
        db.session.add_all([Course(name='(ل1) نحو [مح]', course_nature='محاضرة', room_type='كبيرة', tenant_id=tid),
                            Course(name='(ل1) نحو [أم] ف1', course_nature='أعمال موجهة', room_type='صغيرة', tenant_id=tid),
                            Course(name='(ل1) بلاغة [مح]', course_nature='محاضرة', room_type='كبيرة', tenant_id=tid)])
        db.session.commit()
        data = client.get('/api/assignments/data').json
        units = {c['name']: c['units'] for c in data['courses']}
        assert units == {'(ل1) نحو [مح]': 1.5, '(ل1) نحو [أم] ف1': 1.0, '(ل1) بلاغة [مح]': 1.5}
        assert data['last_year_label'] is None and all(c['last_year_teacher'] is None for c in data['courses'])
        set_current(tid, 'teaching', '2026-2027', 'S1')
        snap = {'courses': [{'name': '(ل1) نحو [مح]', 'teacher_name': 'أ'}, {'name': 'مادة قديمة', 'teacher_name': 'ب'}]}
        db.session.add(TermArchive(tenant_id=tid, program='teaching', year='2025-2026', term='S1', kind='manual',
                                   size=1, data=json.dumps(snap, ensure_ascii=False)))
        db.session.add(TermArchive(tenant_id=tid, program='teaching', year='2025-2026', term='S2', kind='manual',
                                   size=1, data=json.dumps({'courses': [{'name': '(ل1) بلاغة [مح]', 'teacher_name': 'ج'}]})))
        db.session.commit()
    data = client.get('/api/assignments/data').json
    hint = {c['name']: c['last_year_teacher'] for c in data['courses']}
    assert data['last_year_label'] == '2025-2026 S1'
    assert hint == {'(ل1) نحو [مح]': 'أ', '(ل1) نحو [أم] ف1': None, '(ل1) بلاغة [مح]': None}   # سداسي آخر لا يُحسب
