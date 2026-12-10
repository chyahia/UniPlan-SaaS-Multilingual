# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""المشغّل: يتعرّف على نسخة تعمل مسبقاً، ولا يقلع على منفذ يشغله برنامج آخر."""
import socket


def test_ping_is_public_plain_text(app):
    r = app.test_client().get('/__uniplan__')
    assert r.status_code == 200 and r.data == b'UniPlan'


def test_choose_port_skips_a_foreign_program(monkeypatch):
    import sys
    import types
    # لا نستورد run الحقيقي: إنشاؤه للتطبيق يفتح قاعدة البيانات الحقيقية
    monkeypatch.setitem(sys.modules, 'run', types.ModuleType('run'))
    monkeypatch.delitem(sys.modules, 'launcher', raising=False)
    import launcher
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    s.listen(1)
    busy = s.getsockname()[1]
    try:
        monkeypatch.setattr(launcher, 'FIRST_PORT', busy)
        monkeypatch.setattr(launcher, '_is_uniplan', lambda p: False)
        port, running = launcher._choose_port()
        assert port != busy and not running
        monkeypatch.setattr(launcher, '_is_uniplan', lambda p: p == busy)
        assert launcher._choose_port() == (busy, True)
    finally:
        s.close()
