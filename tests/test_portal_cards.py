# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""بوابة رئيس القسم: بطاقتان، وبطاقة «حراسة الامتحانات» تقود إلى الاختيار بين السداسية والاستدراكية."""


def test_portal_has_two_cards_and_invigilation_chooser(hod):
    client, _token, _tid = hod
    html = client.get('/').get_data(as_text=True)
    assert 'href="/teaching"' in html and 'href="/invigilation"' in html
    assert 'href="/exams"' not in html and 'href="/resit_exams/"' not in html
    page = client.get('/invigilation').get_data(as_text=True)
    assert 'href="/exams"' in page and 'href="/resit_exams/"' in page
    assert 'href="/teaching"' not in page and 'href="/"' in page          # رجوع للبوابة


def test_invigilation_chooser_needs_exams_access(app, hod):
    from app.database import db, Tenant
    client, _token, tid = hod
    with app.app_context():
        Tenant.query.get(tid).has_exams = False
        db.session.commit()
    r = client.get('/invigilation')
    assert r.status_code == 302 and r.headers['Location'].endswith('/')


def test_programs_link_back_to_the_chooser(hod):
    client, _token, _tid = hod
    assert "/invigilation" in client.get('/exams').get_data(as_text=True)
    assert 'href="/invigilation"' in client.get('/resit_exams/').get_data(as_text=True)
