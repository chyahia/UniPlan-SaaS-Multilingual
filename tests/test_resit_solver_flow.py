"""تشغيل التوزيع الاستدراكي على الحاسوب: نقرة مزدوجة، الإيقاف، والفشل."""
from app.memory_logger import store


def _flags(tid):
    with store.lock:
        return (store.status.get(f"running_{tid}"), store.status.get(f"done_{tid}"))


def test_second_start_is_refused_while_running(app, hod):
    c, tok, tid = hod
    with store.lock:
        store.status[f"running_{tid}"] = True
    try:
        r = c.post('/resit_exams/start_solver', headers={'X-CSRFToken': tok}, json={'duration': 5})
        assert r.status_code == 409
    finally:
        with store.lock:
            store.status[f"running_{tid}"] = False


def test_failure_clears_running_flag(app, hod, monkeypatch):
    _, _, tid = hod
    import app.resit_tasks as rt

    def boom(*a, **k):
        raise RuntimeError('broken data')
    monkeypatch.setattr(rt, 'run_distribution', boom)
    with store.lock:
        store.status[f"running_{tid}"] = True
        store.status[f"done_{tid}"] = None
    with app.app_context():
        rt.execute_resit_distribution(tid, 1, 20, 'teacher')
    running, done = _flags(tid)
    assert running is False and done and 'broken data' in done[0]


def test_stop_really_stops_and_saves_nothing(app, hod, monkeypatch):
    _, _, tid = hod
    import app.resit_tasks as rt
    saved = []

    def fake_run(db, duration, destruction_rate, progress_callback, is_teacher_focused):
        with store.lock:
            store.status[f"running_{tid}"] = False   # المستخدم ضغط «إيقاف»
        progress_callback(0.5, duration, 1, 0, 0)
        return {'x': 1}, []
    monkeypatch.setattr(rt, 'run_distribution', fake_run)
    monkeypatch.setattr(rt, 'update_complex_state', lambda *a, **k: saved.append(a))
    with store.lock:
        store.status[f"running_{tid}"] = True
    with app.app_context():
        assert rt.execute_resit_distribution(tid, 5, 20, 'teacher') == {'status': 'stopped'}
    assert saved == [] and _flags(tid)[0] is False
