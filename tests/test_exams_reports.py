# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""الحراسة: التصدير المبسط، والتوالي حسب التقويم، والأنماط المستهدفة بالاسم."""
import io
import json

from docx import Document

from test_engines import exams_tenant  # noqa: F401 (fixture)
from test_exams_algorithm import _run, _set


def _schedule(app, tid):
    res, _logs = _run(app, tid, ['lns'], {'lnsIter': '5', 'lnsDestroy': '20'})
    assert res['success'], res
    return res


def test_simplified_export_has_no_guards_and_lists_level_rooms(app, hod, exams_tenant):
    client, token, _t = hod
    tid, data = exams_tenant
    res = _schedule(app, tid)
    r = client.post('/exams/api/export/word/simplified?lang=ar', json=res['schedule'], headers={'X-CSRFToken': token})
    assert r.status_code == 200
    doc = Document(io.BytesIO(r.data))
    sec = doc.sections[0]
    assert sec.page_width > sec.page_height                      # أفقية
    text = '\n'.join(c.text for tb in doc.tables for row in tb.rows for c in row.cells)
    guards = {g for d in res['schedule'].values() for s in d.values() for e in s for g in e.get('guards', [])}
    owners = {t['name'] for t in data['teachers'] if t.get('subjects') or t.get('subject_ids')}
    assert not (guards - owners) & set(text.split('\n'))          # لا حراس (إلا من كان صاحب مادة)
    assert all(tb.rows[0].cells[-1].text == 'قاعات الامتحان' for tb in doc.tables)
    level_rooms = {lr['level_name']: lr['rooms'] for lr in data['level_rooms']}
    first = doc.tables[0]
    level = doc.paragraphs[[i for i, p in enumerate(doc.paragraphs) if p.text.startswith('جدول امتحانات')][0]].text.split(': ', 1)[1]
    assert first.rows[1].cells[-1].text.split('\n') == level_rooms[level]
    # كل مستوى في الجدول له جدوله (المواد المشتركة تظهر في جدول كل مستوى من مستوياتها)
    levels = {lv.strip() for d in res['schedule'].values() for s in d.values() for e in s for lv in e['level'].split(' + ')}
    assert len(doc.tables) == len(levels)


def test_consecutive_mode_calendar_vs_exam_days():
    from app.services.exams_algorithms import build_date_map, is_assignment_valid
    dates = ['2027-01-07', '2027-01-10']           # الخميس ثم الأحد
    exam = {'date': '2027-01-10', 'time': '09:00-10:30', 'halls': [], 'guards': []}
    done = {'أ': [{'date': '2027-01-07', 'time': '09:00-10:30'}]}
    for mode, ok in (('exam_days', True), ('calendar', False)):
        settings = {'dutyPatterns': {'أ': 'consecutive_strict'}, 'maxShifts': '0', 'maxLargeHallShifts': '0',
                    'consecutiveMode': mode}
        dm = build_date_map(dates, settings)
        assert is_assignment_valid('أ', exam, done, {}, settings, dm) is ok, mode


def _prof_stats(schedule, guards_large):
    stats = {}
    for d in schedule.values():
        for s in d.values():
            for e in s:
                need = guards_large * sum(1 for h in e.get('halls', []) if h.get('type') == 'كبيرة')
                gl = [g for g in e.get('guards', []) if g != '**نقص**']
                for i, g in enumerate(gl):
                    st = stats.setdefault(g, [0, 0])
                    st[0 if i < need else 1] += 1
    return stats


def test_named_targets_parsing_and_cost():
    from app.services.exams_algorithms import named_targets, calculate_cost
    settings = {'enableCustomTargets': True, 'customTargetPatterns': [{'large': 1, 'other': 1, 'count': 1}],
                'professorTargets': {'أ': '1-1', 'ب': '9-9', 'ج': 'x'}}
    assert named_targets(settings) == {'أ': (1, 1)}            # نمط غير معرَّف أو تالف يُهمل
    assert named_targets({**settings, 'enableCustomTargets': False}) == {}
    exam = lambda d, guards: {'date': d, 'time': '09:00-10:30', 'subject': 's', 'level': 'l', 'professor': 'x',
                              'halls': [{'name': 'ق1', 'type': 'صغيرة'}], 'guards': guards}
    good = {'2027-01-03': {'09:00-10:30': [exam('2027-01-03', ['أ'])]}}
    base = {**settings, 'guardsLargeHall': 1, 'dutyPatterns': {'أ': 'unlimited', 'ب': 'unlimited'}}
    with_target = calculate_cost(good, base, ['أ', 'ب'], base['dutyPatterns'], {'2027-01-03': 0})
    without = calculate_cost(good, {**base, 'professorTargets': {}}, ['أ', 'ب'], base['dutyPatterns'], {'2027-01-03': 0})
    # «أ» حرس 0+1 والمطلوب 1+1: يُحسب عليه بعينه
    assert with_target[2] > 0 and with_target[3] > without[3]


def test_generation_respects_named_target(app, exams_tenant):
    tid, data = exams_tenant
    prof = sorted(t['name'] for t in data['teachers'])[0]
    _set(app, tid, professorTargets={prof: '1-4'})
    res = _schedule(app, tid)
    stats = _prof_stats(res['schedule'], 4)
    got = tuple(stats.get(prof, [0, 0]))
    soft = '\n'.join(res['violations']['soft'])
    print('\nNAMED', prof, got, ('نمط مستهدف' in soft))
    assert got == (1, 4) or 'نمط مستهدف' in soft
    assert got[0] <= 1                                           # لا يتجاوز عدد الكبيرة في نمطه


def test_guard_hall_follows_position_large_first():
    from app.routes.exams_routes.exams_export import guard_hall
    exam = {'halls': [{'name': 'ق1', 'type': 'صغيرة'}, {'name': 'مدرج', 'type': 'كبيرة'}, {'name': 'م1', 'type': 'متوسطة'}],
            'guards': ['أ', 'ب', 'ج', 'د', 'هـ']}
    per = {'كبيرة': 2, 'متوسطة': 2, 'صغيرة': 1}
    assert [guard_hall(exam, g, per) for g in exam['guards']] == ['مدرج', 'مدرج', 'م1', 'م1', 'ق1']
    assert guard_hall(exam, 'غيره', per) is None


def test_profs_word_shows_each_guard_room(app, hod, exams_tenant):
    client, token, _t = hod
    tid, _data = exams_tenant
    res = _schedule(app, tid)
    r = client.post('/exams/api/export/word/all-profs?lang=ar', json=res['schedule'], headers={'X-CSRFToken': token})
    assert r.status_code == 200
    text = '\n'.join(c.text for tb in Document(io.BytesIO(r.data)).tables for row in tb.rows for c in row.cells)
    halls = {h['name'] for d in res['schedule'].values() for s in d.values() for e in s for h in e.get('halls', [])}
    lines = [l for l in text.split('\n') if l.startswith('القاعة:')]
    assert lines and all(l.split(':', 1)[1].strip() in halls for l in lines)
    r2 = client.post('/exams/api/export/word/all-profs-anonymous?lang=ar', json=res['schedule'], headers={'X-CSRFToken': token})
    if r2.status_code == 200:   # المبسط يبقى كما هو
        text2 = '\n'.join(c.text for tb in Document(io.BytesIO(r2.data)).tables for row in tb.rows for c in row.cells)
        assert not any(l.startswith('القاعة:') for l in text2.split('\n'))
