# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""زر «مراجعة الرغبات» داخل المرحلة 3، وشارة الرغبات الجديدة على عنوان تبويبها."""
import json
import re


def _page(client, lang):
    with client.session_transaction() as s:
        s['lang'] = lang
    return client.get('/teaching').get_data(as_text=True)


def test_requests_button_lives_in_stage_3(hod):
    client, _token, _tid = hod
    for lang in ('ar', 'en', 'fr'):
        html = _page(client, lang)
        # لم يعد في شريط التبويبات
        assert 'class="tabs-extra-btns"' not in html
        # الزر والملخّص داخل قسم المرحلة 3، قبل المرحلة 4
        s3 = html.index('id="tab-3"')
        s4 = html.index('id="tab-4"')
        for marker in ('onclick="openRequestsModal()"', 'id="new-requests-badge"', 'id="requests-summary"'):
            pos = html.index(marker)
            assert s3 < pos < s4, (lang, marker)
        # شارة على عنوان تبويب المرحلة 3
        tab_btn = re.search(r"openTab\('tab-3', this\)\">(.*?)</button>", html, re.S).group(1)
        assert 'tab3-requests-badge' in tab_btn
        # إغلاق النافذة يحدّث صفحة الإسناد
        assert 'onclick="closeRequestsModal()"' in html


def test_summary_strings_are_translated(hod):
    client, _token, _tid = hod
    for lang, text in (('en', 'Submitted requests: __N__'), ('fr', 'Vœux soumis : __N__'),
                       ('ar', 'رغبات مقدَّمة: __N__')):
        html = _page(client, lang)
        m = re.search(r"let t = (\".*?\")\.replace", html)
        assert m, lang
        assert json.loads(m.group(1)) == text
