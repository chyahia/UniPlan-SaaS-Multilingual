# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""بوابة رئيس القسم: بطاقتان، وبطاقة «حراسة الامتحانات» بزرين (السداسية والاستدراكية)."""
import re


def _cards(html):
    return re.findall(r'class="system-card[^"]*"', html)


def test_portal_has_two_cards_with_two_invigilation_buttons(hod):
    client, _token, _tid = hod
    html = client.get('/').get_data(as_text=True)
    assert len(_cards(html)) == 2
    assert 'href="/teaching"' in html
    assert 'class="dual-btn semester"' in html and 'href="/exams"' in html
    assert 'class="dual-btn resit"' in html and 'href="/resit_exams/"' in html


def test_locked_invigilation_card_without_exams_access(app, hod):
    from app.database import db, Tenant
    client, _token, tid = hod
    with app.app_context():
        Tenant.query.get(tid).has_exams = False
        db.session.commit()
    html = client.get('/').get_data(as_text=True)
    assert len(_cards(html)) == 2
    assert 'href="/exams"' not in html and 'href="/resit_exams/"' not in html
