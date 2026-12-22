"""التراجع في الجداول الدراسية: نسخ الجدول الحالي قبل كل تغيير."""
import json


def _lec(t, room='R1'):
    return {'id': 1, 'name': 'م', 'teacher_name': t, 'room': room}


def test_set_current_undo_and_published(app, hod):
    client, token, tid = hod
    h = {'X-CSRFToken': token}
    cur = client.get('/api/schedule/current').json
    assert cur['success'] is False and cur['undo_count'] == 0
    a = {'L1': [[[_lec('أ')]]]}
    b = {'L1': [[[_lec('ب')]]]}
    assert client.post('/api/schedule/set', json={'schedule': a}, headers=h).json['undo_count'] == 0
    r = client.post('/api/schedule/set', json={'schedule': b, 'label': 'نقل حصة يدوياً'}, headers=h).json
    assert r['undo_count'] == 1 and r['undo_label'] == 'نقل حصة يدوياً'
    assert client.get('/api/schedule/current').json['schedule'] == b
    from app.database import db, Setting
    with app.app_context():
        db.session.add(Setting(key='published_levels', value=json.dumps({'schedule': b, 'days': [], 'slots': []}), tenant_id=tid))
        db.session.add(Setting(key='published_schedule', value='{}', tenant_id=tid))
        db.session.add(Setting(key='is_published', value='true', tenant_id=tid))
        db.session.commit()
    u = client.post('/api/schedule/undo', json={}, headers=h).json
    assert u['success'] and u['schedule'] == a and u['undone_label'] == 'نقل حصة يدوياً'
    assert u['published_updated'] is True and u['undo_count'] == 0
    with app.app_context():
        assert json.loads(Setting.query.filter_by(key='published_levels', tenant_id=tid).first().value)['schedule'] == a
    assert client.post('/api/schedule/undo', json={}, headers=h).status_code == 404


def test_history_limit_and_excluded_from_backup_and_archive(app, hod):
    client, token, tid = hod
    h = {'X-CSRFToken': token}
    from app.services.schedule_history import HISTORY_LIMIT
    for i in range(HISTORY_LIMIT + 3):
        client.post('/api/schedule/set', json={'schedule': {'L': [[[_lec(str(i))]]]}}, headers=h)
    assert client.get('/api/schedule/current').json['undo_count'] == HISTORY_LIMIT
    backup = client.get('/api/backup/export')
    text = backup.get_data(as_text=True)
    assert backup.status_code == 200 and 'schedule_result_history' not in text
    from app.terms import teaching_snapshot
    with app.app_context():
        assert all(s['key'] != 'schedule_result_history' for s in teaching_snapshot(tid)['settings'])
