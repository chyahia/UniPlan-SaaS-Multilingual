# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""خوارزمية LNS في الجداول الدراسية: النسخ السريع للجدول."""


def test_copy_grid_copies_lists_and_shares_lectures():
    from app.services.algorithms import _copy_grid
    lec = {'id': 1, 'name': 'م', 'teacher_name': 'أ', 'room': 'ق'}
    sol = {'L1': [[[lec], []], [[], []]]}
    cp = _copy_grid(sol)
    cp['L1'][0][0].clear()
    cp['L1'][1][1].append({'id': 2})
    assert sol == {'L1': [[[lec], []], [[], []]]}      # الأصل لم يتغير
    assert _copy_grid(sol)['L1'][0][0][0] is lec        # العنصر نفسه مشترك (لا يُعدَّل في مكانه)



def test_repair_penalty_mirrors_the_cost_constraints():
    from app.services.algorithms import _make_repair_penalty
    ts = {'أ': {(0, 0), (1, 1)}, 'ب': {(2, 0)}, 'ج': {(0, 2)}}
    sev = {'last_slot': 'medium', 'max_sessions': 'low', 'distribution': 'high', 'non_sharing_days': 'hard',
           'teacher_pairs': 'low', 'saturday_work': 'disabled'}
    pen = _make_repair_penalty({'أ': {'distribution_rule': 'يومان متتاليان'}}, {}, 'allowed', [('أ', 'ب')], [('أ', 'ج')],
                               {'أ': 'last_2'}, 2, 5, sev, set(), {}, ts)
    assert pen('أ', 1, 2) == 0                    # يوم يعمل فيه، حصة عادية
    assert pen('أ', 1, 4) == 10                   # آخر حصتين ممنوعتان عليه (متوسطة)
    assert pen('أ', 0, 1) == 0 and pen('أ', 1, 0) == 0
    assert pen('أ', 3, 1) == 20 + 20 + 1          # يوم ثالث (قاعدة يومين) + غير متتالٍ + شريكه لا يعمل فيه
    assert pen('أ', 2, 1) >= 20 + 1 - 1           # يوم ثالث، وشريكه ب يعمل فيه فلا عقوبة شراكة
    ts['أ'].add((1, 3))
    assert pen('أ', 1, 2) == 1                    # الحصة الثالثة في اليوم تتجاوز الحد اليومي (2)
    ts['ج'] = {(4, 0)}
    assert pen('ج', 0, 1) == 100                  # أ يعمل يوم 0 وهو ممنوع من مشاركته



def test_day_shake_never_returns_a_shared_lecture_twice():
    from app.services.algorithms import _shake_by_days
    shared = [{'id': f'S{i}'} for i in range(3)]
    grid = lambda p: [[[shared[i]] for i in range(3)] + [[{'id': f'{p}{j}'}] for j in range(22)]]
    sol = {'L1': grid('a'), 'L2': grid('b')}
    for _ in range(3000):
        ids = [l['id'] for l in _shake_by_days(sol, 5, ['d0'])]
        assert len(ids) == len(set(ids))


def test_vns_keeps_shared_lectures_consistent(app, hod):
    """VNS بدورات أكثر من اختبار المحركات: كل محاضرة في وقت واحد في كل مستوياتها، ومرة واحدة في كل مستوى."""
    import io, json, random
    from collections import defaultdict, Counter
    from conftest import load_fixture
    from app.routes.generation import background_generation_task, get_log_queue
    client, token, tid = hod
    data = load_fixture('teaching.json')
    r = client.post('/api/backup/import', headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                    data={'file': (io.BytesIO(json.dumps(data, ensure_ascii=False).encode('utf-8')), 'backup.json')})
    assert r.status_code == 200
    with app.app_context():
        q = get_log_queue(tid); q.clear_logs(); q.set_running(True); q.set_stop_flag(False)
        random.seed(7)
        background_generation_task(tid, False, ['vns'], {'vns_iterations': '25', 'vns_stagnation_threshold': '15'}, 'ar')
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    res = json.loads([l for l in logs if l.startswith('DONE')][-1][4:])
    where, per_level = defaultdict(set), Counter()
    for level, grid in res['schedule'].items():
        for d, day in enumerate(grid):
            for s, slot in enumerate(day):
                for lec in slot:
                    where[lec['id']].add((d, s))
                    per_level[(level, lec['id'])] += 1
    assert all(len(w) == 1 for w in where.values())
    assert all(c == 1 for c in per_level.values())
