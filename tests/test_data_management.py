# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""النسخ الاحتياطي والاستعادة، وتعديل الأسماء في الاستدراكي."""
import io
import json

from conftest import load_fixture


def _exam_snapshot(backup):
    ids = {s['old_id']: (s['name'], tuple(sorted(s['level_names']))) for s in backup['subjects']}
    return {
        'subjects': sorted(ids.values()),
        'teachers': sorted((t['name'], tuple(sorted(ids[i] for i in t['subject_ids']))) for t in backup['teachers']),
        **{k: sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in backup[k])
           for k in ['settings', 'rooms', 'levels', 'days', 'level_rooms']},
    }


def test_exams_backup_round_trip(hod):
    client, token, _ = hod
    fixture = load_fixture('exams.json')
    assert client.post('/exams/api/restore', json=fixture, headers={'X-CSRFToken': token}).json['success']

    first = client.get('/exams/api/backup')
    assert first.status_code == 200
    b1 = json.loads(first.data)
    # مادة واحدة على الأقل مرتبطة بأكثر من مستوى، ويجب أن يبقى ذلك بعد الاستعادة
    assert any(len(s['level_names']) > 1 for s in b1['subjects'])

    assert client.post('/exams/api/restore', json=b1, headers={'X-CSRFToken': token}).json['success']
    b2 = json.loads(client.get('/exams/api/backup').data)
    assert _exam_snapshot(b1) == _exam_snapshot(b2)


def test_exams_restore_accepts_old_format(hod):
    client, token, _ = hod
    fixture = load_fixture('exams.json')
    old = dict(fixture)
    old['subjects'] = [{'name': s['name'], 'level_name': s['level_name']} for s in fixture['subjects']]
    old['teachers'] = [{'name': t['name'], 'subjects': t['subjects']} for t in fixture['teachers']]
    assert client.post('/exams/api/restore', json=old, headers={'X-CSRFToken': token}).json['success']
    b = json.loads(client.get('/exams/api/backup').data)
    assert len(b['subjects']) == len(fixture['subjects'])
    assert sum(len(t['subject_ids']) for t in b['teachers']) == sum(len(t['subjects']) for t in fixture['teachers'])


def test_teaching_backup_round_trip(hod):
    client, token, _ = hod
    fixture = load_fixture('teaching.json')

    def upload(data):
        return client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                           data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'b.json')})

    assert upload(fixture).status_code == 200
    b1 = json.loads(client.get('/api/backup/export').data)
    assert upload(b1).status_code == 200
    b2 = json.loads(client.get('/api/backup/export').data)

    def snap(b):
        tname = {t['old_id']: t['name'] for t in b['teachers']}
        return (sorted(t['name'] for t in b['teachers']),
                sorted((c['name'], tname.get(c['old_teacher_id']), tuple(sorted(c['level_names']))) for c in b['courses']),
                sorted((s['key'], s['value']) for s in b['settings']))
    assert snap(b1) == snap(b2)
    assert len(b1['courses']) == len(fixture['courses'])


# ---------- الاستدراكي: تعديل اسم المستوى والمادة ----------
def _resit_state(app, tid):
    from app.database import ResitExamData
    with app.app_context():
        return ResitExamData.query.filter_by(tenant_id=tid).first().db_dict


def _seed_resit(app, tid):
    from app.database import db, ResitExamData
    data = load_fixture('resit.json')
    with app.app_context():
        db.session.add(ResitExamData(tenant_id=tid, db_dict=data))
        db.session.commit()
    return data


def test_resit_rename_level_updates_everything(app, hod):
    client, token, tid = hod
    data = _seed_resit(app, tid)
    old = next(l for l in data['levels']
               if l in data['level_rooms'] and any(s['level'] == l for s in data['subjects']))
    new = old + ' (معدل)'
    r = client.post('/resit_exams/manage_data', headers={'X-CSRFToken': token},
                    data={'action': 'edit_level', 'old_name': old, 'new_name': new})
    assert r.status_code == 302

    st = _resit_state(app, tid)
    assert new in st['levels'] and old not in st['levels']
    assert not any(s['level'] == old for s in st['subjects'])
    assert new in st['level_rooms'] and old not in st['level_rooms']
    all_assignments = [s for subs in st['teacher_subjects'].values() for s in subs]
    assert not any(s.endswith(f" ({old})") for s in all_assignments)
    assert not any(old in pair for pair in st['constraints'].get('incompatible_levels', []))


def test_resit_rename_subject_updates_assignments(app, hod):
    client, token, tid = hod
    data = _seed_resit(app, tid)
    teacher, subs = next((t, s) for t, s in data['teacher_subjects'].items() if s)
    sub = next(s for s in data['subjects'] if f"{s['name']} ({s['level']})" in subs)
    new = sub['name'] + ' - جديد'
    client.post('/resit_exams/manage_data', headers={'X-CSRFToken': token},
                data={'action': 'edit_subject', 'old_name': sub['name'], 'level_name': sub['level'], 'new_name': new})

    st = _resit_state(app, tid)
    assert any(s['name'] == new and s['level'] == sub['level'] for s in st['subjects'])
    assert f"{new} ({sub['level']})" in st['teacher_subjects'][teacher]
    assert f"{sub['name']} ({sub['level']})" not in st['teacher_subjects'][teacher]


def test_resit_rename_refuses_existing_name(app, hod):
    client, token, tid = hod
    data = _seed_resit(app, tid)
    a, b = data['levels'][0], data['levels'][1]
    client.post('/resit_exams/manage_data', headers={'X-CSRFToken': token},
                data={'action': 'edit_level', 'old_name': a, 'new_name': b})
    st = _resit_state(app, tid)
    assert a in st['levels'] and st['levels'].count(b) == 1
