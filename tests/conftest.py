# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
إعداد مشترك للاختبارات
=====================
كل اختبار يعمل على قاعدة بيانات مؤقتة فارغة (لا تُمسّ قاعدة البيانات الحقيقية)،
وبوضع الحاسوب (بدون Celery ولا Redis).

التشغيل من مجلد المشروع:
    python -m pytest            (أو: python -m pytest -q)
"""
import os
import sys
import json
import itertools

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')

PASSWORD = 'Passw0rd!test'
_counter = itertools.count(1)


def load_fixture(name):
    with open(os.path.join(FIXTURES, name), encoding='utf-8') as f:
        return json.load(f)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_MODE', 'desktop')
    monkeypatch.setenv('DATABASE_URL', 'sqlite:///' + str(tmp_path / 'test.db').replace('\\', '/'))
    from app import create_app
    application = create_app()
    application.testing = True
    # كل تثبيت حقيقي فيه مدير عام بعد الإعداد الأول؛ بدونه يحوّل الدخول إلى صفحة الإعداد
    from werkzeug.security import generate_password_hash
    from app.database import db, User
    with application.app_context():
        db.session.add(User(username=unique('root'), password_hash=generate_password_hash(PASSWORD), role='super_admin'))
        db.session.commit()
    yield application
    from app.database import db
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def unique(prefix):
    """أسماء مستخدمين فريدة (قفل محاولات الدخول مشترك بين الاختبارات)."""
    return f"{prefix}_{next(_counter)}"


@pytest.fixture
def make_tenant(app):
    def _make(name=None, has_teaching=True, has_exams=True):
        from app.database import db, Tenant
        with app.app_context():
            t = Tenant(name=name or unique('قسم'), has_teaching=has_teaching, has_exams=has_exams)
            db.session.add(t)
            db.session.commit()
            return t.id
    return _make


@pytest.fixture
def make_user(app):
    def _make(role, tenant_id=None, teacher_id=None, username=None):
        from werkzeug.security import generate_password_hash
        from app.database import db, User
        username = username or unique(role)
        with app.app_context():
            db.session.add(User(username=username, password_hash=generate_password_hash(PASSWORD),
                                role=role, tenant_id=tenant_id, teacher_id=teacher_id))
            db.session.commit()
        return username
    return _make


def csrf_token(client):
    """الرمز الحالي في الجلسة، ويُنشأ إن لم يوجد (كما تفعل أي صفحة HTML)."""
    import secrets
    with client.session_transaction() as s:
        if '_csrf_token' not in s:
            s['_csrf_token'] = secrets.token_urlsafe(32)
        return s['_csrf_token']


def login(client, username, password=PASSWORD):
    """يسجل الدخول ويعيد رمز الحماية الجديد."""
    r = client.post('/login', json={'username': username, 'password': password},
                    headers={'X-CSRFToken': csrf_token(client)})
    assert r.status_code == 200 and r.json['success'], r.get_data(as_text=True)
    return csrf_token(client)  # الجلسة جديدة بعد الدخول، فالرمز جديد أيضاً


@pytest.fixture
def hod(app, make_tenant, make_user):
    """رئيس قسم مسجل الدخول: يعيد (client, token, tenant_id)."""
    tid = make_tenant()
    user = make_user('tenant_admin', tenant_id=tid)
    client = app.test_client()
    token = login(client, user)
    return client, token, tid
