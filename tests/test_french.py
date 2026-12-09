"""واجهة اللغة الفرنسية: الكتالوج مكتمل، والصفحات تُعرض من اليسار إلى اليمين."""
import os
import re

import pytest
from babel.messages.pofile import read_po

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PO = os.path.join(ROOT, 'translations', 'fr', 'LC_MESSAGES', 'messages.po')
PLACEHOLDER = re.compile(r'\{[^{}]*\}|%\(\w+\)s|%%')
# رموز تبقى بالعربية لأن الشيفرة تطابقها داخل أسماء المواد
DATA_TOKENS = ('[أم]', '[أت]', '[مح]')


def _catalog():
    with open(PO, 'rb') as f:
        return read_po(f)


def test_french_catalog_complete_and_consistent():
    cat = _catalog()
    msgs = [m for m in cat if m.id]
    assert msgs and all(m.string for m in msgs)
    assert not any(m.fuzzy for m in msgs)
    for m in msgs:
        # كل متغير في النص العربي موجود في الترجمة (والعكس)
        a = sorted(x for x in PLACEHOLDER.findall(m.id) if x != '%%')
        b = sorted(x for x in PLACEHOLDER.findall(m.string) if x != '%%')
        assert a == b, m.id
        for tok in DATA_TOKENS:
            if m.id.strip() == tok:
                assert m.string.strip() == tok


@pytest.mark.parametrize('path', ['/teaching', '/exams/', '/resit_exams/'])
def test_pages_render_in_french(hod, path):
    client, _, _ = hod
    client.get('/set_lang/fr')
    r = client.get(path, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'dir="ltr"' in html
    assert re.search(r'lang="fr"|Français|Enseignant|enseignant', html)


def test_algorithm_language_french():
    from app.services import algorithms
    try:
        algorithms.set_algorithm_language('fr')
        assert algorithms._('ثانية') == 'secondes'
    finally:
        algorithms.set_algorithm_language('ar')


@pytest.mark.parametrize('path', ['/teaching', '/exams/', '/resit_exams/generate_schedule'])
def test_no_export_language_selector(hod, path):
    """لغة التصدير تتبع لغة الواجهة، فلا يوجد اختيار منفصل لها."""
    client, _, _ = hod
    r = client.get(path, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'export_lang' not in html and 'quick-export-lang' not in html
