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


# ---------------------------------------------------------------- الإغلاق بإغلاق النافذة

class _Proc:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


def _fresh(now=0.0):
    from app import desktop_lifecycle as dl
    dl._reset(now)
    return dl


def test_open_window_keeps_running():
    dl = _fresh()
    assert not dl.should_shutdown(now=10_000, window=(_Proc(True), 0.0), busy=False)


def test_closed_window_stops_after_short_grace():
    dl = _fresh()
    win = (_Proc(False), 0.0)
    assert not dl.should_shutdown(now=100, window=win, busy=False)          # لحظة الإغلاق
    assert not dl.should_shutdown(now=100 + dl.SHORT_GRACE - 1, window=win, busy=False)  # تحديث الصفحة محتمل
    assert dl.should_shutdown(now=100 + dl.SHORT_GRACE, window=win, busy=False)


def test_running_generation_is_never_cut():
    dl = _fresh()
    win = (_Proc(False), 0.0)
    dl.should_shutdown(now=100, window=win, busy=False)
    assert not dl.should_shutdown(now=10_000, window=win, busy=True)


def test_another_page_after_closing_switches_to_heartbeat():
    dl = _fresh()
    win = (_Proc(False), 0.0)
    dl.should_shutdown(now=100, window=win, busy=False)
    dl.ping(now=105)                                    # صفحة أخرى ما زالت مفتوحة
    assert not dl.should_shutdown(now=130, window=win, busy=False)
    assert not dl.should_shutdown(now=105 + dl.LONG_TIMEOUT - 1, window=win, busy=False)
    assert dl.should_shutdown(now=105 + dl.LONG_TIMEOUT, window=win, busy=False)


def test_default_browser_uses_heartbeat_only():
    dl = _fresh()
    dl.ping(now=50)
    assert not dl.should_shutdown(now=50 + dl.LONG_TIMEOUT - 1, window=(None, None), busy=False)
    assert dl.should_shutdown(now=50 + dl.LONG_TIMEOUT, window=(None, None), busy=False)


def test_window_that_handed_off_is_not_trusted():
    dl = _fresh()
    win = (_Proc(False), 99.0)                          # أُغلقت بعد ثانية من فتحها
    assert not dl.should_shutdown(now=100, window=win, busy=False)
    assert not dl.should_shutdown(now=100 + dl.SHORT_GRACE, window=win, busy=False)


def test_heartbeat_route_and_script_injection(app, monkeypatch):
    from app import desktop_lifecycle as dl
    c = app.test_client()
    assert c.get('/__alive').status_code == 204
    assert b'/__alive' not in c.get('/login').data           # غير مفعّل: لا نبضة (السحابة والاختبارات)
    monkeypatch.setitem(dl._state, 'enabled', True)
    assert b'/__alive' in c.get('/login').data


def test_reopened_window_is_watched_again(monkeypatch):
    import subprocess
    import sys
    from app import browser_launcher
    dl = _fresh()
    monkeypatch.setattr(browser_launcher, '_browser_process', None)
    win = (_Proc(False), 0.0)
    dl.should_shutdown(now=100, window=win, busy=False)       # أُغلقت النافذة الأولى
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    try:
        dl.adopt_window(p.pid, now=105)                       # المشغّل الجديد بلّغ بنافذته
        assert not dl.should_shutdown(now=10_000, busy=False)  # مفتوحة: لا إغلاق مهما طال
        p.kill()
        p.wait()
        assert not dl.should_shutdown(now=20_000, busy=False)  # لحظة إغلاقها
        assert dl.should_shutdown(now=20_000 + dl.SHORT_GRACE, busy=False)  # المهلة القصيرة عادت
    finally:
        if p.poll() is None:
            p.kill()


def test_launcher_check_counts_as_a_heartbeat(app):
    dl = _fresh(now=0.0)
    app.test_client().get('/__uniplan__')
    assert dl._state['last_ping'] is not None


def test_adopt_route_only_when_enabled(app, monkeypatch):
    from app import desktop_lifecycle as dl
    c = app.test_client()
    assert c.get('/__uniplan__/window?pid=1').status_code == 404
    monkeypatch.setitem(dl._state, 'enabled', True)
    monkeypatch.setattr(dl, 'adopt_window', lambda pid: None)
    assert c.get('/__uniplan__/window?pid=x').status_code == 400
    assert c.get('/__uniplan__/window?pid=123').status_code == 204


def test_shutdown_asks_again_while_a_generation_runs(app, hod, monkeypatch):
    from app.memory_logger import store
    client, token, _tid = hod
    monkeypatch.setitem(store.status, 'probe-run', True)
    r = client.post('/shutdown', json={}, headers={'X-CSRFToken': token})
    # لا إيقاف: الخادم يطلب تأكيداً لأن توليداً يعمل
    assert r.json['busy'] is True and r.json['success'] is False
