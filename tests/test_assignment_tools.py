# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""أدوات صفحة الإسناد: النصيب الخاص، والإسناد دفعةً كما في السنة الماضية، وجدول توزيع العبء."""
import io


def _setup(app, tid):
    from app.database import db, Teacher, Course
    with app.app_context():
        a, b, c = Teacher(name='أ', tenant_id=tid), Teacher(name='ب', tenant_id=tid), Teacher(name='ج', tenant_id=tid)
        db.session.add_all([a, b, c])
        db.session.commit()
        courses = [Course(name='م1 [مح]', course_nature='محاضرة', room_type='كبيرة', tenant_id=tid, teacher_id=a.id),
                   Course(name='م2 [مح]', course_nature='محاضرة', room_type='كبيرة', tenant_id=tid, teacher_id=a.id),
                   Course(name='م3 [أم]', course_nature='أعمال موجهة', room_type='صغيرة', tenant_id=tid, teacher_id=b.id),
                   Course(name='م4 [أت]', course_nature='أعمال تطبيقية', room_type='مخبر', tenant_id=tid, teacher_id=b.id),
                   Course(name='م5 [أم]', course_nature='أعمال موجهة', room_type='صغيرة', tenant_id=tid),
                   Course(name='م6 [مح]', course_nature='محاضرة', room_type='كبيرة', tenant_id=tid)]
        db.session.add_all(courses)
        db.session.commit()
        return {'a': a.id, 'b': b.id, 'c': c.id}, {x.name: x.id for x in courses}


def test_teacher_shares():
    from app.routes.assignments import teacher_shares
    shares, fair = teacher_shares(12, [1, 2, 3], {})
    assert fair == 4 and shares == {1: 4, 2: 4, 3: 4}
    shares, fair = teacher_shares(12, [1, 2, 3], {1: 2})
    assert fair == 5 and shares == {1: 2, 2: 5, 3: 5}
    shares, fair = teacher_shares(12, [1, 2], {1: 20, 9: 3})   # 9 ليس في القائمة
    assert fair == 0 and shares == {1: 20, 2: 0}


def test_custom_share_set_and_clear(app, hod, make_tenant):
    from app.database import db, Teacher
    client, token, tid = hod
    t, _c = _setup(app, tid)
    h = {'X-CSRFToken': token}
    r = client.post('/api/assignments/load_target', json={'teacher_id': t['a'], 'target': 3}, headers=h)
    assert r.json['success'] and r.json['load_targets'] == {str(t['a']): 3.0}
    data = client.get('/api/assignments/data').json
    assert data['load_targets'] == {str(t['a']): 3.0}
    kinds = {c['name']: c['kind'] for c in data['courses']}
    assert kinds['م1 [مح]'] == 'lecture' and kinds['م3 [أم]'] == 'td' and kinds['م4 [أت]'] == 'tp'
    # قيم غير صالحة، وأستاذ من قسم آخر
    assert client.post('/api/assignments/load_target', json={'teacher_id': t['a'], 'target': -1}, headers=h).status_code == 400
    assert client.post('/api/assignments/load_target', json={'teacher_id': t['a'], 'target': 'x'}, headers=h).status_code == 400
    other = make_tenant()
    with app.app_context():
        o = Teacher(name='غريب', tenant_id=other)
        db.session.add(o)
        db.session.commit()
        oid = o.id
    assert client.post('/api/assignments/load_target', json={'teacher_id': oid, 'target': 2}, headers=h).status_code == 404
    # الإلغاء
    r = client.post('/api/assignments/load_target', json={'teacher_id': t['a'], 'target': None}, headers=h)
    assert r.json['load_targets'] == {}
    assert client.get('/api/assignments/data').json['load_targets'] == {}


def test_bulk_assign_only_free_courses(app, hod, make_tenant):
    from app.database import db, Teacher, Course
    client, token, tid = hod
    t, c = _setup(app, tid)
    other = make_tenant()
    with app.app_context():
        o = Teacher(name='غريب', tenant_id=other)
        db.session.add(o)
        db.session.commit()
        oid = o.id
    pairs = [{'course_id': c['م5 [أم]'], 'teacher_id': t['c']},     # حرّة: تُسند
             {'course_id': c['م1 [مح]'], 'teacher_id': t['c']},     # مسندة لـ أ: لا تُمسّ
             {'course_id': c['م6 [مح]'], 'teacher_id': oid},        # أستاذ من قسم آخر
             {'course_id': 'x', 'teacher_id': t['c']}]
    r = client.post('/api/assignments/bulk_assign', json={'pairs': pairs}, headers={'X-CSRFToken': token})
    assert r.json == {'success': True, 'assigned': 1, 'skipped': 3}
    with app.app_context():
        assert db.session.get(Course, c['م5 [أم]']).teacher_id == t['c']
        assert db.session.get(Course, c['م1 [مح]']).teacher_id == t['a']
        assert db.session.get(Course, c['م6 [مح]']).teacher_id is None


def test_load_report(app, hod):
    import openpyxl
    from app.routes.assignments import load_report_rows
    client, token, tid = hod
    t, _c = _setup(app, tid)
    client.post('/api/assignments/load_target', json={'teacher_id': t['c'], 'target': 1}, headers={'X-CSRFToken': token})
    with app.app_context():
        rows, free, fair = load_report_rows(tid)
    # المجموع 1.5×3 + 1×3 = 7.5؛ ج نصيبه 1، فالباقي 6.5 على اثنين
    assert fair == 3.25
    by = {r['name']: r for r in rows}
    assert (by['أ']['lecture'], by['أ']['td'], by['أ']['tp'], by['أ']['units']) == (2, 0, 0, 3.0)
    assert (by['ب']['lecture'], by['ب']['td'], by['ب']['tp'], by['ب']['units']) == (0, 1, 1, 2.0)
    assert by['ج']['custom'] and by['ج']['share'] == 1 and by['ج']['diff'] == -1
    assert by['ب']['diff'] == -1.25
    assert free == {'lecture': 1, 'td': 1, 'tp': 0, 'units': 2.5}
    r = client.get('/api/assignments/load_report.xlsx')
    assert r.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(r.data)).active
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert values[0][0] == 'الأستاذ'
    assert ['ج', 0, 0, 0, 0, '1 *', -1] in values
    assert values[4][0] == 'مواد غير مسندة' and values[5][0] == 'المجموع' and values[5][4] == 7.5
