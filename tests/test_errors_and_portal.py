# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""سجل الأخطاء ورسائلها، حد حجم الملفات، والسداسي في بوابة الأستاذ."""
import io
import logging

from conftest import login


def _log_text():
    h = next(h for h in logging.getLogger('uniplan').handlers if getattr(h, 'baseFilename', None))
    h.flush()
    with open(h.baseFilename, encoding='utf-8') as f:
        return f.read()


def test_public_error_desktop_and_production(app):
    from app.errors import public_error
    with app.app_context():
        try:
            raise ValueError('تفاصيل تقنية داخلية')
        except ValueError as e:
            assert public_error(e) == 'تفاصيل تقنية داخلية'          # على الحاسوب: النص كما كان

        app.config['APP_MODE'] = 'production'
        with app.test_request_context('/'):
            try:
                raise ValueError('سر داخلي 123')
            except ValueError as e:
                msg = public_error(e)
        assert 'سر داخلي' not in msg
        ref = msg.rsplit(' ', 1)[-1]
        log = _log_text()
        assert f'[{ref}]' in log and 'سر داخلي 123' in log and 'Traceback' in log   # التفاصيل في السجل وحده


def test_upload_size_limit(app, hod):
    client, token, _ = hod
    app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024        # 1 ميغابايت للاختبار
    big = io.BytesIO(b'{' + b' ' * (2 * 1024 * 1024) + b'}')
    r = client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                    data={'file': (big, 'big.json')})
    assert r.status_code == 413
    assert '1' in r.json['error'] and r.json['success'] is False


def test_default_upload_limit_is_20mb(app):
    assert app.config['MAX_CONTENT_LENGTH'] == 20 * 1024 * 1024


def test_teacher_portal_shows_terms(app, hod, make_user):
    from app.database import db, Teacher
    c, token, tid = hod
    for program, term in [('teaching', 'S2'), ('exams', 'S1'), ('resit', 'S1')]:
        c.post(f'/api/terms/{program}/label', json={'year': '2026-2027', 'term': term}, headers={'X-CSRFToken': token})
    with app.app_context():
        t = Teacher(name='أستاذ', tenant_id=tid)
        db.session.add(t)
        db.session.commit()
        teacher_id = t.id
    tc = app.test_client()
    login(tc, make_user('teacher', tenant_id=tid, teacher_id=teacher_id))
    html = tc.get('/teacher').get_data(as_text=True)
    assert '2026-2027 / السداسي الثاني' in html          # الجداول الدراسية والرغبات
    assert '2026-2027 / السداسي الأول' in html           # الحراسة
    assert '2026-2027 / استدراكي السداسي الأول' in html
