# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""استبدال حارس في الجدول الاستدراكي النهائي، وفحص الجدول المستورد من Excel.

الجدول: يوم ← وقت ← مستوى ← {subject, subject_teachers, rooms: {قاعة: [حراس]}}.
القاعة المدمجة قد تتكرر لعدة مستويات في الفترة نفسها بالحارس نفسه: هي حراسة واحدة،
ويُستبدل حارسها في كل المستويات معاً.
"""
from collections import defaultdict


def _slots(final_schedule):
    for day, times in (final_schedule or {}).items():
        for time, levels in (times or {}).items():
            yield day, time, levels or {}


def room_assignments(final_schedule):
    """قائمة الحراسات (حراسة لكل قاعة في كل فترة، والقاعة بلا حارس تظهر بحارس فارغ)."""
    out = {}
    for day, time, levels in _slots(final_schedule):
        for level, data in levels.items():
            for room, guards in (data.get('rooms') or {}).items():
                for guard in (guards or ['']):
                    key = (day, time, room, guard)
                    row = out.setdefault(key, {'day': day, 'time': time, 'room': room, 'guard': guard,
                                               'levels': [], 'subjects': []})
                    row['levels'].append(level)
                    if data.get('subject') and data['subject'] not in row['subjects']:
                        row['subjects'].append(data['subject'])
    return list(out.values())


def slot_rooms(final_schedule):
    """{(يوم، وقت): {أستاذ: {قاعات}}}"""
    busy = defaultdict(lambda: defaultdict(set))
    for day, time, levels in _slots(final_schedule):
        for data in levels.values():
            for room, guards in (data.get('rooms') or {}).items():
                for g in guards or []:
                    if g:
                        busy[(day, time)][g].add(room)
    return busy


def teacher_duties(final_schedule):
    """{أستاذ: {'count': عدد الحراسات، 'days': [أيامه]}} (القاعة المدمجة حراسة واحدة)."""
    seen = defaultdict(set)
    for (day, time), teachers in slot_rooms(final_schedule).items():
        for t, rooms in teachers.items():
            for room in rooms:
                seen[t].add((day, time, room))
    return {t: {'count': len(v), 'days': sorted({d for d, _t, _r in v})} for t, v in seen.items()}


def replace_guard(final_schedule, day, time, room, old, new):
    """يضع new مكان old في القاعة room في تلك الفترة (في كل مستوياتها). يعيد عدد المواضع المعدَّلة."""
    levels = ((final_schedule or {}).get(day) or {}).get(time) or {}
    changed = 0
    for data in levels.values():
        guards = (data.get('rooms') or {}).get(room)
        if guards is None:
            continue
        if old:
            if old in guards:
                guards[guards.index(old)] = new
                changed += 1
        elif not guards:
            guards.append(new)
            changed += 1
    return changed


def schedule_conflicts(final_schedule, teachers):
    """تنبيهات جدول عُدِّل يدوياً: أستاذ في قاعتين مختلفتين في الفترة نفسها، أو اسم ليس في قائمة الأساتذة.
    يعيد [(نوع، تفاصيل)] ليترجمها المستدعي."""
    out = []
    known = set(teachers or [])
    for (day, time), ts in sorted(slot_rooms(final_schedule).items()):
        for t, rooms in sorted(ts.items()):
            if len(rooms) > 1:
                out.append(('double', {'teacher': t, 'day': day, 'time': time, 'rooms': '، '.join(sorted(rooms))}))
    if known:
        unknown = sorted({t for ts in slot_rooms(final_schedule).values() for t in ts} - known)
        for t in unknown:
            out.append(('unknown', {'teacher': t}))
    return out
