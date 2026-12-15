# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""استبدال حارس في جدول الحراسة السداسية بعد التوليد، دون إعادة التوليد.

يُقترح البدلاء بمحاكاة الاستبدال على الجدول نفسه وفحصه بتقرير الأخطاء:
ما يظهر من أخطاء صارمة أو ملاحظات مرنة جديدة يُنسب إلى البديل.
موضع الحارس في قائمة حراس الامتحان يحدد قاعته (الكبيرة أولاً)، فيأخذ البديل موضعه نفسه.
"""
import copy
from collections import Counter

from app.services.exams_algorithms import generate_violation_report

SHORTAGE = '**نقص**'


def iter_exams(schedule):
    for date, slots in (schedule or {}).items():
        for time, exams in (slots or {}).items():
            for exam in exams or []:
                yield date, time, exam


def find_exam(schedule, exam_uuid):
    for date, time, exam in iter_exams(schedule):
        if exam.get('uuid') == exam_uuid:
            return date, time, exam
    return None, None, None


def _large_slots(exam, settings):
    per_large = int(settings.get('guardsLargeHall', 4))
    return per_large * sum(1 for h in exam.get('halls', []) if h.get('type') == 'كبيرة')


def guard_loads(schedule, settings):
    """{أستاذ: {'large', 'other', 'days'}} كما يحسبها تقرير الأخطاء (موضع الحارس يحدد قاعته)."""
    loads = {}
    for date, _time, exam in iter_exams(schedule):
        large_needed = _large_slots(exam, settings)
        for idx, guard in enumerate(exam.get('guards', [])):
            if guard == SHORTAGE:
                continue
            row = loads.setdefault(guard.strip(), {'large': 0, 'other': 0, 'days': set()})
            row['large' if idx < large_needed else 'other'] += 1
            row['days'].add(date)
    return loads


def _diff(after, before):
    return list((Counter(after) - Counter(before)).elements())


def replacement_candidates(schedule, settings, all_professors, exam_uuid, index):
    """البدلاء الممكنون لحارس الموضع index في الامتحان exam_uuid.
    يعيد None إذا لم يوجد الامتحان أو الموضع."""
    work = copy.deepcopy(schedule)
    date, time, exam = find_exam(work, exam_uuid)
    guards = exam.get('guards', []) if exam else []
    if exam is None or not (0 <= index < len(guards)):
        return None

    old = guards[index]
    current = generate_violation_report(work, settings, all_professors)
    guards[index] = SHORTAGE
    base = generate_violation_report(work, settings, all_professors)
    loads = guard_loads(work, settings)

    # تفريغ الموضع يحدث رسالة نقص لهذا الامتحان: لا تُعرض، ويُعرض ما سواها (كنمط الحارس القديم إذا انكسر)
    removal = Counter(base['strict']) - Counter(current['strict'])
    removal[_shortage_message(date, time, exam)] -= 1
    removal_notes = list(removal.elements())

    busy = {g.strip() for e in work[date][time] for g in e.get('guards', []) if g != SHORTAGE}
    large_position = index < _large_slots(exam, settings)
    weights = (float(settings.get('largeHallWeight', 3.0)), float(settings.get('otherHallWeight', 1.0)))

    out = []
    for prof in all_professors:
        name = prof.strip()
        if not name or name == str(old).strip() or name in busy:
            continue
        guards[index] = name
        trial = generate_violation_report(work, settings, all_professors)
        load = loads.get(name, {'large': 0, 'other': 0, 'days': set()})
        out.append({
            'name': name,
            'large': load['large'],
            'other': load['other'],
            'workload': round(load['large'] * weights[0] + load['other'] * weights[1], 2),
            'same_day': date in load['days'],
            'errors': _diff(trial['strict'], base['strict']),
            'warnings': _diff(trial['soft'], base['soft']),
        })
    guards[index] = SHORTAGE
    out.sort(key=lambda c: (len(c['errors']), not c['same_day'], c['workload'], len(c['warnings']), c['name']))

    return {
        'exam': {'date': date, 'time': time, 'subject': exam.get('subject'), 'level': exam.get('level'),
                 'uuid': exam_uuid, 'index': index},
        'old': old,
        'is_shortage': old == SHORTAGE,
        'large_position': large_position,
        'removal_notes': removal_notes if old != SHORTAGE else [],
        'candidates': out,
    }


def _shortage_message(date, time, exam):
    """نص رسالة النقص لهذا الامتحان بلغة التقرير الحالية."""
    probe = {date: {time: [{'subject': exam.get('subject'), 'guards': [SHORTAGE], 'halls': []}]}}
    return generate_violation_report(probe, {}, [])['strict'][0]


def apply_replacement(schedule, exam_uuid, index, new_guard, expected_old):
    """يضع new_guard مكان الحارس في الموضع index. يعيد (الامتحان، التاريخ، الوقت) أو None إذا
    تغيّر الجدول منذ عرض البدلاء (الحارس الحالي ليس expected_old)."""
    date, time, exam = find_exam(schedule, exam_uuid)
    if exam is None:
        return None
    guards = exam.get('guards', [])
    if not (0 <= index < len(guards)) or guards[index] != expected_old:
        return None
    guards[index] = new_guard
    return exam, date, time
