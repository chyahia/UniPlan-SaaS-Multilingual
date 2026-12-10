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


def test_stop_ends_the_search_and_keeps_the_best_solution(app, hod, monkeypatch):
    """زر الإيقاف: ينتهي البحث مبكراً ويُحفظ أفضل حل وُجد ويُعرض."""
    import time
    _, _, tid = hod
    import app.resit_tasks as rt
    import app.resit_solver as rs
    saved = {}
    calls = []
    real_build = rs.build_teacher_focused_schedule

    def fake_build(db, subs, randomize=False, destruction_rate=0):
        calls.append(1)
        if len(calls) == 3:
            with store.lock:
                store.status[f"stop_{tid}"] = True      # المستخدم ضغط «إيقاف»
        time.sleep(0.3)
        return {'d1': {'08:00': {'L1': {'subject': 'S', 'subject_teachers': [], 'rooms': {}}}}}, [], 0
    monkeypatch.setattr(rs, 'build_teacher_focused_schedule', fake_build)
    monkeypatch.setattr(rt, 'load_full_db', lambda **k: {'subjects': [], 'teachers': [], 'schedule': {'d1': [{'time': '08:00'}]}})
    monkeypatch.setattr(rt, 'update_complex_state', lambda key, val, **k: saved.__setitem__(key, val))
    with store.lock:
        store.status[f"running_{tid}"] = True
        store.status[f"stop_{tid}"] = False
        store.status[f"done_{tid}"] = None
    started = time.time()
    with app.app_context():
        assert rt.execute_resit_distribution(tid, 60, 20, 'teacher')['status'] == 'done'
    assert time.time() - started < 10                  # لم يُكمل الستين ثانية
    assert saved['final_schedule']                     # أفضل حل محفوظ
    running, done = _flags(tid)
    assert running is False and done == []
    monkeypatch.setattr(rs, 'build_teacher_focused_schedule', real_build)


def test_stop_route_asks_the_search_to_stop(app, hod):
    c, tok, tid = hod
    with store.lock:
        store.status[f"running_{tid}"] = True
        store.status[f"stop_{tid}"] = False
        store.status[f"done_{tid}"] = None
    try:
        c.post('/resit_exams/stop_solver', headers={'X-CSRFToken': tok})
        with store.lock:
            assert store.status[f"stop_{tid}"] is True and store.status[f"done_{tid}"] is None
    finally:
        with store.lock:
            store.status[f"running_{tid}"] = False
