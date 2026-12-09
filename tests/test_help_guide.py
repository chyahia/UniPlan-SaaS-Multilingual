"""دليل الاستخدام: صفحة عامة، صورها وملف PDF موجودة، والروابط إليها في الواجهات."""
import os
import re

from conftest import login


def test_help_page_is_public_and_complete(app):
    client = app.test_client()
    r = client.get('/help')
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    for anchor in ('quick', 'roles', 'teaching', 'exams', 'resit', 'cycle', 'teacher', 'superadmin', 'faq'):
        assert f'id="{anchor}"' in page
    static = os.path.join(app.root_path, 'static')
    images = re.findall(r'/static/(help/img/[^"]+\.webp)', page)
    assert len(images) >= 30
    assert 'window.print()' in page          # نسخة PDF من الطباعة، لا ملف مخزّن
    for rel in images:
        assert os.path.isfile(os.path.join(static, rel)), rel
        assert client.get('/static/' + rel).status_code == 200


def test_help_follows_the_interface_language(app):
    client = app.test_client()
    client.get('/set_lang/en')
    page = client.get('/help').get_data(as_text=True)
    assert 'UniPlan User Guide' in page and 'dir="ltr"' in page
    images = re.findall(r'/static/(help/img/en/[^"]+\.webp)', page)
    assert len(images) >= 30
    for rel in images:
        assert client.get('/static/' + rel).status_code == 200
    client.get('/set_lang/fr')
    page = client.get('/help').get_data(as_text=True)
    assert "Guide d'utilisation de UniPlan" in page and 'lang="fr"' in page
    images = re.findall(r'/static/(help/img/fr/[^"]+\.webp)', page)
    assert len(images) >= 30
    for rel in images:
        assert client.get('/static/' + rel).status_code == 200
    client.get('/set_lang/ar')
    assert 'دليل استخدام منصة UniPlan' in client.get('/help').get_data(as_text=True)


def test_help_links_in_every_interface(app, hod, make_user):
    client, _, tid = hod
    assert 'href="/help"' in client.get('/').get_data(as_text=True)
    assert 'href="/help#teaching"' in client.get('/teaching').get_data(as_text=True)
    assert 'href="/help#exams"' in client.get('/exams/').get_data(as_text=True)
    assert 'href="/help#resit"' in client.get('/resit_exams/').get_data(as_text=True)
    assert 'href="/help"' in app.test_client().get('/login').get_data(as_text=True)
    sa = app.test_client()
    login(sa, make_user('super_admin'))
    assert 'href="/help#superadmin"' in sa.get('/super_admin').get_data(as_text=True)


def test_old_quick_help_item_removed(hod):
    client, _, _ = hod
    for url in ('/exams/', '/resit_exams/'):
        page = client.get(url).get_data(as_text=True)
        assert 'id="help-button"' not in page and 'id="helpModal"' not in page
