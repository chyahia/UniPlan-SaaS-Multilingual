# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""استبدال حارس بعد التوليد (السداسية)."""
import json

from test_engines import exams_tenant  # noqa: F401 (fixture)
from test_exams_algorithm import _run


def _generate(app, tid):
    from app.routes.exams_routes.exams_generation import save_last_generation
    res, _logs = _run(app, tid, ['lns'], {'lnsIter': '5', 'lnsDestroy': '20'})
    assert res['success'], res
    return res


def _last(app, tid):
    from app.database import ExamSetting
    with app.app_context():
        row = ExamSetting.query.filter_by(key='last_exam_generation', tenant_id=tid).first()
        return json.loads(row.value)


def _first_guarded(schedule):
    for date, slots in sorted(schedule.items()):
        for time, exams in sorted(slots.items()):
            for e in exams:
                for i, g in enumerate(e.get('guards', [])):
                    if g != '**نقص**':
                        return date, time, e, i
    raise AssertionError('no guard')


def test_candidates_exclude_busy_and_are_ranked(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    res = _generate(app, tid)
    date, time, exam, idx = _first_guarded(res['schedule'])
    r = client.post('/exams/api/replace-guard/candidates', json={'uuid': exam['uuid'], 'index': idx},
                    headers={'X-CSRFToken': token})
    assert r.status_code == 200 and r.json['success'], r.get_data(as_text=True)
    out = r.json
    assert out['old'] == exam['guards'][idx] and out['exam']['date'] == date
    busy = {g for e in res['schedule'][date][time] for g in e.get('guards', [])}
    names = [c['name'] for c in out['candidates']]
    assert names and not busy & set(names)
    keys = [(len(c['errors']), not c['same_day'], c['workload']) for c in out['candidates']]
    assert keys == sorted(keys)


def test_replace_updates_schedule_stats_log_and_published(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    res = _generate(app, tid)
    assert client.post('/exams/api/publish', json=res['schedule'], headers={'X-CSRFToken': token}).json['success']
    date, time, exam, idx = _first_guarded(res['schedule'])
    old = exam['guards'][idx]
    cand = client.post('/exams/api/replace-guard/candidates', json={'uuid': exam['uuid'], 'index': idx},
                       headers={'X-CSRFToken': token}).json['candidates'][0]['name']
    r = client.post('/exams/api/replace-guard', json={'uuid': exam['uuid'], 'index': idx, 'old': old, 'new_guard': cand},
                    headers={'X-CSRFToken': token})
    assert r.status_code == 200 and r.json['success'], r.get_data(as_text=True)
    assert r.json['published_updated'] is True
    saved = _last(app, tid)
    e2 = [e for e in saved['schedule'][date][time] if e['uuid'] == exam['uuid']][0]
    assert e2['guards'][idx] == cand
    assert saved['replacements'][-1]['old'] == old and saved['replacements'][-1]['new'] == cand
    # الإحصائيات أُعيد حسابها من الجدول الجديد
    chart = saved['stats']['chart_data']
    i_new = chart['labels'].index(cand)
    total_new = chart['datasets'][0]['data'][i_new] + chart['datasets'][1]['data'][i_new]
    count_new = sum(g == cand for d in saved['schedule'].values() for s in d.values() for e in s for g in e['guards'])
    assert total_new == count_new
    from app.database import ExamSetting
    with app.app_context():
        pub = json.loads(ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tid).first().value)
    assert [e for e in pub[date][time] if e['uuid'] == exam['uuid']][0]['guards'][idx] == cand


def test_replace_refuses_stale_busy_and_unknown(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    res = _generate(app, tid)
    date, time, exam, idx = _first_guarded(res['schedule'])
    old = exam['guards'][idx]
    h = {'X-CSRFToken': token}
    body = {'uuid': exam['uuid'], 'index': idx}
    assert client.post('/exams/api/replace-guard', json={**body, 'old': 'غيره', 'new_guard': old}, headers=h).status_code in (400, 409)
    busy = [g for e in res['schedule'][date][time] for g in e['guards'] if g not in ('**نقص**', old)]
    if busy:
        assert client.post('/exams/api/replace-guard', json={**body, 'old': old, 'new_guard': busy[0]}, headers=h).status_code == 400
    assert client.post('/exams/api/replace-guard', json={**body, 'old': old, 'new_guard': 'لا أحد'}, headers=h).status_code == 400
    assert _last(app, tid)['schedule'][date][time] == res['schedule'][date][time]


def test_shortage_can_be_filled_by_hand(app, hod, exams_tenant):
    from app.routes.exams_routes.exams_generation import save_last_generation
    client, token, _t = hod
    tid, _data = exams_tenant
    res = _generate(app, tid)
    date, time, exam, idx = _first_guarded(res['schedule'])
    exam['guards'][idx] = '**نقص**'
    with app.app_context():
        save_last_generation(tid, res)
    out = client.post('/exams/api/replace-guard/candidates', json={'uuid': exam['uuid'], 'index': idx},
                      headers={'X-CSRFToken': token}).json
    assert out['is_shortage'] and out['removal_notes'] == []
    name = out['candidates'][0]['name']
    r = client.post('/exams/api/replace-guard', json={'uuid': exam['uuid'], 'index': idx, 'old': '**نقص**', 'new_guard': name},
                    headers={'X-CSRFToken': token})
    assert r.json['success'] and r.json['replacements'][-1]['old'] == ''
    assert client.get('/exams/api/last-generation').json['hall_guards']['كبيرة'] >= 1


def test_candidates_report_removal_and_new_errors():
    from app.services.guard_replacement import replacement_candidates
    halls = [{'name': 'ق1', 'type': 'صغيرة'}]
    schedule = {
        '2027-01-10': {'09:00-10:30': [{'uuid': 'a', 'subject': 'م1', 'level': 'ل1', 'halls': halls, 'guards': ['أ']},
                                       {'uuid': 'b', 'subject': 'م2', 'level': 'ل2', 'halls': halls, 'guards': ['ب']}]},
        '2027-01-11': {'09:00-10:30': [{'uuid': 'c', 'subject': 'م3', 'level': 'ل1', 'halls': halls, 'guards': ['أ']}]},
    }
    settings = {'dutyPatterns': {'أ': 'flexible_2_days', 'ج': 'unlimited', 'د': 'unlimited'},
                'unavailableDays': {'د': ['2027-01-10']}, 'maxShifts': '0', 'maxLargeHallShifts': '0'}
    out = replacement_candidates(schedule, settings, ['أ', 'ب', 'ج', 'د'], 'a', 0)
    assert [c['name'] for c in out['candidates']] == ['ج', 'د']        # ب مشغول في الفترة نفسها
    assert any('[أ]' in m for m in out['removal_notes'])                # أ لم يعد يحرس يومين
    assert out['candidates'][0]['errors'] == [] and out['candidates'][1]['errors']   # د غير متاح يومها


# ---------------- التراجع عن آخر تغيير ----------------
def test_undo_restores_before_replacement_and_published(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    assert client.post('/exams/api/undo-last-change', json={}, headers={'X-CSRFToken': token}).status_code == 404
    res = _generate(app, tid)
    # التوليد الأول لا سابق له: لا تراجع
    assert client.get('/exams/api/undo-info').json['undo_count'] == 0
    assert client.post('/exams/api/publish', json=res['schedule'], headers={'X-CSRFToken': token}).json['success']
    before = _last(app, tid)['schedule']
    date, time, exam, idx = _first_guarded(res['schedule'])
    old = exam['guards'][idx]
    cand = client.post('/exams/api/replace-guard/candidates', json={'uuid': exam['uuid'], 'index': idx},
                       headers={'X-CSRFToken': token}).json['candidates'][0]['name']
    r = client.post('/exams/api/replace-guard', json={'uuid': exam['uuid'], 'index': idx, 'old': old, 'new_guard': cand},
                    headers={'X-CSRFToken': token}).json
    assert r['undo_count'] == 1 and r['undo_label'] == 'استبدال حارس'
    u = client.post('/exams/api/undo-last-change', json={}, headers={'X-CSRFToken': token}).json
    assert u['success'] and u['undone_label'] == 'استبدال حارس' and u['undo_count'] == 0
    assert u['published_updated'] is True and u['schedule'] == before
    assert _last(app, tid)['schedule'] == before
    from app.database import ExamSetting
    with app.app_context():
        pub = json.loads(ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tid).first().value)
    assert pub == before


def test_undo_after_new_generation_and_history_limit(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    first = _generate(app, tid)['schedule']
    _generate(app, tid)
    info = client.get('/exams/api/undo-info').json
    assert info['undo_count'] == 1 and info['undo_label'] == 'توليد جديد'
    u = client.post('/exams/api/undo-last-change', json={}, headers={'X-CSRFToken': token}).json
    assert u['success'] and u['schedule'] == first
    from app.routes.exams_routes.exams_generation import push_generation_history, HISTORY_LIMIT
    with app.app_context():
        for _i in range(HISTORY_LIMIT + 3):
            push_generation_history(tid, 'x')
    assert client.get('/exams/api/undo-info').json['undo_count'] == HISTORY_LIMIT
    # النسخة الاحتياطية لا تحمل سجل التراجع
    from app.routes.exams_routes.exams_backup import build_exams_backup
    with app.app_context():
        assert all(s['key'] != 'last_exam_generation_history' for s in build_exams_backup(tid)['settings'])
