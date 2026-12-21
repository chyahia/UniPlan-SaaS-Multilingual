# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
import copy
import random
import math
import uuid
import threading
from collections import defaultdict, Counter, deque
import os
import gettext

# 1. مترجم افتراضي (يعيد النص كما هو في حال لم يتم تحديد لغة أو فشل التحميل)
_current_translator = lambda message: message

def set_exam_algorithm_language(lang_code):
    """
    تقرأ ملفات الترجمة (.mo) وتضبطها لعملية حراسة الامتحانات.
    """
    global _current_translator
    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        app_dir = os.path.dirname(current_dir)
        root_dir = os.path.dirname(app_dir)
        localedir = os.path.join(root_dir, 'translations')
        
        translation = gettext.translation('messages', localedir=localedir, languages=[lang_code])
        _current_translator = translation.gettext
    except Exception:
        _current_translator = lambda message: message

# 2. دالة الترجمة المعزولة التي سيستخدمها هذا الملف
def _(message):
    return _current_translator(message)


# ===================================================================
# 1. دوال القيود والتكلفة
# ===================================================================
def _parse_limit(value, default):
    """حد أقصى من الإعدادات: «0» أو فارغ أو لانهاية تعني «بلا حد»."""
    if value is None or str(value).strip() == '':
        value = default
    try:
        n = float(value)
    except (TypeError, ValueError):
        return float('inf')
    if n <= 0 or math.isinf(n):
        return float('inf')
    return int(n)


_NAMED_CACHE = {}


def named_targets(settings):
    """{الأستاذ: (كبيرة، أخرى)} لمن اختير له نمط مستهدف بالاسم (المرحلة 5)،
    ما دامت الأنماط المستهدفة مفعّلة والنمط ما زال معرَّفاً."""
    if not settings.get('enableCustomTargets') or not settings.get('customTargetPatterns') \
            or not settings.get('professorTargets'):
        return {}
    # تُستدعى في كل فحص إسناد: نحفظ النتيجة ما دامت الأنماط والتعيينات نفسها
    sig = (id(settings.get('customTargetPatterns')), id(settings.get('professorTargets')))
    hit = _NAMED_CACHE.get(sig)
    if hit is not None and hit[0] is settings.get('customTargetPatterns') and hit[1] is settings.get('professorTargets'):
        return hit[2]
    result = _compute_named_targets(settings)
    if len(_NAMED_CACHE) > 64:
        _NAMED_CACHE.clear()
    _NAMED_CACHE[sig] = (settings.get('customTargetPatterns'), settings.get('professorTargets'), result)
    return result


def _compute_named_targets(settings):
    keys = set()
    for p in settings.get('customTargetPatterns') or []:
        try:
            keys.add((int(p.get('large', 0)), int(p.get('other', 0))))
        except (TypeError, ValueError):
            continue
    out = {}
    for prof, key in (settings.get('professorTargets') or {}).items():
        try:
            large, other = (int(x) for x in str(key).split('-', 1))
        except ValueError:
            continue
        if (large, other) in keys:
            out[str(prof).strip()] = (large, other)
    return out


# ===================================================================
# التخفيف عن أستاذ: حراسة أو اثنتان أو ثلاث أقل من حصته (قيد مرن داخل الانحراف)
# ===================================================================
def _parse_reduction(value):
    """قيمة التخفيف المحفوظة: «ك-أ» (عدد الحراسات الكبيرة والأخرى الأقل، 0 إلى 3 لكل منهما) يعيد (ك، أ)؛
    والصيغة القديمة رقم واحد (1 إلى 3، من الكبيرة أولاً) تعيد الرقم. وغير ذلك None."""
    s = str(value).strip()
    if '-' in s:
        try:
            l, o = (int(x) for x in s.split('-', 1))
        except ValueError:
            return None
        return (l, o) if 0 <= l <= 3 and 0 <= o <= 3 and l + o >= 1 else None
    try:
        r = int(s)
    except ValueError:
        return None
    return r if 1 <= r <= 3 else None


def professor_reductions(settings):
    """{أستاذ: التخفيف}: (كبيرة، أخرى)، أو رقم في الصيغة القديمة. المعيَّن له نمط بالاسم يبقى نمطه هو المعتمد."""
    named = named_targets(settings)
    out = {}
    for prof, r in (settings.get('professorReductions') or {}).items():
        r = _parse_reduction(r)
        prof = str(prof).strip()
        if r is not None and prof not in named:
            out[prof] = r
    return out


def reduce_pattern(large, other, r):
    """ينقص التخفيف r من النمط: (ك، أ) تُنقص كما اختيرت؛ والرقم (الصيغة القديمة) من الكبيرة أولاً ثم الأخرى."""
    if isinstance(r, tuple):
        return (large - min(large, r[0]), other - min(other, r[1]))
    dl = min(large, r)
    do = min(other, r - dl)
    return (large - dl, other - do)


def reduction_offsets(settings, all_professors, schedule, other_weight=None):
    """نقاط العبء التي تُضاف إلى عبء المخفَّف عنه في الموازنة التلقائية، فيُعطى أقل من غيره بقدرها.
    الكبيرة بنقاط القاعة الكبيرة (لا تتجاوز متوسط ما يحرسه الأستاذ منها)، والأخرى بنقاط القاعات الأخرى."""
    red = professor_reductions(settings)
    if not red or not all_professors:
        return {}
    w_large = float(settings.get('largeHallWeight', 3.0))
    w_other = float(settings.get('otherHallWeight', 1.0)) if other_weight is None else other_weight
    per_large = int(settings.get('guardsLargeHall', 4))
    total_large = sum(per_large * sum(1 for h in e.get('halls', []) if h.get('type') == 'كبيرة')
                      for d in schedule.values() for s in d.values() for e in s)
    base_large = int(round(total_large / len(all_professors)))
    out = {}
    for prof, r in red.items():
        if isinstance(r, tuple):
            out[prof] = min(r[0], base_large) * w_large + r[1] * w_other
        else:
            dl = min(r, base_large)
            out[prof] = dl * w_large + (r - dl) * w_other
    return out


def reduced_targets(settings):
    """مع الأنماط المستهدفة: نمط كل مخفَّف عنه هو أكثر الأنماط عدداً منقوصاً منه تخفيفه.
    يعيد ({أستاذ: (كبيرة، أخرى)}، النمط الأساسي) أو ({}, None)."""
    if not settings.get('enableCustomTargets'):
        return {}, None
    patterns = []
    for p in settings.get('customTargetPatterns') or []:
        try:
            patterns.append(((int(p.get('large', 0)), int(p.get('other', 0))), int(p.get('count', 0))))
        except (TypeError, ValueError):
            continue
    red = professor_reductions(settings)
    if not patterns or not red:
        return {}, None
    base = max(patterns, key=lambda x: x[1])[0]
    return {prof: reduce_pattern(base[0], base[1], r) for prof, r in red.items()}, base


def last_day_blocked_slots(settings):
    """الحصص الممنوعة بخيار «منع التوزيع في آخر يوم»: آخر حصة أو حصتين أو 3 حصص من آخر يوم امتحان فقط.
    يعيد مجموعة {(تاريخ، وقت)}."""
    n = {'last_1': 1, 'last_2': 2, 'last_3': 3}.get(str(settings.get('lastDayRestriction') or 'none'), 0)
    exam_schedule = settings.get('examSchedule') or {}
    if not n or not exam_schedule:
        return set()
    last = max(exam_schedule)
    times = sorted({s.get('time') for s in exam_schedule.get(last, []) if s.get('time')})
    return {(last, t) for t in times[-n:]}


# ===================================================================
# بداية العمل ونهايته: لا يحرس الأستاذ المؤشَّر عليه الفترةَ الأولى من أول أيام عمله،
# ولا الفترةَ الأخيرة من آخر أيام عمله (قيد مرن، نقاطه بأهميته التي يختارها المستخدم)
# ===================================================================

# أهمية القيود المرنة (يختارها المستخدم): نقاط العقوبة لكل مخالفة. «مهم» (10) هو الافتراضي.
SOFT_WEIGHT_KEYS = ('attendance', 'spread', 'own_exam', 'boundary', 'boundary_subject', 'named_target')
SOFT_WEIGHT_CHOICES = (40, 20, 10, 1, 0)   # أولوية قصوى، مهم جداً، مهم، تفضيل بسيط، معطَّل


def _pts(n):
    """عدد نقاط العقوبة بصيغته: «3 نقاط» … «10 نقاط»، و«1 نقطة» و«20 نقطة»."""
    if n == 1:
        return _("1 نقطة")
    return (_("{n} نقاط") if 3 <= n % 100 <= 10 else _("{n} نقطة")).format(n=n)


def soft_weights(settings):
    """{القيد: نقاط العقوبة}: كفاءة الحضور (لكل يوم)، تشتت المواد (لكل يوم زائد على اثنين)،
    حراسة المادة (لكل حالة)، بداية العمل ونهايته للحراسة وللمادة (لكل مخالفة)، النمط المستهدف بالاسم (لكل أستاذ)."""
    raw = settings.get('softWeights') or {}
    out = {}
    for k in SOFT_WEIGHT_KEYS:
        try:
            w = int(raw.get(k, 10))
        except (TypeError, ValueError):
            w = 10
        out[k] = w if w in SOFT_WEIGHT_CHOICES else 10
    return out


def soft_priority(settings):
    """القيود المرنة التي أشّر عليها المستخدم «مقدَّم على الانحراف» (مفعَّلة الأهمية وحدها)."""
    sw = soft_weights(settings)
    return {k for k in settings.get('softPriority') or [] if k in SOFT_WEIGHT_KEYS and sw[k]}


def boundary_flags(settings):
    """(من لا يبدأ بأول فترة، من لا ينتهي بآخر فترة): مجموعتا أسماء."""
    first = {str(p).strip() for p in settings.get('noFirstSlotFirstDay') or [] if str(p).strip()}
    last = {str(p).strip() for p in settings.get('noLastSlotLastDay') or [] if str(p).strip()}
    return first, last


def _day_bounds(schedule):
    """{يوم: (أول فترة، آخر فترة)} من فترات اليوم نفسه في الجدول."""
    out = {}
    for day, slots in schedule.items():
        times = sorted(slots)
        if times:
            out[day] = (times[0], times[-1])
    return out


def boundary_violations(schedule, settings):
    """[(أستاذ، يوم، فترة، 'first' أو 'last')]: أستاذ مؤشَّر عليه يحرس الفترة الأولى من أول أيام عمله،
    أو الأخيرة من آخرها. أيام عمله هي أيام حراسته (ومنها حراسة امتحان مادته)."""
    first_set, last_set = boundary_flags(settings)
    if not first_set and not last_set:
        return []
    bounds = _day_bounds(schedule)
    slots = defaultdict(set)
    for day, ts in schedule.items():
        for time, exams in ts.items():
            for exam in exams:
                for g in exam.get('guards', []):
                    if g != '**نقص**':
                        slots[g.strip()].add((day, time))
    out = []
    for p in sorted(first_set | last_set):
        s = slots.get(p)
        if not s:
            continue
        days = sorted({d for d, _t in s})
        if p in first_set and (days[0], bounds[days[0]][0]) in s:
            out.append((p, days[0], bounds[days[0]][0], 'first'))
        if p in last_set and (days[-1], bounds[days[-1]][1]) in s:
            out.append((p, days[-1], bounds[days[-1]][1], 'last'))
    return out


def boundary_flags_subject(settings):
    """(من لا تقع مادته في أول فترة، من لا تقع مادته في آخر فترة): مجموعتا أسماء."""
    first = {str(p).strip() for p in settings.get('noFirstSlotFirstDaySubject') or [] if str(p).strip()}
    last = {str(p).strip() for p in settings.get('noLastSlotLastDaySubject') or [] if str(p).strip()}
    return first, last


def subject_boundary_violations(schedule, settings):
    """[(أستاذ، يوم، فترة، 'first' أو 'last'، الامتحان)]: امتحان مادة أستاذ مؤشَّر عليه يقع في الفترة الأولى
    من أول أيام حراسته، أو في الفترة الأخيرة من آخرها. أيام العمل هنا أيام الحراسة وحدها."""
    first_set, last_set = boundary_flags_subject(settings)
    if not first_set and not last_set:
        return []
    bounds = _day_bounds(schedule)
    guard_days, owned = defaultdict(set), defaultdict(list)
    for day, ts in schedule.items():
        for time, exams in ts.items():
            for exam in exams:
                for g in exam.get('guards', []):
                    if g != '**نقص**':
                        guard_days[g.strip()].add(day)
                owner = str(exam.get('professor') or '').strip()
                if owner in first_set or owner in last_set:
                    owned[owner].append(exam)
    out = []
    for p in sorted(owned):
        days = sorted(guard_days.get(p, ()))
        if not days:
            continue
        for exam in owned[p]:
            if p in first_set and exam['date'] == days[0] and exam['time'] == bounds[days[0]][0]:
                out.append((p, exam['date'], exam['time'], 'first', exam))
            if p in last_set and exam['date'] == days[-1] and exam['time'] == bounds[days[-1]][1]:
                out.append((p, exam['date'], exam['time'], 'last', exam))
    return out


def build_date_map(dates, settings=None):
    """رقم كل يوم امتحان لحساب «التوالي» في نمط اليومين المتتاليين.
    - حسب أيام الامتحان (الافتراضي): يوما امتحان متجاوران في القائمة متتاليان، ولو فصلت بينهما عطلة
      (الخميس ثم الأحد التالي).
    - حسب التقويم (consecutiveMode = calendar): متتاليان فقط إذا كان الثاني هو اليوم التالي في التقويم."""
    import datetime
    dates = sorted(dates)
    if (settings or {}).get('consecutiveMode') == 'calendar':
        try:
            return {d: datetime.date.fromisoformat(str(d)[:10]).toordinal() for d in dates}
        except ValueError:
            pass   # تاريخ بصيغة غير معروفة: نرجع إلى ترتيب أيام الامتحان
    return {d: i for i, d in enumerate(dates)}


def _large_slots(exam, per_large):
    """عدد مواضع حراس القاعات الكبيرة في الامتحان، وهي أوائل قائمة حراسه."""
    return per_large * sum(1 for h in exam.get('halls', []) if h.get('type') == 'كبيرة')


def _guard_loads(exams, per_large, w_large, w_other, offsets=None):
    """حراسات كل أستاذ وعدد حراساته في القاعات الكبيرة وعبؤه، حسب موضع الحارس كما في التقرير
    ودالة التكلفة: في امتحان فيه قاعة كبيرة وقاعات أخرى لا يُعدّ حارس القاعة الأخرى حارسَ قاعة كبيرة.
    offsets: نقاط تُضاف إلى العبء ابتداءً (المخفَّف عنهم)."""
    assignments, large_counts = defaultdict(list), defaultdict(int)
    workload = defaultdict(float, offsets or {})
    for exam in exams:
        n_large = _large_slots(exam, per_large)
        for idx, guard in enumerate(exam.get('guards', [])):
            if guard == '**نقص**':
                continue
            assignments[guard].append(exam)
            if idx < n_large:
                large_counts[guard] += 1
                workload[guard] += w_large
            else:
                workload[guard] += w_other
    return assignments, large_counts, workload


def is_assignment_valid(prof, exam, prof_assignments, prof_large_counts, settings, date_map):
    duty_patterns = settings.get('dutyPatterns', {})
    unavailable_days = settings.get('unavailableDays', {})
    prof_clean = prof.strip()

    # 1. 🔴 المستحيلات المطلقة (تعارض، غياب، تنافر)
    if any(e['date'] == exam['date'] and e['time'] == exam['time'] for e in prof_assignments.get(prof_clean, [])): return False
    if exam['date'] in unavailable_days.get(prof_clean, []): return False
    
    exclusive_profs = settings.get('exclusiveProfessors', [])
    for pair in exclusive_profs:
        if prof_clean == pair[0].strip() and any(e['date'] == exam['date'] for e in prof_assignments.get(pair[1].strip(), [])): return False
        if prof_clean == pair[1].strip() and any(e['date'] == exam['date'] for e in prof_assignments.get(pair[0].strip(), [])): return False

    # 2. 🟠 القيود الإدارية الصارمة (لا تُكسر أبداً في هذه المرحلة)
    
    # أ. فحص سقف الحراسات
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    if len(prof_assignments.get(prof_clean, [])) >= max_shifts: return False

    # ب. الإصلاح الدقيق للقاعات الكبيرة
    guards_large_hall_setting = int(settings.get('guardsLargeHall', 4))
    large_guards_needed = sum(guards_large_hall_setting for h in exam.get('halls', []) if h.get('type') == 'كبيرة')
    current_guards_count = len([g for g in exam.get('guards', []) if g != '**نقص**'])
    
    is_large_hall_position = current_guards_count < large_guards_needed
    max_large_hall_shifts = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    
    if is_large_hall_position and prof_large_counts.get(prof_clean, 0) >= max_large_hall_shifts: return False

    # الأستاذ المعيَّن له نمط بالاسم لا يتجاوز نمطه (عدد الكبيرة، والمجموع)
    target = named_targets(settings).get(prof_clean)
    if target:
        if is_large_hall_position and prof_large_counts.get(prof_clean, 0) >= target[0]: return False
        if len(prof_assignments.get(prof_clean, [])) >= target[0] + target[1]: return False

    # ج. فحص الأنماط (مع استثناء unlimited)
    prof_pattern = duty_patterns.get(prof_clean, 'flexible_2_days')
    if prof_pattern != 'unlimited':
        duties_dates = {d['date'] for d in prof_assignments.get(prof_clean, [])}
        is_new_day = exam['date'] not in duties_dates
        num_duty_days = len(duties_dates)

        if is_new_day:
            if (prof_pattern == 'one_day_only' and num_duty_days >= 1) or \
               (prof_pattern == 'flexible_2_days' and num_duty_days >= 2) or \
               (prof_pattern == 'flexible_3_days' and num_duty_days >= 3) or \
               (prof_pattern == 'consecutive_strict' and num_duty_days >= 2):
                return False
            elif prof_pattern == 'consecutive_strict' and num_duty_days == 1:
                idx1 = date_map.get(list(duties_dates)[0])
                idx2 = date_map.get(exam['date'])
                if idx1 is None or idx2 is None or abs(idx1 - idx2) != 1: return False
                
    return True

def is_schedule_valid(schedule, settings, all_professors, duty_patterns, date_map):
    unavailable_days = settings.get('unavailableDays', {})
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large_hall_shifts = _parse_limit(settings.get('maxLargeHallShifts'), '2')

    prof_assignments = defaultdict(list)
    prof_large_counts = defaultdict(int)
    all_exams = [exam for date_slots in schedule.values() for time_slots in date_slots.values() for exam in time_slots]

    for exam in all_exams:
        n_large = _large_slots(exam, int(settings.get('guardsLargeHall', 4)))
        for idx, guard in enumerate(exam.get('guards', [])):
            if guard == '**نقص**': return False 
            for other_exam in prof_assignments.get(guard, []):
                if other_exam['date'] == exam['date'] and other_exam['time'] == exam['time']: return False 
            if exam['date'] in unavailable_days.get(guard, []): return False 
            prof_assignments[guard].append(exam)
            if idx < n_large: prof_large_counts[guard] += 1

    for prof in all_professors:
        if len(prof_assignments[prof]) > max_shifts: return False
        if prof_large_counts[prof] > max_large_hall_shifts: return False
            
    prof_assigned_slots = defaultdict(list)
    for exam in all_exams:
        for guard in exam.get('guards', []):
            if guard != '**نقص**': prof_assigned_slots[guard].append((exam['date'], exam['time']))

    for prof, pattern in duty_patterns.items():
        if not prof_assigned_slots.get(prof): continue
        duties_dates_indices = sorted(list({date_map.get(d_date) for d_date, d_time in prof_assigned_slots.get(prof, []) if date_map.get(d_date) is not None}))
        num_unique_duty_days = len(duties_dates_indices)
        if pattern == 'consecutive_strict':
            if num_unique_duty_days > 0 and (num_unique_duty_days != 2 or (len(duties_dates_indices)>1 and duties_dates_indices[1] - duties_dates_indices[0] != 1)): return False
        elif pattern == 'one_day_only' and num_unique_duty_days > 1: return False
        elif pattern == 'flexible_2_days' and num_unique_duty_days > 0 and num_unique_duty_days != 2: return False
        elif pattern == 'flexible_3_days' and num_unique_duty_days > 0 and (num_unique_duty_days < 2 or num_unique_duty_days > 3): return False
    
    professor_pairs = settings.get('professorPartnerships', [])
    prof_duty_days = defaultdict(set)
    for guard, duties in prof_assigned_slots.items():
        for duty_date, _dummy in duties: prof_duty_days[guard].add(duty_date)
            
    for pair in professor_pairs:
        if len(pair) == 2:
            if prof_duty_days.get(pair[0], set()) != prof_duty_days.get(pair[1], set()): return False

    # ✨ قيد التنافر (عدم التشارك) الجديد للشكل الشامل
    exclusive_profs = settings.get('exclusiveProfessors', [])
    for pair in exclusive_profs:
        if len(pair) == 2:
            if not prof_duty_days.get(pair[0], set()).isdisjoint(prof_duty_days.get(pair[1], set())): return False

    return True

def calculate_cost(schedule, settings, all_professors, duty_patterns, date_map):
    from collections import Counter
    
    all_exams_flat = [exam for day in schedule.values() for slot in day.values() for exam in slot]
    shortage_component = sum(e.get('guards', []).count('**نقص**') for e in all_exams_flat)
    
    # 🌟 الاستدعاء المباشر لدالة التقرير لضمان التطابق التام 100% 🌟
    violation_report = generate_violation_report(schedule, settings, all_professors)
    hard_constraint_component = len(violation_report["strict"])
    # نقاط الملاحظات المرنة بأهمية كل قيد كما اختارها المستخدم (10 لكل ملاحظة بالافتراضي)
    soft_constraint_component = violation_report.get("soft_points", len(violation_report["soft"]) * 10)
    # القيود المرنة المقدَّمة على الانحراف (يؤشّر عليها المستخدم): خانة مستقلة تُقارن قبل الانحراف
    by_key = violation_report.get("soft_points_by", {})
    priority_keys = soft_priority(settings)
    priority_component = sum(by_key.get(k, 0) for k in priority_keys)
    soft_constraint_component -= priority_component
    sw = soft_weights(settings)

    deviation_component = 0.0
    large_hall_weight = float(settings.get('largeHallWeight', 3.0))
    other_hall_weight = float(settings.get('otherHallWeight', 1.0))   # كما في التقارير وبقية الخوارزمية
    prof_stats = {prof: {'large': 0, 'other': 0} for prof in all_professors}
    guards_large_hall = int(settings.get('guardsLargeHall', 4))
    
    for exam in all_exams_flat:
        # إضافة strip لإزالة أي مسافات مخفية قد تسبب مشاكل في الحساب
        large_guards_needed = _large_slots(exam, guards_large_hall)
        for idx, guard in enumerate(exam.get('guards', [])):
            guard = guard.strip()
            if guard == '**نقص**' or guard not in prof_stats:
                continue
            prof_stats[guard]['large' if idx < large_guards_needed else 'other'] += 1
            
    enable_custom_targets = settings.get('enableCustomTargets', False)
    custom_target_patterns = settings.get('customTargetPatterns', [])

    if enable_custom_targets and custom_target_patterns:
        # الأنماط المستهدفة (ومنها تصحيحها بعد التخفيف) كما يراها البحث نفسه
        individual, target_counts, actual_counts = _pattern_view(
            settings, prof_stats, _guard_totals(all_exams_flat, guards_large_hall))
        # الانحراف = البعد عن الأنماط وحده (ومنها أنماط المعيَّنين بالاسم والمخفَّف عنهم)، كما في مؤشر العدالة
        named_mismatch = sum(1 for p, t in individual.items() if (prof_stats[p]['large'], prof_stats[p]['other']) != t)
        total_deviation = sum(abs(actual_counts.get(p, 0) - target_counts.get(p, 0)) for p in set(target_counts.keys()) | set(actual_counts.keys()))
        deviation_component = (total_deviation + 2 * named_mismatch) * 2.0
    else:
        # المخفَّف عنهم: يُحاسَب كلٌّ على حصة الأستاذ منقوصاً منها (الكبيرة أولاً)، والباقون على تساوي العبء
        red = {p: r for p, r in professor_reductions(settings).items() if p in prof_stats}
        if red and len(red) < len(prof_stats):
            total_large = sum(guards_large_hall * sum(1 for h in e.get('halls', []) if h.get('type') == 'كبيرة') for e in all_exams_flat)
            total_other = sum(len(e.get('guards', [])) for e in all_exams_flat) - total_large
            share = (round(total_large / len(prof_stats)), round(max(total_other, 0) / len(prof_stats)))
            miss = 0.0
            for p, r in red.items():
                tl, to = reduce_pattern(share[0], share[1], r)
                miss += abs(prof_stats[p]['large'] - tl) * large_hall_weight + abs(prof_stats[p]['other'] - to) * other_hall_weight
            loads = [s['large'] * large_hall_weight + s['other'] * other_hall_weight for p, s in prof_stats.items() if p not in red]
            deviation_component = (max(loads) - min(loads) if loads else 0.0) + miss
        else:
            prof_workload = {p: s['large'] * large_hall_weight + s['other'] * other_hall_weight for p, s in prof_stats.items()}
            if prof_workload:
                workload_values = list(prof_workload.values())
                deviation_component = max(workload_values) - min(workload_values) if workload_values else 0.0

    # PriorityCost حين يؤشّر المستخدم على قيد مقدَّم: فتظهر خانته في السجل دائماً (ولو كانت 0)؛
    # وAllPriorityCost حين تُقدَّم القيود المرنة المفعَّلة كلها: فيتبادل الانحراف والقيود المرنة مكانيهما
    active = {k for k, w in sw.items() if w}
    kind = AllPriorityCost if priority_keys and priority_keys >= active else (PriorityCost if priority_keys else Cost)
    return kind((shortage_component, hard_constraint_component, deviation_component,
                                                      soft_constraint_component, priority_component))


def _cost_key(c):
    """ترتيب المقارنة: النقص، الصارمة، المرنة المقدَّمة، الانحراف، سائر المرنة."""
    return (c[0], c[1], c[4] if len(c) > 4 else 0, c[2], c[3])


class Cost(tuple):
    """تكلفة الحل: (نقص، صارمة، انحراف، مرنة، مرنة مقدَّمة). المواضع [0]..[3] كما كانت،
    والمقارنة (<، min، الأفضل) تضع القيود المرنة المقدَّمة [4] قبل الانحراف."""
    __slots__ = ()

    def __lt__(self, other):
        return _cost_key(self) < _cost_key(other)

    def __le__(self, other):
        return _cost_key(self) <= _cost_key(other)

    def __gt__(self, other):
        return _cost_key(self) > _cost_key(other)

    def __ge__(self, other):
        return _cost_key(self) >= _cost_key(other)


class PriorityCost(Cost):
    """تكلفة حلٍّ فيه قيود مرنة مقدَّمة على الانحراف (أشّر عليها المستخدم)."""
    __slots__ = ()


class AllPriorityCost(PriorityCost):
    """القيود المرنة المفعَّلة كلها مقدَّمة على الانحراف."""
    __slots__ = ()


def format_cost_tuple(cost_tuple):
    s, h, d, f = cost_tuple[:4]
    p = cost_tuple[4] if len(cost_tuple) > 4 else 0
    if isinstance(cost_tuple, AllPriorityCost):
        # القيود المرنة كلها قبل الانحراف: يتبادلان مكانيهما، دون خانة «مقدَّمة»
        return _("(نقص: {s}, قيود صارمة: {h}, قيود مرنة: {f}, انحراف: {d:.2f})").format(s=s, h=h, f=p + f, d=d)
    if p or isinstance(cost_tuple, PriorityCost):
        return _("(نقص: {s}, قيود صارمة: {h}, قيود مرنة مقدَّمة: {p}, انحراف: {d:.2f}, قيود مرنة: {f})").format(s=s, h=h, p=p, d=d, f=f)
    return _("(نقص: {s}, قيود صارمة: {h}, انحراف: {d:.2f}, قيود مرنة: {f})").format(s=s, h=h, d=d, f=f)

# ===================================================================
# 2. بناء الجدول المبدئي وتوزيع المواد (بناءً على الفترات الأساسية والاحتياطية)
# ===================================================================

def clean_string_for_matching(s):
    """دالة مساعدة لتوحيد النصوص ومنع أخطاء المسافات"""
    return str(s).strip() if s else ""

def _run_initial_subject_placement(settings, all_subjects, all_levels_list, subject_owners, all_halls):
    """
    توزيع المواد في الخانات الزمنية (الأساسية ثم الاحتياطية) مع دعم (المستويات المتعددة للمادة)
    والهيكلة الجديدة المتقدمة للفترات (أساسي واحتياطي في نفس الفترة).
    """
    base_subject_schedule = defaultdict(lambda: defaultdict(list))
    exam_schedule_settings = settings.get('examSchedule', {})
    
    # ✨ جلب خريطة مجموعات العزل
    isolation_groups = settings.get('isolation_groups', {})
    level_to_group = {} 
    for g_name, g_lvls in isolation_groups.items():
        for lvl in g_lvls:
            level_to_group[clean_string_for_matching(lvl)] = g_name
    
    all_subjects_to_schedule = set()
    for s in all_subjects:
        levels_tuple = tuple(sorted([clean_string_for_matching(l) for l in s.get('levels', [])]))
        all_subjects_to_schedule.add((clean_string_for_matching(s.get('name')), levels_tuple))
        
    group_mappings = {}
    primary_slots_by_group = defaultdict(list)
    reserve_slots = []
    sorted_dates = sorted(exam_schedule_settings.keys())
    
    for date in sorted_dates:
        for s in exam_schedule_settings.get(date, []):
            slot_with_date = s.copy(); slot_with_date['date'] = date
            slot_time = s.get('time')
            
            # 🌟 دعم الهيكلة الجديدة مع التوافقية للملفات القديمة
            pri_levels = s.get('primary_levels') or (s.get('levels', []) if s.get('type') == 'primary' else [])
            res_levels = s.get('reserve_levels') or (s.get('levels', []) if s.get('type') == 'reserve' else [])
            
            # توحيد الهيكلة داخلياً
            slot_with_date['primary_levels'] = pri_levels
            slot_with_date['reserve_levels'] = res_levels

            if pri_levels:
                primary_slots_by_group[slot_time].append(slot_with_date)
                for level in pri_levels: 
                    group_mappings[clean_string_for_matching(level)] = slot_time
                    
            if res_levels:
                reserve_slots.append(slot_with_date)
    
    subjects_by_group = defaultdict(set)
    for subject in all_subjects_to_schedule:
        levels_tuple = subject[1]
        group_id = None
        for lvl in levels_tuple:
            if group_mappings.get(lvl):
                group_id = group_mappings.get(lvl)
                break
        
        if group_id:
            subjects_by_group[group_id].add(subject)
        else:
            subjects_by_group["unassigned"].add(subject)
    
    leftovers_by_group = defaultdict(set)
    available_halls_by_slot = defaultdict(lambda: {h['name'] for h in all_halls})
    blocked = last_day_blocked_slots(settings)   # «منع التوزيع في آخر يوم»: لا مواد في هذه الحصص
    primary_slots_by_group = {k: [x for x in v if (x['date'], x['time']) not in blocked] for k, v in primary_slots_by_group.items()}
    reserve_slots = [x for x in reserve_slots if (x['date'], x['time']) not in blocked]
    level_hall_assignments = settings.get('levelHallAssignments', {})

    def schedule_exam_internal(subject, date, time, available_halls):
        subject_name, levels_tuple = subject
        halls_for_all_levels = set()
        original_level_names = []
        
        for level_key in levels_tuple:
            level_name_found = next((lvl for lvl in all_levels_list if clean_string_for_matching(lvl) == level_key), level_key)
            original_level_names.append(level_name_found)
            halls_for_level = set(level_hall_assignments.get(level_name_found, []))
            halls_for_all_levels.update(halls_for_level)
        
        if not halls_for_all_levels or not halls_for_all_levels.issubset(available_halls): return False
        
        halls_details = [h for h in all_halls if h['name'] in halls_for_all_levels]
        combined_level_name = " + ".join(original_level_names) if original_level_names else 'غير محدد'
        
        exam = {
            "date": date, 
            "time": time, 
            "subject": subject_name, 
            "level": combined_level_name, 
            "levels_list": list(levels_tuple), 
            "professor": subject_owners.get(subject, 'غير محدد'), 
            "halls": halls_details, 
            "guards": []
        }
        base_subject_schedule[date][time].append(exam)
        
        for hall_name in halls_for_all_levels: available_halls.remove(hall_name)
        return True

    # 1. التوزيع على الفترات الأساسية
    all_primary_slots = sorted((x for slots in primary_slots_by_group.values() for x in slots),
                               key=lambda x: (x['date'], x['time']))
    for group_id, subjects_pool in subjects_by_group.items():
        # المستوى قد تكون فترته الأساسية في توقيت يختلف من يوم لآخر: نبحث في كل الفترات الأساسية
        slots_pool = all_primary_slots
        current_leftovers = set(subjects_pool)
        for subject in sorted(list(current_leftovers)):
            for slot in slots_pool:
                # 🌟 التحقق حصراً من المستويات الأساسية في هذه الفترة
                cleaned_pri_levels = [clean_string_for_matching(lvl) for lvl in slot.get('primary_levels', [])]
                valid_for_slot = any(lvl in cleaned_pri_levels for lvl in subject[1])
                
                if valid_for_slot:
                    if schedule_exam_internal(subject, slot['date'], slot['time'], available_halls_by_slot[(slot['date'], slot['time'])]):
                        current_leftovers.remove(subject)
                        break
        leftovers_by_group[group_id] = current_leftovers

    # 2. التوزيع على الفترات الاحتياطية (للمواد المتبقية) مع تطبيق مجموعات العزل
    total_leftovers = sum(len(s) for s in leftovers_by_group.values())
    if total_leftovers > 0:
        reserve_slot_claims = {} # قاموس التشفير: (date, time) -> group_name
        for group_id, subjects_left_over in sorted(leftovers_by_group.items(), key=lambda item: len(item[1]), reverse=True):
            subjects_to_remove = set()
            for subject in sorted(list(subjects_left_over)):
                
                # 🌟 تحديد مجموعة العزل لهذه المادة
                subject_isolation_group = None
                for lvl in subject[1]:
                    if level_to_group.get(lvl):
                        subject_isolation_group = level_to_group.get(lvl)
                        break # نكتفي بأول مستوى لتحديد مجموعة المادة
                        
                for slot in reserve_slots:
                    # التحقق من أن المادة تنتمي للمستويات الاحتياطية لهذه الفترة
                    cleaned_res_levels = [clean_string_for_matching(lvl) for lvl in slot.get('reserve_levels', [])]
                    valid_for_reserve = any(lvl in cleaned_res_levels for lvl in subject[1])
                    
                    if not valid_for_reserve: continue
                    
                    slot_key = (slot['date'], slot['time'])
                    claimed_by = reserve_slot_claims.get(slot_key)
                    
                    # 🛡️ تطبيق القاعدة الذهبية للعزل والتشفير
                    if subject_isolation_group is not None:
                        # المادة تنتمي لمجموعة عزل: يجب ألا تكون الفترة محجوزة لمجموعة أخرى
                        if claimed_by is not None and claimed_by != subject_isolation_group:
                            continue # مطرود! الفترة مشفرة لمجموعة أخرى
                    else:
                        # المادة حرة (جوكر): تدخل أي فترة احتياطية ولا يهم إن كانت مشفرة
                        pass
                        
                    if schedule_exam_internal(subject, slot['date'], slot['time'], available_halls_by_slot[slot_key]):
                        subjects_to_remove.add(subject)
                        # تشفير الفترة باسم المجموعة (الجوكر لا يُشفّر الفترات)
                        if not claimed_by and subject_isolation_group is not None:
                            reserve_slot_claims[slot_key] = subject_isolation_group
                        break
                        
            leftovers_by_group[group_id] -= subjects_to_remove
            
    return base_subject_schedule, group_mappings


def run_subject_optimization_phase(schedule, assignments, all_levels_list, subject_owners, settings, log_q, group_mappings, ideal_guard_days=None, stop_event=None):
    """
    المرحلة 1.5: تجميع مواد الأستاذ الواحد في أقل عدد من الأيام.
    """
    log_q.put(_(">>> بدء المرحلة 1.5: تحسين تجميع مواد الأساتذة (تقليل التشتت)..."))
    
    passes = 3
    max_improvement_attempts_per_prof = 25
    optimized_schedule = copy.deepcopy(schedule)
    sorted_dates = sorted(optimized_schedule.keys())
    date_map = {date: i for i, date in enumerate(sorted_dates)}

    for p in range(passes):
        if stop_event and stop_event.is_set(): break
        
        prof_to_exams = defaultdict(list)
        for date, time_slots in optimized_schedule.items():
            for time, exams in time_slots.items():
                for exam in exams:
                    owner = exam.get('professor')
                    if owner and owner != 'غير محدد': prof_to_exams[owner].append(exam)
        
        sorted_profs = sorted(prof_to_exams.keys(), key=lambda prof: len({e['date'] for e in prof_to_exams[prof]}), reverse=True)

        for prof in sorted_profs:
            if stop_event and stop_event.is_set(): break
            
            for improvement_attempt in range(max_improvement_attempts_per_prof):
                prof_exams = prof_to_exams[prof]
                exam_days = set(e['date'] for e in prof_exams)
                if len(exam_days) <= 1: break 

                anchor_day = None
                prof_ideal_days = ideal_guard_days.get(prof) if ideal_guard_days else None
                
                if prof_ideal_days:
                    days_in_common = exam_days.intersection(prof_ideal_days)
                    if days_in_common: anchor_day = random.choice(list(days_in_common))
                
                if not anchor_day:
                    day_counts = Counter(e['date'] for e in prof_exams)
                    anchor_day = day_counts.most_common(1)[0][0]
                
                exams_to_move = [e for e in prof_exams if e['date'] != anchor_day]
                if not exams_to_move: break
                exam_to_move = random.choice(exams_to_move)

                target_day_for_swap = anchor_day
                partner_found = None
                
                partners = optimized_schedule.get(target_day_for_swap, {}).get(exam_to_move['time'], [])
                for partner in partners:
                    if partner['level'] == exam_to_move['level']:
                        owner_c = partner.get('professor')
                        if owner_c and owner_c != 'غير محدد':
                            current_days_c = {e['date'] for e in prof_to_exams.get(owner_c, [])}
                            new_days_c = (current_days_c - {target_day_for_swap}) | {exam_to_move['date']}
                            if len(new_days_c) > len(current_days_c): continue 
                        partner_found = partner
                        break
                
                if not partner_found:
                    anchor_day_index = date_map.get(anchor_day)
                    adjacent_dates = []
                    if anchor_day_index > 0: adjacent_dates.append(sorted_dates[anchor_day_index - 1])
                    if anchor_day_index < len(sorted_dates) - 1: adjacent_dates.append(sorted_dates[anchor_day_index + 1])
                    
                    for adj_date in adjacent_dates:
                        if adj_date in exam_days: continue
                        target_day_for_swap = adj_date
                        partners = optimized_schedule.get(target_day_for_swap, {}).get(exam_to_move['time'], [])
                        for partner in partners:
                            if partner['level'] == exam_to_move['level']:
                                owner_c = partner.get('professor')
                                if owner_c and owner_c != 'غير محدد':
                                    current_days_c = {e['date'] for e in prof_to_exams.get(owner_c, [])}
                                    new_days_c = (current_days_c - {target_day_for_swap}) | {exam_to_move['date']}
                                    if len(new_days_c) > len(current_days_c): continue
                                partner_found = partner
                                break
                        if partner_found: break
                
                if partner_found:
                    try:
                        list_b = optimized_schedule[exam_to_move['date']][exam_to_move['time']]
                        list_c = optimized_schedule[target_day_for_swap][partner_found['time']]
                        idx_b = list_b.index(exam_to_move)
                        idx_c = list_c.index(partner_found)
                        
                        list_b[idx_b], list_c[idx_c] = partner_found, exam_to_move
                        exam_to_move['date'], partner_found['date'] = target_day_for_swap, exam_to_move['date']
                    except (ValueError, KeyError):
                        pass

    log_q.put(_("✓ اكتملت المرحلة 1.5 بنجاح."))
    return optimized_schedule

def complete_schedule_with_guards(subject_schedule, settings, all_professors, assignments, all_levels_list, duty_patterns, date_map, all_subjects, locked_guards=set(), stop_event=None, log_q=None):
    schedule = copy.deepcopy(subject_schedule)
    guards_large_hall = int(settings.get('guardsLargeHall', 4))
    guards_medium_hall = int(settings.get('guardsMediumHall', 2))
    guards_small_hall = int(settings.get('guardsSmallHall', 1))
    
    settings_for_validation = {
        'dutyPatterns': duty_patterns,
        'unavailableDays': settings.get('unavailableDays', {}),
        'maxShifts': settings.get('maxShifts', '0'),
        'maxLargeHallShifts': settings.get('maxLargeHallShifts', '2'),
        'exclusiveProfessors': settings.get('exclusiveProfessors', []),
        'guardsLargeHall': settings.get('guardsLargeHall', 4),
        'enableCustomTargets': settings.get('enableCustomTargets', False),
        'customTargetPatterns': settings.get('customTargetPatterns', []),
        'professorTargets': settings.get('professorTargets', {})
    }

    duties_to_fill = []
    all_scheduled_exams_flat = [exam for day in schedule.values() for slot in day.values() for exam in slot]
    for exam in all_scheduled_exams_flat:
        if 'uuid' not in exam: exam['uuid'] = str(uuid.uuid4())
        locked_profs_for_exam = {p for e_uuid, p in locked_guards if e_uuid == exam.get('uuid')}
        if 'guards' not in exam: exam['guards'] = []
        for prof in locked_profs_for_exam:
            if prof not in exam['guards']: exam['guards'].append(prof)

        num_needed = (sum(guards_large_hall for h in exam.get('halls',[]) if h.get('type')=='كبيرة') +
                      sum(guards_medium_hall for h in exam.get('halls',[]) if h.get('type')=='متوسطة') +
                      sum(guards_small_hall for h in exam.get('halls',[]) if h.get('type')=='صغيرة'))
        
        num_to_add = num_needed - len(exam.get('guards', []))
        for _dummy in range(num_to_add): duties_to_fill.append(exam)
    
    while duties_to_fill:
        if stop_event and stop_event.is_set(): break
            
        prof_assignments = defaultdict(list)
        prof_large_counts = defaultdict(int)
        for exam in all_scheduled_exams_flat:
            n_large = _large_slots(exam, guards_large_hall)
            for idx, guard in enumerate(exam.get('guards', [])):
                if guard in all_professors:
                    prof_assignments[guard].append(exam)
                    if idx < n_large: prof_large_counts[guard] += 1
        
        duties_with_candidate_count = []
        for duty_exam in duties_to_fill:
            candidate_count = 0
            for prof in all_professors:
                if prof in duty_exam.get('guards', []): continue
                if is_assignment_valid(prof, duty_exam, prof_assignments, prof_large_counts, settings_for_validation, date_map):
                    candidate_count += 1
            duties_with_candidate_count.append({'exam': duty_exam, 'candidates': candidate_count})

        if not duties_with_candidate_count: break

        hardest_duty_info = min(duties_with_candidate_count, key=lambda x: x['candidates'])
        hardest_duty_exam = hardest_duty_info['exam']
        
        valid_candidates_with_scores = []
        for prof in all_professors:
            if prof in hardest_duty_exam.get('guards', []): continue
            if is_assignment_valid(prof, hardest_duty_exam, prof_assignments, prof_large_counts, settings_for_validation, date_map):
                flexibility_score = 0
                for other_duty in duties_to_fill:
                    if other_duty is hardest_duty_exam: continue
                    if prof not in other_duty.get('guards', []) and is_assignment_valid(prof, other_duty, prof_assignments, prof_large_counts, settings_for_validation, date_map):
                        flexibility_score += 1
                workload = len(prof_assignments.get(prof, []))
                valid_candidates_with_scores.append((flexibility_score, workload, prof))
        
        if valid_candidates_with_scores:
            valid_candidates_with_scores.sort(key=lambda x: (x[0], x[1]))
            hardest_duty_exam['guards'].append(valid_candidates_with_scores[0][2])
        else:
            hardest_duty_exam['guards'].append('**نقص**')
        
        try: duties_to_fill.remove(hardest_duty_exam)
        except ValueError:
             for i, item in enumerate(duties_to_fill):
                 if item is hardest_duty_exam:
                     del duties_to_fill[i]
                     break

    # إن أُوقف البناء قبل اكتماله: كل حراسة لم تُملأ تظهر «نقصاً» بدل أن تختفي
    for exam in duties_to_fill:
        exam.setdefault('guards', []).append('**نقص**')

    return schedule

# (لقد أزلت الكود المكرر لـ LNS و VNS و Tabu اختصاراً للرسالة، لكن في ملفك الفعلي، ضعها كلها هنا كما أرسلتها أنت تماماً!)

# ===================================================================
# 5. دالة البحث الجواري الواسع (LNS) - النسخة المدمجة لجبر النقص
# ===================================================================
def _lns_violators(schedule, settings, duty_patterns, date_map, per_large):
    """الأساتذة الذين عليهم خطأ صارم في الحراسة: نمط أيام، شريك، تنافر، يوم غياب، تعارض، سقف."""
    unavailable = settings.get('unavailableDays', {})
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    days, slots, large = defaultdict(set), defaultdict(list), defaultdict(int)
    bad = set()
    for d in schedule.values():
        for sl in d.values():
            for exam in sl:
                n_large = _large_slots(exam, per_large)
                for idx, g in enumerate(exam.get('guards', [])):
                    if g == '**نقص**':
                        continue
                    g = g.strip()
                    days[g].add(exam['date'])
                    slots[g].append((exam['date'], exam['time']))
                    if idx < n_large:
                        large[g] += 1
                    if exam['date'] in unavailable.get(g, []):
                        bad.add(g)
    for g, ds in days.items():
        idx = {date_map.get(x) for x in ds if date_map.get(x) is not None}
        if not _pattern_ok(duty_patterns.get(g, 'flexible_2_days'), idx) or \
                len(slots[g]) != len(set(slots[g])) or len(slots[g]) > max_shifts or large[g] > max_large:
            bad.add(g)
    for pair in settings.get('professorPartnerships', []) or []:
        if len(pair) == 2:
            a, b = pair[0].strip(), pair[1].strip()
            if days.get(a, set()) != days.get(b, set()):
                bad.update((a, b))
    for pair in settings.get('exclusiveProfessors', []) or []:
        if len(pair) == 2:
            a, b = pair[0].strip(), pair[1].strip()
            if days.get(a, set()) & days.get(b, set()):
                bad.update((a, b))
    return bad


def _make_candidate_ranker(settings, duty_patterns, date_map, all_exams, per_large):
    """ترتيب المرشحين لسد حراسة في LNS، بعد استبعاد من لا يجوز إسناده:
    1. أثر الإسناد في الأخطاء الصارمة: نمط الأيام (أستاذ «يومين» يُعطى يوماً ثانياً خير من يوم أول وحيد)،
       ومطابقة أيام الشريكين.
    2. مع الأنماط المستهدفة: هل يقرّب الأستاذَ من نمط ما زال مطلوباً.
    3. العبء، مخصوماً منه قليلاً لصاحب مادة في ذلك اليوم لا يحرس فيه (ملاحظة «كفاءة الحضور»).
    4. القرعة بين المتساوين."""
    partners = defaultdict(set)
    for pair in settings.get('professorPartnerships', []) or []:
        if len(pair) == 2:
            a, b = pair[0].strip(), pair[1].strip()
            partners[a].add(b)
            partners[b].add(a)
    owner_days = defaultdict(set)
    for exam in all_exams:
        owner = str(exam.get('professor') or '').strip()
        if owner:
            owner_days[owner].add(exam['date'])
    use_targets = bool(settings.get('enableCustomTargets') and settings.get('customTargetPatterns'))
    w_large = float(settings.get('largeHallWeight', 3.0))
    totals = _guard_totals(all_exams, per_large)
    first_set, last_set = boundary_flags(settings) if soft_weights(settings)['boundary'] else (set(), set())
    day_times = defaultdict(set)
    for exam in all_exams:
        day_times[exam['date']].add(exam['time'])
    bounds = {d: (min(ts), max(ts)) for d, ts in day_times.items()}

    def rank(candidates, exam, idx, prof_assignments, prof_large_counts, prof_workload):
        date = exam['date']
        big = idx < _large_slots(exam, per_large)
        view = None
        if use_targets:
            stats = {p: {'large': prof_large_counts.get(p, 0),
                         'other': len(prof_assignments.get(p, [])) - prof_large_counts.get(p, 0)}
                     for p in set(prof_assignments) | set(candidates)}
            view = _pattern_view(settings, stats, totals)

        def day_idx(ds):
            return {date_map.get(x) for x in ds if date_map.get(x) is not None}

        def key(p):
            ds = {e['date'] for e in prof_assignments.get(p, [])}
            hard, soft = 0, 0
            if date not in ds:
                pattern = duty_patterns.get(p, 'flexible_2_days')
                new = ds | {date}
                hard += int(not _pattern_ok(pattern, day_idx(new))) - int(not _pattern_ok(pattern, day_idx(ds)))
                for q in partners.get(p, ()):
                    qd = {e['date'] for e in prof_assignments.get(q, [])}
                    hard += int(new != qd) - int(ds != qd)
                if date in owner_days.get(p, ()):
                    soft = -1
            gain = 0
            if view:
                individual, targets, actual = view
                l, o = prof_large_counts.get(p, 0), len(prof_assignments.get(p, [])) - prof_large_counts.get(p, 0)
                nxt = (l + 1, o) if big else (l, o + 1)
                if p in individual:
                    t = individual[p]
                    gain = 2 if (nxt[0] <= t[0] and nxt[1] <= t[1]) else 0
                else:
                    gain = 1 if actual.get(nxt, 0) < targets.get(nxt, 0) else 0
            # بداية العمل ونهايته: هل يصير هذا الموضع أولَ فترة من أول أيامه أو آخرَ فترة من آخرها؟
            edge = 0
            if p in first_set or p in last_set:
                days = ds | {date}
                if p in first_set and date == min(days) and exam['time'] == bounds[date][0]:
                    edge += 1
                if p in last_set and date == max(days) and exam['time'] == bounds[date][1]:
                    edge += 1
            return (hard, edge, -gain, prof_workload.get(p, 0) + soft * w_large, random.random())

        return min(candidates, key=key)

    return rank


def run_large_neighborhood_search(
    initial_schedule, settings, all_professors, duty_patterns, date_map, log_q, locked_guards=set(), stop_event=None
):
    log_q.put(_(">>> تشغيل LNS (النسخة النهائية المدمجة والمحسّنة)..."))

    iterations = int(settings.get('lnsIterations', 100))
    initial_destroy_fraction = float(settings.get('lnsDestroyFraction', 0.2))
    min_destroy_fraction = 0.05
    destroy_fraction_decay_rate = 0.995
    initial_temp = 10.0
    cooling_rate = 0.99
    
    settings_for_validation = {
        'dutyPatterns': duty_patterns,
        'unavailableDays': settings.get('unavailableDays', {}),
        'maxShifts': settings.get('maxShifts', '0'),
        'maxLargeHallShifts': settings.get('maxLargeHallShifts', '2'),
        'exclusiveProfessors': settings.get('exclusiveProfessors', []),
        'guardsLargeHall': settings.get('guardsLargeHall', 4),
        'enableCustomTargets': settings.get('enableCustomTargets', False),
        'customTargetPatterns': settings.get('customTargetPatterns', []),
        'professorTargets': settings.get('professorTargets', {})
    }
    large_hall_weight = float(settings.get('largeHallWeight', 3.0))
    other_hall_weight = float(settings.get('otherHallWeight', 1.0))
    red_offsets = reduction_offsets(settings, all_professors, initial_schedule)   # المخفَّف عنهم يبدون أثقل
    per_large = int(settings.get('guardsLargeHall', 4))

    current_solution = copy.deepcopy(initial_schedule)
    best_solution_so_far = copy.deepcopy(current_solution)
    
    current_cost = calculate_cost(current_solution, settings, all_professors, duty_patterns, date_map)
    best_cost_so_far = current_cost
    log_q.put(_("... [LNS] التكلفة الأولية = {cost}").format(cost=format_cost_tuple(current_cost)))

    temp = initial_temp
    dynamic_destroy_fraction = initial_destroy_fraction

    for i in range(iterations):
        if stop_event and stop_event.is_set(): break
            
        percent_complete = int(((i + 1) / iterations) * 100)
        log_q.put(f"PROGRESS:{percent_complete}")
        
        ruined_solution = copy.deepcopy(current_solution)

        # --- 1. مرحلة التدمير (Destroy) ---
        duties_to_destroy = []
        for day in ruined_solution.values():
            for slot in day.values():
                for exam in slot:
                    for g_idx, guard in enumerate(exam.get('guards', [])):
                        if guard != '**نقص**' and (exam.get('uuid'), guard) not in locked_guards:
                            duties_to_destroy.append({'exam': exam, 'guard_index': g_idx})

        random.shuffle(duties_to_destroy)
        if i % 2 == 0 and current_cost[1] > 0:
            # هدم موجَّه: حراسات من عليهم خطأ صارم أولاً، فيُعاد توزيعها مع مراعاة القيود
            bad = _lns_violators(ruined_solution, settings, duty_patterns, date_map, per_large)
            if bad:
                duties_to_destroy.sort(key=lambda d: d['exam']['guards'][d['guard_index']].strip() not in bad)
        num_to_destroy = int(len(duties_to_destroy) * dynamic_destroy_fraction)
        
        for j in range(min(num_to_destroy, len(duties_to_destroy))):
            duty_info = duties_to_destroy[j]
            duty_info['exam']['guards'][duty_info['guard_index']] = '**نقص**'

        # --- 2. مرحلة الإصلاح الذكي (Repair) ---
        # الأعباء وحراسات القاعات الكبيرة حسب موضع الحارس، كما في التقرير ودالة التكلفة
        all_exams_in_ruined = [exam for day in ruined_solution.values() for slot in day.values() for exam in slot]
        prof_assignments, prof_large_counts, prof_workload = _guard_loads(
            all_exams_in_ruined, per_large, large_hall_weight, other_hall_weight, red_offsets)
        rank = _make_candidate_ranker(settings, duty_patterns, date_map, all_exams_in_ruined, per_large)

        shortage_slots = []
        for exam in all_exams_in_ruined:
            for idx, guard in enumerate(exam.get('guards', [])):
                if guard == '**نقص**':
                    shortage_slots.append({'exam': exam, 'index_to_fill': idx})
        random.shuffle(shortage_slots)

        for repair_info in shortage_slots:
            exam_to_repair = repair_info['exam']
            idx = repair_info['index_to_fill']
            in_large = idx < _large_slots(exam_to_repair, per_large)
            repair_duty_weight = large_hall_weight if in_large else other_hall_weight

            valid_candidates = [prof for prof in all_professors
                                if prof not in exam_to_repair.get('guards', [])
                                and _valid_at_position(prof, exam_to_repair, idx, prof_assignments, prof_large_counts, settings_for_validation, date_map)]

            if valid_candidates:
                best_prof_found = rank(valid_candidates, exam_to_repair, idx, prof_assignments, prof_large_counts, prof_workload)
                exam_to_repair['guards'][idx] = best_prof_found
                prof_assignments[best_prof_found].append(exam_to_repair)
                prof_workload[best_prof_found] += repair_duty_weight
                if in_large:
                    prof_large_counts[best_prof_found] += 1

        # --- 3. مرحلة القبول (Acceptance) باستخدام معادلة الحرارة ---
        repaired_solution = ruined_solution
        new_cost = calculate_cost(repaired_solution, settings, all_professors, duty_patterns, date_map)
        
        weights = (100000, 50000, 10, 1, 100) # أوزان العقوبات للطاقة (والأخيرة للمرنة المقدَّمة على الانحراف)
        current_energy = sum(c * w for c, w in zip(current_cost, weights))
        new_energy = sum(c * w for c, w in zip(new_cost, weights))
        
        # احتمال القبول ≤ 1 دائماً (أُسّ غير موجب) حتى لا يفيض math.exp
        accept_prob = math.exp(min(0.0, (current_energy - new_energy) / temp)) if temp > 0 else 0
        if new_cost < current_cost or random.random() < accept_prob:
            current_solution, current_cost = repaired_solution, new_cost
        
        if current_cost < best_cost_so_far:
            best_cost_so_far = current_cost
            best_solution_so_far = copy.deepcopy(current_solution)
            log_q.put(_("... [LNS] دورة {cycle}: تم إيجاد حل أفضل بتكلفة = {cost}").format(cycle=i+1, cost=format_cost_tuple(best_cost_so_far)))
        

        temp *= cooling_rate
        dynamic_destroy_fraction = max(min_destroy_fraction, dynamic_destroy_fraction * destroy_fraction_decay_rate)

    log_q.put(_("✓ انتهى LNS المحسن بأفضل تكلفة: {cost}").format(cost=format_cost_tuple(best_cost_so_far)))
    
    final_assignments, final_large_counts, final_workload = _guard_loads(
        [e for d in best_solution_so_far.values() for sl in d.values() for e in sl],
        per_large, large_hall_weight, other_hall_weight)

    return best_solution_so_far, final_assignments, final_workload, final_large_counts

# ===================================================================
# 6. المحرك الشامل (Unified LNS V16) - هجين يجمع الإصلاح والتحسين
# ===================================================================
def _guard_totals(exams, per_large):
    """عدد مواضع الحراسة في الجدول: (في القاعات الكبيرة، في غيرها)، ومنها مواضع النقص."""
    total_large = sum(_large_slots(e, per_large) for e in exams)
    return total_large, sum(len(e.get('guards', [])) for e in exams) - total_large


def _adjust_targets(targets, need_large, need_other, settings):
    """التخفيف يترك حراسات لا نمط لها: تُوزَّع على أنماط الباقين ليطابق مجموعُها مجموعَ الحراسات.
    كل حراسة ناقصة تُضاف إلى نمط دون تجاوز الحد الأقصى للحراسات وحد القاعات الكبيرة،
    والحراسة الكبيرة إن لم تُقبل زيادةً تؤخذ مكان حراسة أخرى (فتبقى أخرى تُضاف بعدها).
    الترتيب في الاختيار: أن ينتهي الأستاذ إلى نمط موجود، ثم الأكثر عدداً من الأنماط
    (فلا يُمسّ نمط خاص بأستاذ أو اثنين ما وُجد غيره)، ثم الأقل تغييراً، ثم الأخف عبئاً.
    والزائد يُنقص بالترتيب نفسه. يعيد الأنماط بعد التصحيح."""
    t = Counter({k: v for k, v in targets.items() if v > 0})
    existing = set(t)
    max_s = _parse_limit(settings.get('maxShifts'), '0')
    max_l = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    wl, wo = float(settings.get('largeHallWeight', 3.0)), float(settings.get('otherHallWeight', 1.0))
    load = lambda k: k[0] * wl + k[1] * wo
    dl = need_large - sum(k[0] * c for k, c in t.items())
    do = need_other - sum(k[1] * c for k, c in t.items())

    def ok(k):
        return k[0] >= 0 and k[1] >= 0 and k[0] <= max_l and k[0] + k[1] <= max_s

    for _guard in range(1000):
        if dl > 0:
            steps = [((1, 0), 0), ((1, -1), 1)]          # كبيرة زائدة، أو كبيرة مكان أخرى
        elif do > 0:
            steps = [((0, 1), 0)]
        elif dl < 0:
            steps = [((-1, 0), 0), ((-1, 1), -1)]        # كبيرة أقل، أو أخرى مكانها
        elif do < 0:
            steps = [((0, -1), 0)]
        else:
            break
        grow = dl > 0 or (dl == 0 and do > 0)
        opts = []
        for old, c in t.items():
            for (sl, so), side in steps:
                new = (old[0] + sl, old[1] + so)
                if ok(new):
                    opts.append(((new not in existing, -c, abs(side), load(new) if grow else -load(new)), old, new, sl, so))
        if not opts:
            break
        _key, old, new, sl, so = min(opts)
        t[old] -= 1
        if t[old] <= 0:
            del t[old]
        t[new] += 1
        dl -= sl
        do -= so
    return t


def rebalance_target_patterns(settings, professors, total_large, total_other):
    """زر «تحديث الأنماط»: جدول الأنماط المستهدفة بعد مطابقته مجموعَ الحراسات (كبيرة، أخرى)،
    بالتصحيح نفسه الذي يجريه التوليد. يُصحَّح كلما خالف المجموع، بتخفيف أو دونه.
    الجدول بصيغته المحفوظة: المعيَّنون بالاسم معدودون في أنماطهم، والمخفَّف عنهم في النمط الأكثر عدداً.
    يعيد (الأنماط الجديدة، هل طابقت المجموع)."""
    stats = {p: {'large': 0, 'other': 0} for p in professors}
    individual, others, _a = _pattern_view(settings, stats)
    need_l = total_large - sum(t[0] for t in individual.values())
    need_o = total_other - sum(t[1] for t in individual.values())
    adjusted = _adjust_targets(others, need_l, need_o, settings)
    matches = (sum(k[0] * c for k, c in adjusted.items()) == need_l
               and sum(k[1] * c for k, c in adjusted.items()) == need_o)
    table = Counter(adjusted)
    named = {p: t for p, t in named_targets(settings).items() if p in stats}
    table.update(named.values())
    reduced, base = reduced_targets(settings)
    reduced = {p: t for p, t in reduced.items() if p in stats and p not in named}
    if base and reduced:
        table[base] += len(reduced)
    order = []
    for p in settings.get('customTargetPatterns') or []:
        try:
            k = (int(p.get('large', 0)), int(p.get('other', 0)))
        except (TypeError, ValueError):
            continue
        if k not in order:
            order.append(k)
    order += sorted((k for k in table if k not in order), key=lambda k: (-k[0], -k[1]))
    new = [{'large': k[0], 'other': k[1], 'count': table[k]} for k in order if table.get(k, 0) > 0]
    return new, matches


def target_adjustment_note(settings, schedule, all_professors):
    """رسالة للسجل: كيف عُدّلت أعداد الأنماط المستهدفة بعد التخفيف (أو None إن لم يلزم تعديل)."""
    if not (settings.get('enableCustomTargets') and settings.get('customTargetPatterns')):
        return None
    stats = {p: {'large': 0, 'other': 0} for p in all_professors}
    exams = [e for d in schedule.values() for sl in d.values() for e in sl]
    totals = _guard_totals(exams, int(settings.get('guardsLargeHall', 4)))
    individual, before, _a = _pattern_view(settings, stats)
    _i, after, _a = _pattern_view(settings, stats, totals)
    if before == after:
        return None
    changes = ['{l}+{o}: {a} → {b}'.format(l=k[0], o=k[1], a=before.get(k, 0), b=after.get(k, 0))
               for k in sorted(set(before) | set(after), key=lambda k: (-k[0], -k[1]))
               if before.get(k, 0) != after.get(k, 0)]
    note = _("ℹ️ التخفيف ترك حراسات بلا نمط، فعُدّلت أعداد الأنماط المستهدفة للباقين لتطابق مجموع الحراسات: {changes}").format(changes='، '.join(changes))
    left_l = totals[0] - sum(t[0] for t in individual.values()) - sum(k[0] * c for k, c in after.items())
    left_o = totals[1] - sum(t[1] for t in individual.values()) - sum(k[1] * c for k, c in after.items())
    if left_l or left_o:
        note += '\n' + _("⚠️ تعذّر توزيع الباقي كله دون تجاوز الحد الأقصى للحراسات (كبيرة: {l}، أخرى: {o})، فسيخرج بعض الأساتذة عن أنماطهم.").format(l=left_l, o=left_o)
    return note


def _pattern_view(settings, prof_stats, totals=None):
    """مع الأنماط المستهدفة: (أهداف فردية {أستاذ: (كبيرة، أخرى)}، أعداد الأنماط للباقين، الأعداد الفعلية للباقين).
    الفرديون: المعيَّنون بالاسم والمخفَّف عنهم، كما في دالة التكلفة."""
    targets = Counter()
    for p in settings.get('customTargetPatterns') or []:
        try:
            targets[(int(p.get('large', 0)), int(p.get('other', 0)))] += int(p.get('count', 0))
        except (TypeError, ValueError):
            continue
    individual = {p: t for p, t in named_targets(settings).items() if p in prof_stats}
    targets.subtract(Counter(individual.values()))
    reduced, base = reduced_targets(settings)
    reduced = {p: t for p, t in reduced.items() if p in prof_stats and p not in individual}
    if base and reduced:
        targets.subtract(Counter({base: len(reduced)}))
    individual.update(reduced)
    targets = Counter({k: v for k, v in targets.items() if v > 0})
    if reduced and totals is not None:
        # التخفيف يترك حراسات بلا نمط: تُوزَّع على أنماط الباقين ليطابق المجموع
        targets = _adjust_targets(targets, totals[0] - sum(t[0] for t in individual.values()),
                                  totals[1] - sum(t[1] for t in individual.values()), settings)
    actual = Counter((s['large'], s['other']) for p, s in prof_stats.items() if p not in individual)
    return individual, targets, actual


def _valid_at_position(prof, exam, index, prof_assignments, prof_large_counts, settings, date_map):
    """هل يصلح prof للموضع index من حراس الامتحان؟ is_assignment_valid تفحص «الموضع التالي الفارغ»،
    فنعطيها نسخة من الامتحان قبل هذا الموضع ليكون الموضع المفحوص هو نفسه (كبيرة أو أخرى)."""
    view = dict(exam)
    view['guards'] = ['_'] * index
    return is_assignment_valid(prof, view, prof_assignments, prof_large_counts, settings, date_map)


def _pattern_ok(pattern, days_idx):
    """هل تحقق مجموعة أيام (أرقامها في خريطة الأيام) نمط الأستاذ؟ لا حراسة إطلاقاً لا تُعدّ مخالفة."""
    n = len(days_idx)
    if n == 0 or pattern == 'unlimited':
        return True
    if pattern == 'one_day_only':
        return n == 1
    if pattern == 'flexible_2_days':
        return n == 2
    if pattern == 'consecutive_strict':
        s = sorted(days_idx)
        return n == 2 and s[1] - s[0] == 1
    if pattern == 'flexible_3_days':
        return 2 <= n <= 3
    return True


def _hard_targets(prof_duties, settings, duty_patterns, date_map, locked_guards):
    """ما يُصلح الأخطاء الصارمة القائمة:
    - إزالة حراسة بعينها (يوم غياب، تعارض في الفترة، تجاوز السقف أو سقف الكبيرة)،
    - إزالة يوم كامل (نمط زائد الأيام، أو يوم يجمعه بمن يُمنع اجتماعه به)،
    - إضافة يوم (نمط ناقص الأيام)،
    - مواءمة شريكين (يأخذ أحدهما أيام الآخر).
    يعيد (إزالات مفردة، إزالات أيام، إضافات، أزواج)."""
    unavailable = settings.get('unavailableDays', {})
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    per_large = int(settings.get('guardsLargeHall', 4))
    single, days_out, adds, pairs = [], [], [], []

    def free(prof, duty):
        return (duty['exam'].get('uuid'), prof) not in locked_guards

    days_of = {}
    for prof, duties in prof_duties.items():
        by_day = defaultdict(list)
        for d in duties:
            by_day[d['exam']['date']].append(d)
        days_of[prof] = by_day
        movable = [d for d in duties if free(prof, d)]
        seen = set()
        for d in movable:
            slot = (d['exam']['date'], d['exam']['time'])
            if d['exam']['date'] in unavailable.get(prof, []) or slot in seen:
                single.append((prof, d))
            seen.add(slot)
        if len(duties) > max_shifts and movable:
            single.append((prof, random.choice(movable)))
        large = [d for d in movable if d['guard_index'] < per_large * sum(1 for h in d['exam'].get('halls', []) if h.get('type') == 'كبيرة')]
        if large and len(large) > max_large:
            single.append((prof, random.choice(large)))
        pattern = duty_patterns.get(prof, 'flexible_2_days')
        idx = [date_map.get(day, -1) for day in by_day]
        if _pattern_ok(pattern, idx):
            continue
        n = len(by_day)
        need_more = pattern in ('flexible_2_days', 'consecutive_strict', 'flexible_3_days') and n == 1
        if not need_more:
            fewest = min(by_day, key=lambda day: (len(by_day[day]), random.random()))
            days_out.append((prof, fewest))
        if need_more or (pattern == 'consecutive_strict' and n == 2):
            adds.append(prof)

    def days(p):
        return set(days_of.get(p, {}).keys())

    for pair in settings.get('professorPartnerships', []) or []:
        if len(pair) == 2:
            a, b = str(pair[0]).strip(), str(pair[1]).strip()
            if days(a) != days(b):
                pairs.append((a, b))
    for pair in settings.get('exclusiveProfessors', []) or []:
        if len(pair) == 2:
            a, b = str(pair[0]).strip(), str(pair[1]).strip()
            for day in days(a) & days(b):
                days_out.append((random.choice((a, b)), day))
    return single, days_out, adds, pairs


def _apply_hard_move(prof_duties, prof_assignments, prof_large_counts, prof_stats, settings, duty_patterns,
                     date_map, locked_guards, all_professors, weights, schedule=None):
    """حركة تستهدف خطأً صارماً. لا تُحدث في غير المستهدف مخالفة نمط جديدة:
    لا يُعطى أستاذ يوماً لا يسمح به نمطه، ولا يُؤخذ من أستاذ آخرُ حراسة في يوم إن كان ذلك يكسر نمطه.
    تعيد True إن عُدِّل الجدول (القبول بعدها لدالة التكلفة كالعادة)."""
    single, days_out, adds, pairs = _hard_targets(prof_duties, settings, duty_patterns, date_map, locked_guards)
    kinds = [k for k, lst in (('single', single), ('day', days_out), ('add', adds), ('pair', pairs)) if lst]
    if not kinds:
        return False

    def load(p):
        s = prof_stats.get(p, {'large': 0, 'other': 0})
        return s['large'] * weights[0] + s['other'] * weights[1]

    def pdays(p):
        return {e['date'] for e in prof_assignments.get(p, [])}

    def pattern_after(p, gained=(), lost=()):
        d = (pdays(p) | set(gained)) - set(lost)
        return _pattern_ok(duty_patterns.get(p, 'flexible_2_days'), [date_map.get(x, -1) for x in d])

    def can_take(p, duty, exclude=()):
        exam, idx, day = duty['exam'], duty['guard_index'], duty['exam']['date']
        if p in exclude or p in exam.get('guards', []):
            return False
        if day not in pdays(p) and not pattern_after(p, gained=[day]):
            return False              # يوم جديد يكسر نمطه
        return _valid_at_position(p, exam, idx, prof_assignments, prof_large_counts, settings, date_map)

    def can_give(p, duty):
        """يمكن أن يتنازل p عن هذه الحراسة دون أن ينكسر نمطه؟"""
        if (duty['exam'].get('uuid'), p) in locked_guards:
            return False
        day = duty['exam']['date']
        same_day = sum(1 for e in prof_assignments.get(p, []) if e['date'] == day)
        return same_day > 1 or pattern_after(p, lost=[day])

    def recipient(duty, donor, exclude=()):
        day = duty['exam']['date']
        cands = [p for p in all_professors if p != donor and can_take(p, duty, exclude)]
        if not cands:
            return None
        # من يعمل في ذلك اليوم أولاً، ثم الأخف عبئاً
        cands.sort(key=lambda p: (day not in pdays(p), load(p), random.random()))
        return cands[0]

    def move(duty, frm, to):
        prof_assignments[frm] = [e for e in prof_assignments.get(frm, []) if e is not duty['exam']]
        prof_assignments[to].append(duty['exam'])

    def give_day(prof, day, plan, exclude=()):
        """يخطط نقل كل حراسات prof في يوم day إلى غيره. False إن تعذّر واحدة منها."""
        for d in [d for d in prof_duties.get(prof, []) if d['exam']['date'] == day]:
            if (d['exam'].get('uuid'), prof) in locked_guards:
                return False
            r = recipient(d, prof, exclude)
            if not r:
                return False
            plan.append((d, r))
            move(d, prof, r)
        return True

    def take_day(prof, day, plan, exclude=()):
        """يخطط إعطاء prof حراسة واحدة في يوم day من أستاذ يستطيع التنازل عنها (غير من في exclude)."""
        pool = [(donor, d) for donor, duties in prof_duties.items() if donor != prof and donor not in exclude
                for d in duties if d['exam']['date'] == day and prof not in d['exam'].get('guards', [])]
        random.shuffle(pool)
        pool.sort(key=lambda x: -load(x[0]))      # الأثقل يتبرع أولاً
        for donor, d in pool[:300]:
            if any(d is q for q, _r in plan):
                continue
            if can_give(donor, d) and _valid_at_position(prof, d['exam'], d['guard_index'], prof_assignments, prof_large_counts, settings, date_map):
                plan.append((d, prof))
                move(d, donor, prof)
                return True
        return False

    plan = []
    kind = random.choice(kinds)
    if kind == 'single':
        prof, duty = random.choice(single)
        r = recipient(duty, prof)
        if not r:
            return False
        plan.append((duty, r))
    elif kind == 'day':
        prof, day = random.choice(days_out)
        if not give_day(prof, day, plan):
            return False
    elif kind == 'add':
        prof = random.choice(adds)
        mine = pdays(prof)
        options = [d for d in date_map if d not in mine]
        random.shuffle(options)
        # يوم يجعل نمطه صحيحاً
        options = [d for d in options if pattern_after(prof, gained=[d])]
        if not (options and take_day(prof, options[0], plan)):
            # تعذّر إكمال أيامه حول يومه الحالي (مثلاً اليوم المجاور غير متاح): ننقله إلى أيام أخرى صالحة
            pattern = duty_patterns.get(prof, 'flexible_2_days')
            ordered = sorted(date_map, key=date_map.get)
            if pattern == 'consecutive_strict':
                sets = [(x, y) for x, y in zip(ordered, ordered[1:]) if date_map[y] - date_map[x] == 1]
            else:
                sets = [(x, y) for i, x in enumerate(ordered) for y in ordered[i + 1:]]
            unavailable = set(settings.get('unavailableDays', {}).get(prof, []))
            sets = [s for s in sets if not (set(s) & unavailable) and set(s) != mine]
            if not sets:
                return False
            # حراسته المثبَّتة (امتحان مادته) لا تُنقل وحدها: يجب أن يكون يومها ضمن الأيام الجديدة
            locked = [d for d in prof_duties.get(prof, []) if (d['exam'].get('uuid'), prof) in locked_guards]
            locked_days = {d['exam']['date'] for d in locked}
            good = [s for s in sets if locked_days <= set(s)]
            if good:
                chosen = random.choice(good)
            elif len(locked) == 1 and schedule is not None and settings.get('examSchedule') and not settings.get('pinnedSubjects'):
                # ننقل امتحان مادته إلى أحد الأيام الجديدة (فترة فارغة، وإلا تبادلاً مع امتحان من مستواه)،
                # ثم نكمل نقل بقية حراساته في الحركة نفسها
                chosen = random.choice(sets)
                exam = locked[0]['exam']
                slots = [s for s in _relocation_slots(exam, schedule, settings) if s[0] in chosen]
                if slots:
                    _relocate_exam(schedule, exam, *random.choice(slots), settings, all_professors, locked_guards,
                                   prof_assignments, prof_large_counts, date_map)
                else:
                    partners = [e for d in chosen for es in schedule.get(d, {}).values() for e in es
                                if e is not exam and e.get('level') == exam.get('level')]
                    if not partners:
                        return False
                    if not _swap_exam_slots(schedule, exam, random.choice(partners), settings, all_professors, locked_guards,
                                            prof_assignments, prof_large_counts, date_map):
                        return False
                prof_duties = defaultdict(list)       # الحراسات تغيّرت مواضعها: نعيد بناءها
                for es in schedule.values():
                    for lst in es.values():
                        for e in lst:
                            for i, g in enumerate(e.get('guards', [])):
                                if g != '**نقص**':
                                    prof_duties[g].append({'exam': e, 'guard_index': i})
                mine = pdays(prof)
            else:
                return False
            for day in sorted(mine - set(chosen)):
                if not give_day(prof, day, plan):
                    return False
            for day in chosen:
                if day not in pdays(prof) and not take_day(prof, day, plan):
                    return False
    else:
        a, b = random.choice(pairs)
        da, db = pdays(a), pdays(b)
        # الأيام المشتركة المطلوبة: أيام أحدهما، أو ما يشتركان فيه، أو مجموع أيامهما، مما يناسب نمطيهما
        options = [da, db] + ([da & db] if da & db else []) + [da | db]
        fits = [t for t in options if all(_pattern_ok(duty_patterns.get(p, 'flexible_2_days'), [date_map.get(x, -1) for x in t]) for p in (a, b))]
        target = random.choice(fits or [da, db])
        for p, other in ((a, b), (b, a)):
            for day in sorted(pdays(p) - target):
                if not give_day(p, day, plan, exclude=(other,)):
                    return False
        for p, other in ((a, b), (b, a)):
            for day in sorted(target - pdays(p)):
                if not take_day(p, day, plan, exclude=(other,)):   # لا يُؤخذ اليوم من الشريك نفسه
                    return False
    for d, r in plan:
        d['exam']['guards'][d['guard_index']] = r
    return bool(plan)


def _exam_levels(exam):
    lv = exam.get('levels_list')
    if lv:
        return [clean_string_for_matching(l) for l in lv]
    return [clean_string_for_matching(l) for l in str(exam.get('level', '')).split(' + ') if l.strip()]


def _slot_levels(slot):
    """(أساسية، احتياطية) لفترة من إعدادات أيام الامتحان، مع دعم الصيغة القديمة."""
    pri = slot.get('primary_levels') or (slot.get('levels', []) if slot.get('type') == 'primary' else [])
    res = slot.get('reserve_levels') or (slot.get('levels', []) if slot.get('type') == 'reserve' else [])
    return {clean_string_for_matching(l) for l in pri}, {clean_string_for_matching(l) for l in res}


def _relocation_slots(exam, schedule, settings):
    """الفترات التي يمكن نقل الامتحان إليها، بقواعد التوزيع الأولي نفسها:
    فترة أساسية لأحد مستوياته، أو احتياطية إن كان الامتحان أصلاً في فترة احتياطية (فلا يُستعمل الاحتياط إلا للفائض)،
    مع خلو قاعاته فيها، واحترام مجموعات العزل في الفترات الاحتياطية."""
    exam_schedule = settings.get('examSchedule') or {}
    levels = set(_exam_levels(exam))
    if not levels or not exam_schedule:
        return []
    iso = {}
    for g, lvls in (settings.get('isolation_groups') or {}).items():
        for l in lvls:
            iso[clean_string_for_matching(l)] = g
    group_of = lambda e: next((iso[l] for l in _exam_levels(e) if l in iso), None)
    my_group = group_of(exam)
    halls = {h.get('name') for h in exam.get('halls', [])}

    in_reserve = False
    for s in exam_schedule.get(exam['date'], []):
        if s.get('time') == exam['time']:
            pri, res = _slot_levels(s)
            in_reserve = not (levels & pri) and bool(levels & res)

    blocked = last_day_blocked_slots(settings)
    out = []
    for date, slots in exam_schedule.items():
        for s in slots:
            time = s.get('time')
            if (date, time) == (exam['date'], exam['time']) or (date, time) in blocked:
                continue
            pri, res = _slot_levels(s)
            as_primary = bool(levels & pri)
            as_reserve = in_reserve and bool(levels & res)
            if not (as_primary or as_reserve):
                continue
            others = [e for e in schedule.get(date, {}).get(time, []) if e is not exam]
            if any(h.get('name') in halls for e in others for h in e.get('halls', [])):
                continue
            if as_reserve and not as_primary and my_group is not None:
                if any(group_of(e) not in (None, my_group) for e in others):
                    continue      # فترة احتياطية مشفَّرة لمجموعة عزل أخرى
            out.append((date, time))
    return out


def _relocate_exam(schedule, exam, date, time, settings, all_professors, locked_guards,
                   prof_assignments, prof_large_counts, date_map):
    """ينقل الامتحان بحراسه إلى (date, time). الحراسة المثبَّتة (أستاذ المادة) تبقى معه،
    ومن صار من الحراس متعارضاً أو غائباً في الموعد الجديد يُستبدل بأستاذ صالح، وإلا فنقص."""
    old = schedule.get(exam['date'], {}).get(exam['time'], [])
    for i, e in enumerate(old):
        if e is exam:
            del old[i]
            break
    exam['date'], exam['time'] = date, time
    schedule.setdefault(date, {}).setdefault(time, []).append(exam)
    _repair_moved_guards(schedule, exam, settings, all_professors, locked_guards, prof_assignments, prof_large_counts, date_map)


def _swap_exam_slots(schedule, exam_a, exam_b, settings, all_professors, locked_guards,
                     prof_assignments, prof_large_counts, date_map):
    """يتبادل امتحانان من المستوى نفسه موعديهما: تنتقل المادة وأستاذها المثبَّت فقط، ويبقى بقية الحراس
    في فتراتهم (فلا تتغير أيامهم). يعيد False دون تعديل إن لم يكن أستاذ المادة متاحاً وفارغاً في الموعد الجديد."""
    unavailable = settings.get('unavailableDays', {})
    slot_of = {id(exam_a): (exam_a['date'], exam_a['time']), id(exam_b): (exam_b['date'], exam_b['time'])}
    if set(slot_of.values()) & last_day_blocked_slots(settings):
        return False      # لا تدخل مادة حصة ممنوعة (وما كان فيها بمخطط يدوي يبقى مكانه)
    moves = []          # (الامتحان الذي يغادره المثبَّت، موضعه، الامتحان الذي يصل إليه)
    for src, dst in ((exam_a, exam_b), (exam_b, exam_a)):
        owner = src.get('professor')
        if owner and (src.get('uuid'), owner) in locked_guards and owner in src.get('guards', []):
            moves.append((src, src['guards'].index(owner), dst))
    movers = {src['professor'] for src, _i, _d in moves}
    for src, idx, dst in moves:
        owner = src['professor']
        d, t = slot_of[id(dst)]
        if d in unavailable.get(owner, []):
            return False
        if any(owner in e.get('guards', []) for e in schedule.get(d, {}).get(t, []) if e is not dst):
            return False
        # من يأخذ مكانه في فترته القديمة: حارس الموضع نفسه في الامتحان الآخر
        if idx >= len(dst.get('guards', [])):
            return False
        g = dst['guards'][idx]
        if g != '**نقص**' and g not in movers:     # مثبَّت الامتحان الآخر يتبادل معه، ويُفحص في دوره
            if (dst.get('uuid'), g) in locked_guards:
                return False
            sd, st = slot_of[id(src)]
            if sd in unavailable.get(g, []) or any(g in e.get('guards', []) for e in schedule.get(sd, {}).get(st, []) if e is not src):
                return False
            if not _day_ok_for(g, sd, prof_assignments, settings, date_map, exclude=dst):
                return False      # لا نكسر نمط الحارس الذي يأخذ مكانه
    if len(moves) == 2 and moves[0][1] == moves[1][1]:
        moves = moves[:1]          # المثبَّتان في الموضع نفسه: تبادل واحد ينقل كليهما
    keys = ('subject', 'professor', 'halls', 'levels_list', 'uuid')
    props_a = {k: exam_a[k] for k in keys if k in exam_a}
    props_b = {k: exam_b[k] for k in keys if k in exam_b}
    for src, idx, dst in moves:
        # المثبَّت ينتقل مع مادته: يتبادل موضعه مع حارس الموضع نفسه في الامتحان الآخر
        owner, g = src['guards'][idx], dst['guards'][idx]
        src['guards'][idx], dst['guards'][idx] = g, owner
        prof_assignments[owner] = [e for e in prof_assignments.get(owner, []) if e is not src] + [dst]
        if g != '**نقص**':
            prof_assignments[g] = [e for e in prof_assignments.get(g, []) if e is not dst] + [src]
    for k in keys:
        exam_a.pop(k, None); exam_b.pop(k, None)
    exam_a.update(props_b)
    exam_b.update(props_a)
    # الخانة المعنية تبقى في مكانها، لكن المادة (ومعها مثبَّتها) انتقلت: الحراس الآن في exam_a/exam_b الصحيحين
    return True


def _day_ok_for(p, date, prof_assignments, settings, date_map, exclude=None):
    """هل يُعطى p حراسة يوم date دون أن ينكسر نمطه؟ (من يعمل في ذلك اليوم مقبول دائماً)"""
    days = {e['date'] for e in prof_assignments.get(p, []) if e is not exclude}
    if date in days:
        return True
    pattern = (settings.get('dutyPatterns') or {}).get(p, 'flexible_2_days')
    return _pattern_ok(pattern, [date_map.get(x, -1) for x in days | {date}])


def _repair_moved_guards(schedule, exam, settings, all_professors, locked_guards, prof_assignments, prof_large_counts, date_map):
    """بعد نقل الامتحان إلى فترة فارغة: يبقى معه المثبَّت، ومن يعمل أصلاً في اليوم الجديد وهو فارغ في الفترة؛
    ويُستبدل غيرهم بأستاذ صالح لا ينكسر نمطه، وإلا فنقص."""
    date, time = exam['date'], exam['time']
    unavailable = settings.get('unavailableDays', {})
    for g in list(prof_assignments):
        prof_assignments[g] = [e for e in prof_assignments[g] if e is not exam]
    busy = {g for e in schedule[date][time] if e is not exam for g in e.get('guards', [])}
    for idx, g in enumerate(exam.get('guards', [])):
        if g == '**نقص**':
            continue
        locked = (exam.get('uuid'), g) in locked_guards
        works_that_day = any(e['date'] == date for e in prof_assignments.get(g, []))
        if locked or (works_that_day and g not in busy and date not in unavailable.get(g, [])
                      and not any(e['date'] == date and e['time'] == time for e in prof_assignments.get(g, []))):
            prof_assignments[g].append(exam)
            continue
        exam['guards'][idx] = '**نقص**'
    for idx, g in enumerate(exam.get('guards', [])):
        if g != '**نقص**':
            continue
        cands = [p for p in all_professors if p not in exam['guards'] and p not in busy
                 and _day_ok_for(p, date, prof_assignments, settings, date_map)
                 and _valid_at_position(p, exam, idx, prof_assignments, prof_large_counts, settings, date_map)]
        if cands:
            cands.sort(key=lambda p: (not any(e['date'] == date for e in prof_assignments.get(p, [])), random.random()))
            exam['guards'][idx] = cands[0]
            prof_assignments[cands[0]].append(exam)


def _apply_relocation_move(schedule, all_exams_flat, prof_subject_days, prof_guard_days, violators, settings,
                           all_professors, locked_guards, prof_assignments, prof_large_counts, date_map, prefer=None):
    """ينقل امتحان مادة إلى فترة صالحة فارغة من قاعاته:
    - امتحان أستاذ مخالف لقيد صارم يحرس مادته، إلى أي فترة صالحة،
    - أو امتحان أستاذ ليس من أيام حراسته (كفاءة الحضور)، إلى فترة في أحد أيام حراسته،
    - أو امتحان عشوائي أحياناً. تعيد True إن نُقل."""
    if settings.get('pinnedSubjects') or not settings.get('examSchedule'):
        return False
    picks = []
    owned_locked = [e for e in all_exams_flat if e.get('professor') in violators
                    and (e.get('uuid'), e.get('professor')) in locked_guards]
    if owned_locked:
        picks.append(('hard', random.choice(owned_locked)))
    misplaced = [e for e in all_exams_flat if e.get('professor') in prof_subject_days
                 and e['date'] not in prof_guard_days.get(e.get('professor'), set())]
    if misplaced:
        picks.append(('attend', random.choice(misplaced)))
    if all_exams_flat:
        picks.append(('random', random.choice(all_exams_flat)))
    if not picks:
        return False
    preferred = [x for x in picks if x[0] == prefer]
    kind, exam = random.choice(preferred or picks)
    slots = _relocation_slots(exam, schedule, settings)
    if kind == 'attend':
        wanted = prof_guard_days.get(exam.get('professor'), set())
        slots = [s for s in slots if s[0] in wanted]
    if slots:
        date, time = random.choice(slots)
        _relocate_exam(schedule, exam, date, time, settings, all_professors, locked_guards,
                       prof_assignments, prof_large_counts, date_map)
        return True
    # لا فترة فارغة: يتبادل موعده مع امتحان من مستواه في يوم آخر (المطلوب إن كان لكفاءة الحضور)
    wanted = prof_guard_days.get(exam.get('professor'), set()) if kind == 'attend' else None
    partners = [e for e in all_exams_flat if e is not exam and e.get('level') == exam.get('level')
                and e['date'] != exam['date'] and (wanted is None or e['date'] in wanted)]
    if not partners:
        return False
    return _swap_exam_slots(schedule, exam, random.choice(partners), settings, all_professors, locked_guards,
                            prof_assignments, prof_large_counts, date_map)


def _subject_boundary_move(schedule, all_exams_flat, settings, all_professors, locked_guards,
                           prof_assignments, prof_large_counts, date_map):
    """ينقل امتحان مادة أستاذ مؤشَّر عليه من الفترة الحدّية (أولى أول أيام حراسته أو أخيرة آخرها):
    إلى فترة صالحة فارغة من قاعاته، وإلا يتبادل موعده مع امتحان من مستواه في فترة أخرى
    (من اليوم نفسه أولاً). والحكم للتكلفة بعدها. المخطط المثبَّت لا يُمسّ."""
    if settings.get('pinnedSubjects') or not settings.get('examSchedule'):
        return False
    viol = subject_boundary_violations(schedule, settings)
    if not viol:
        return False
    _p, day, time, _kind, exam = random.choice(viol)
    slots = [s for s in _relocation_slots(exam, schedule, settings) if s != (day, time)]
    if slots:
        same_day = [s for s in slots if s[0] == day]
        date, t = random.choice(same_day or slots)
        _relocate_exam(schedule, exam, date, t, settings, all_professors, locked_guards,
                       prof_assignments, prof_large_counts, date_map)
        return True
    partners = [e for e in all_exams_flat if e is not exam and e.get('level') == exam.get('level')
                and (e['date'], e['time']) != (day, time)]
    if not partners:
        return False
    random.shuffle(partners)
    partners.sort(key=lambda e: e['date'] != day)
    for partner in partners[:3]:
        if _swap_exam_slots(schedule, exam, partner, settings, all_professors, locked_guards,
                            prof_assignments, prof_large_counts, date_map):
            return True
    return False


def _pattern_swap_move(prof_duties, prof_assignments, prof_large_counts, prof_stats, settings, date_map,
                       locked_guards, all_professors, per_large, totals=None):
    """مع الأنماط المستهدفة: يتبادل أستاذان حراستين من نوعين مختلفين (كبيرة بأخرى)،
    فيقترب كلاهما من نمطه دون أن يتغير عدد حراسات أي منهما.
    حركة التبرع وحدها تغيّر عددي الأستاذين معاً، فلا تصل إلى نمط مثل (1، 4) من (3، 2)."""
    individual, targets, actual = _pattern_view(settings, prof_stats, totals)
    over = {k for k, a in actual.items() if a > targets.get(k, 0)}

    def dist(p, st):
        t = individual[p]
        return abs(st[0] - t[0]) + abs(st[1] - t[1])

    donors = [p for p, s in prof_stats.items()
              if (p in individual and (s['large'], s['other']) != individual[p])
              or (p not in individual and (s['large'], s['other']) in over)]
    random.shuffle(donors)
    for p in donors[:6]:
        s = prof_stats[p]
        if p in individual:
            tl, to = individual[p]
            if s['large'] > tl and s['other'] < to:
                give_large = True
            elif s['large'] < tl and s['other'] > to:
                give_large = False
            else:
                continue
        else:
            give_large = random.random() < 0.5
        mine = [d for d in prof_duties.get(p, [])
                if (d['guard_index'] < _large_slots(d['exam'], per_large)) == give_large
                and (d['exam'].get('uuid'), p) not in locked_guards]
        random.shuffle(mine)
        qs = [q for q in all_professors if q != p and q in prof_stats]
        random.shuffle(qs)
        for q in qs:
            sq = (prof_stats[q]['large'], prof_stats[q]['other'])
            newq = (sq[0] + (1 if give_large else -1), sq[1] + (-1 if give_large else 1))
            if min(newq) < 0:
                continue
            if q in individual:
                if dist(q, newq) >= dist(q, sq):
                    continue
            elif not (actual.get(newq, 0) < targets.get(newq, 0) or sq in over):
                continue
            theirs = [d for d in prof_duties.get(q, [])
                      if (d['guard_index'] < _large_slots(d['exam'], per_large)) != give_large
                      and (d['exam'].get('uuid'), q) not in locked_guards]
            random.shuffle(theirs)
            for d1 in mine[:4]:
                for d2 in theirs[:4]:
                    e1, i1, e2, i2 = d1['exam'], d1['guard_index'], d2['exam'], d2['guard_index']
                    if q in e1.get('guards', []) or p in e2.get('guards', []):
                        continue
                    saved = (prof_assignments[p], prof_assignments[q], prof_large_counts[p], prof_large_counts[q])
                    prof_assignments[p] = [e for e in saved[0] if e is not e1]
                    prof_assignments[q] = [e for e in saved[1] if e is not e2]
                    prof_large_counts[p] -= int(give_large)
                    prof_large_counts[q] -= int(not give_large)
                    ok = _valid_at_position(q, e1, i1, prof_assignments, prof_large_counts, settings, date_map) and \
                        _valid_at_position(p, e2, i2, prof_assignments, prof_large_counts, settings, date_map)
                    prof_assignments[p], prof_assignments[q], prof_large_counts[p], prof_large_counts[q] = saved
                    if ok:
                        e1['guards'][i1] = q
                        e2['guards'][i2] = p
                        return True
    return False


def _boundary_move(schedule, settings, all_professors, prof_duties, prof_assignments, prof_large_counts,
                   date_map, locked_guards, load):
    """يعالج مخالفة «بداية العمل» أو «نهايته»: يبادل الأستاذ حراسته في تلك الفترة بحراسة زميل في فترة أخرى
    (من اليوم نفسه أولاً فيبقى يومه، ثم من يوم آخر)، وإلا أعطاها لزميل يصلح لموضعها، الأخف عبئاً أولاً."""
    viol = boundary_violations(schedule, settings)
    if not viol:
        return False
    random.shuffle(viol)
    first_set, last_set = boundary_flags(settings)
    flagged = first_set | last_set
    before = len(viol)
    # إذا قُدِّم القيد على الانحراف جاز تبادل كبيرة بأخرى أيضاً (فيتغير النمط، والتكلفة تحكم)
    any_kind = 'boundary' in soft_priority(settings)

    def fewer_after(apply, undo):
        # لا تُقبل حركة تنقل المخالفة إلى فترة حدّية أخرى (للأستاذ نفسه أو لزميل مؤشَّر عليه)
        apply()
        if len(boundary_violations(schedule, settings)) < before:
            return True
        undo()
        return False

    for p, day, time, _kind in viol[:3]:
        mine = [d for d in prof_duties.get(p, []) if d['exam']['date'] == day and d['exam']['time'] == time
                and (d['exam'].get('uuid'), p) not in locked_guards]
        per_large = int(settings.get('guardsLargeHall', 4))
        for d1 in mine:
            e1, i1 = d1['exam'], d1['guard_index']
            big = i1 < _large_slots(e1, per_large)
            # 1. تبادل مع زميل يحرس في فترة أخرى، حراسةً من النوع نفسه (كبيرة بكبيرة، أخرى بأخرى) فلا يتغير
            #    نمط أيٍّ منهما: من اليوم نفسه أولاً (فيبقى يوم الأستاذ)، ثم من غيره
            others = [(q, d) for q in all_professors if q != p for d in prof_duties.get(q, [])
                      if not (d['exam']['date'] == day and d['exam']['time'] == time)
                      and (any_kind or (d['guard_index'] < _large_slots(d['exam'], per_large)) == big)
                      and (d['exam'].get('uuid'), q) not in locked_guards]
            random.shuffle(others)
            # النوع نفسه أولاً، ثم من اليوم نفسه
            others.sort(key=lambda x: ((x[1]['guard_index'] < _large_slots(x[1]['exam'], per_large)) != big,
                                       x[1]['exam']['date'] != day))
            for q, d2 in others[:60]:
                e2, i2 = d2['exam'], d2['guard_index']
                if q in e1.get('guards', []) or p in e2.get('guards', []):
                    continue
                big2 = i2 < _large_slots(e2, per_large)
                saved = (prof_assignments[p], prof_assignments[q], prof_large_counts[p], prof_large_counts[q])
                prof_assignments[p] = [e for e in saved[0] if e is not e1]
                prof_assignments[q] = [e for e in saved[1] if e is not e2]
                prof_large_counts[p] -= int(big)
                prof_large_counts[q] -= int(big2)
                ok = _valid_at_position(q, e1, i1, prof_assignments, prof_large_counts, settings, date_map) and \
                    _valid_at_position(p, e2, i2, prof_assignments, prof_large_counts, settings, date_map)
                prof_assignments[p], prof_assignments[q], prof_large_counts[p], prof_large_counts[q] = saved
                if ok and fewer_after(lambda: (e1['guards'].__setitem__(i1, q), e2['guards'].__setitem__(i2, p)),
                                      lambda: (e1['guards'].__setitem__(i1, p), e2['guards'].__setitem__(i2, q))):
                    return True
            # 2. إعطاؤها لزميل (غير المؤشَّر عليهم أولاً، ثم الأخف عبئاً)
            cands = [q for q in all_professors if q != p and q not in e1.get('guards', [])
                     and _valid_at_position(q, e1, i1, prof_assignments, prof_large_counts, settings, date_map)]
            for q in sorted(cands, key=lambda q: (q in flagged, load(q), random.random()))[:10]:
                if fewer_after(lambda: e1['guards'].__setitem__(i1, q), lambda: e1['guards'].__setitem__(i1, p)):
                    return True
    return False


def run_unified_lns_optimizer(initial_schedule, settings, all_professors, assignments, duty_patterns, date_map, all_subjects, log_q, all_levels_list, locked_guards=set(), stop_event=None):
    log_q.put(_(">>> بدء تشغيل المُحسِّن الهجين (V16)..."))

    iterations = int(settings.get('lnsUnifiedIterations', 300))
    initial_solution = complete_schedule_with_guards(
        initial_schedule, settings, all_professors, assignments,
        all_levels_list, duty_patterns, date_map, all_subjects, locked_guards=locked_guards
    )
    initial_cost = calculate_cost(initial_solution, settings, all_professors, duty_patterns, date_map)
    log_q.put(_("... التكلفة الأولية للحل: {cost}").format(cost=format_cost_tuple(initial_cost)))

    repaired_solution = initial_solution
    repaired_cost = initial_cost

    # =================================================================
    # --- المرحلة 1: استدعاء LNS العادية لجبر النقص (Repair) ---
    # =================================================================
    if initial_cost[0] > 0:
        log_q.put(_("--- بدء المرحلة 1: استدعاء LNS العادية لجبر النقص..."))

        repaired_solution_from_lns, _dummy, _dummy, _dummy = run_large_neighborhood_search(
            initial_solution, settings, all_professors, duty_patterns,
            date_map, log_q, locked_guards, stop_event
        )

        if repaired_solution_from_lns:
            repaired_solution = repaired_solution_from_lns

        repaired_cost = calculate_cost(repaired_solution, settings, all_professors, duty_patterns, date_map)

    if repaired_cost[0] > 0:
        # لا نتوقف: التحسين يستمر، ولا يُقبل فيه جار يزيد النقص أو الأخطاء الصارمة،
        # وفيه حركة تحاول سد النقص الباقي
        log_q.put(_("✗ فشلت حتى LNS العادية في جبر النقص. التكلفة النهائية: {cost}").format(cost=format_cost_tuple(repaired_cost)))
        log_q.put(_("... يستمر التحسين مع محاولة سد النقص الباقي."))
    else:
        log_q.put(_("✓ نجحت LNS العادية في جبر النقص! التكلفة بعد الإصلاح: {cost}").format(cost=format_cost_tuple(repaired_cost)))

    # =================================================================
    # --- المرحلة 2: تشغيل منطق التحسين (Optimization) ---
    # =================================================================
    log_q.put(_("--- بدء المرحلة 2: تحسين الجدول الكامل باستخدام منطق V13..."))

    current_solution = copy.deepcopy(repaired_solution)
    current_cost = repaired_cost
    best_solution = copy.deepcopy(current_solution)
    best_cost = current_cost

    # الحرارة تبرد من 5 إلى 0.1 على امتداد الدورات أياً كان عددها،
    # والصدمة الحرارية بعد ركود بقدر سدس الدورات (بين 50 و500)
    initial_temp = 5.0
    final_temp = 0.1
    temp = initial_temp
    cooling_rate = (final_temp / initial_temp) ** (1.0 / max(1, iterations))
    stagnation_limit = min(500, max(50, iterations // 6))
    stagnation_counter = 0
    last_progress = -1

    use_targets = bool(settings.get('enableCustomTargets', False) and settings.get('customTargetPatterns'))
    guards_large_hall = int(settings.get('guardsLargeHall', 4))
    guards_medium_hall = int(settings.get('guardsMediumHall', 2))
    guards_small_hall = int(settings.get('guardsSmallHall', 1))
    lhw = float(settings.get('largeHallWeight', 3.0))
    ohw = float(settings.get('otherHallWeight', 1.0))

    for i in range(iterations):
        if stop_event and stop_event.is_set(): break
        progress = int(((i + 1) / iterations) * 100)
        if progress != last_progress:
            log_q.put(f"PROGRESS:{progress}")
            last_progress = progress

        neighbor_solution = copy.deepcopy(current_solution)

        prof_guard_days = defaultdict(set); prof_subject_days = defaultdict(set)
        prof_stats = {p: {'large': 0, 'other': 0} for p in all_professors}
        prof_duties = defaultdict(list); prof_assignments = defaultdict(list); prof_large_counts = defaultdict(int)
        shortage_slots = []
        all_exams_flat = [exam for day in neighbor_solution.values() for slot in day.values() for exam in slot]

        for exam in all_exams_flat:
            owner = exam.get('professor', 'غير محدد')
            if owner != 'غير محدد': prof_subject_days[owner].add(exam['date'])
            is_large = any(h['type'] == 'كبيرة' for h in exam.get('halls',[]))
            large_needed = sum(guards_large_hall for h in exam.get('halls', []) if h.get('type') == 'كبيرة')
            for idx, guard in enumerate(exam.get('guards', [])):
                if guard == '**نقص**':
                    shortage_slots.append({'exam': exam, 'guard_index': idx})
                    continue
                prof_guard_days[guard].add(exam['date'])
                prof_duties[guard].append({'exam': exam, 'guard_index': idx})
                prof_assignments[guard].append(exam)
                if idx < large_needed: prof_large_counts[guard] += 1
                #  إحصاء العبء كما في دالة التكلفة: الحارس ضمن مقاعد القاعة الكبيرة يُعدّ «كبيرة»
                if guard in prof_stats:
                    prof_stats[guard]['large' if idx < large_needed else 'other'] += 1

        totals = _guard_totals(all_exams_flat, guards_large_hall)

        def _large_pos(exam, idx):
            return idx < sum(guards_large_hall for h in exam.get('halls', []) if h.get('type') == 'كبيرة')

        def _rank_recipients(candidates, exam, idx):
            """مع الأنماط المستهدفة: يُقدَّم من يقرّبه الاستلام من نمط ناقص (أو من هدفه الفردي)."""
            if not use_targets:
                return candidates
            individual, targets, actual = _pattern_view(settings, prof_stats, totals)
            big = _large_pos(exam, idx)
            def gain(p):
                s = prof_stats.get(p, {'large': 0, 'other': 0})
                new = (s['large'] + (1 if big else 0), s['other'] + (0 if big else 1))
                if p in individual:
                    t = individual[p]
                    return 2 if (new[0] <= t[0] and new[1] <= t[1]) else 0
                return 1 if actual.get(new, 0) < targets.get(new, 0) else 0
            random.shuffle(candidates)
            return sorted(candidates, key=gain, reverse=True)

        move_made = False
        tool_choice = random.random()
        if shortage_slots and tool_choice < 0.3:
            # سد نقص باقٍ بأستاذ صالح لموضعه (لا يُقبل إلا إن لم يزد الأخطاء الصارمة)
            slot = random.choice(shortage_slots)
            exam_s, idx_s = slot['exam'], slot['guard_index']
            cands = [p for p in all_professors if p not in exam_s.get('guards', [])
                     and _valid_at_position(p, exam_s, idx_s, prof_assignments, prof_large_counts, settings, date_map)]
            if cands:
                if use_targets:
                    chosen = _rank_recipients(cands, exam_s, idx_s)[0]
                else:
                    offs = reduction_offsets(settings, all_professors, neighbor_solution)
                    chosen = min(cands, key=lambda p: (prof_stats[p]['large'] * lhw + prof_stats[p]['other'] * ohw + offs.get(p, 0.0), random.random()))
                exam_s['guards'][idx_s] = chosen
                move_made = True
        elif current_cost[1] > 0 and tool_choice < 0.5:
            # أخطاء صارمة قائمة: حركة تستهدفها مباشرة، وإلا فنقل امتحان مادة أستاذ مخالف
            move_made = _apply_hard_move(prof_duties, prof_assignments, prof_large_counts, prof_stats, settings,
                                         duty_patterns, date_map, locked_guards, all_professors, (lhw, ohw),
                                         schedule=neighbor_solution)
            if not move_made and random.random() < 0.5:
                single, days_out, adds, pairs = _hard_targets(prof_duties, settings, duty_patterns, date_map, locked_guards)
                violators = {p for p, _d in single} | {p for p, _d in days_out} | set(adds) | {x for pr in pairs for x in pr}
                move_made = _apply_relocation_move(neighbor_solution, all_exams_flat, prof_subject_days, prof_guard_days,
                                                   violators, settings, all_professors, locked_guards,
                                                   prof_assignments, prof_large_counts, date_map, prefer='hard')
        elif tool_choice < 0.6 and random.random() < 0.3 and soft_weights(settings)['boundary_subject'] \
                and subject_boundary_violations(neighbor_solution, settings):
            # بداية العمل ونهايته للمادة: نقل امتحان المادة من الفترة الحدّية
            move_made = _subject_boundary_move(neighbor_solution, all_exams_flat, settings, all_professors, locked_guards,
                                               prof_assignments, prof_large_counts, date_map)
        elif tool_choice < 0.6 and random.random() < 0.5 and soft_weights(settings)['boundary'] \
                and boundary_violations(neighbor_solution, settings):
            # بداية العمل ونهايته: حركة تستهدف المخالفات القائمة
            move_made = _boundary_move(neighbor_solution, settings, all_professors, prof_duties, prof_assignments,
                                       prof_large_counts, date_map, locked_guards,
                                       lambda q: prof_stats.get(q, {}).get('large', 0) * lhw + prof_stats.get(q, {}).get('other', 0) * ohw)
        elif tool_choice < 0.6: # فرصة لمحاولة تحسين الانحراف والموازنة
            recipients = list(all_professors)
            if use_targets and random.random() < 0.5:
                # تبادل حراسة كبيرة بأخرى بين أستاذين: يقرّب النمطين دون تغيير عدد حراسات أيٍّ منهما
                move_made = _pattern_swap_move(prof_duties, prof_assignments, prof_large_counts, prof_stats, settings,
                                               date_map, locked_guards, all_professors, guards_large_hall, totals)
            if use_targets:
                individual, targets, actual = _pattern_view(settings, prof_stats, totals)
                over_patterns = {p for p, a in actual.items() if a > targets.get(p, 0)}
                donors = [p for p, s in prof_stats.items()
                          if (p in individual and (s['large'] > individual[p][0] or s['other'] > individual[p][1]))
                          or (p not in individual and (s['large'], s['other']) in over_patterns)]
                random.shuffle(donors)
            else:
                # الموازنة العادية: يتبرع الأثقل عبئاً للأخف
                offs = reduction_offsets(settings, all_professors, neighbor_solution)
                load = {p: s['large'] * lhw + s['other'] * ohw + offs.get(p, 0.0) for p, s in prof_stats.items()}
                ranked = sorted(all_professors, key=lambda p: (load.get(p, 0), random.random()))
                k = max(1, len(ranked) // 5)
                donors = ranked[-k:][::-1]
                recipients = ranked[:k] + ranked[k:]
            for prof_donor in (donors if not move_made else []):
                donatable_duties = [d for d in prof_duties[prof_donor] if (d['exam'].get('uuid'), prof_donor) not in locked_guards]
                random.shuffle(donatable_duties)
                for duty_to_donate in donatable_duties:
                    exam_to_reassign = duty_to_donate['exam']
                    idx = duty_to_donate['guard_index']
                    for prof_recipient in _rank_recipients(list(recipients), exam_to_reassign, idx):
                        if prof_donor == prof_recipient: continue
                        # يُفحص الموضع المتبرَّع به نفسه (قاعة كبيرة أو أخرى)
                        if _valid_at_position(prof_recipient, exam_to_reassign, idx, prof_assignments, prof_large_counts, settings, date_map):
                            exam_to_reassign['guards'][idx] = prof_recipient
                            move_made = True
                            break
                    if move_made: break
                if move_made: break
        elif random.random() < 0.5:
            # نقل امتحان مادة إلى فترة صالحة فارغة من قاعاته (لا يتقيد بوجود امتحان يُبادَل معه)
            move_made = _apply_relocation_move(neighbor_solution, all_exams_flat, prof_subject_days, prof_guard_days,
                                               set(), settings, all_professors, locked_guards,
                                               prof_assignments, prof_large_counts, date_map, prefer='attend')
        else: # فرصة لمحاولة التبديل الذكي للمواد لتحسين القيود المرنة
            improvement_candidates = [p for p, s_days in prof_subject_days.items() if not s_days.issubset(prof_guard_days.get(p, set()))]
            # مخطط المواد اليدوي (المثبَّت) لا تُبدَّل مواده
            if improvement_candidates and not settings.get('pinnedSubjects'):
                prof_to_fix = random.choice(improvement_candidates)
                guard_days = prof_guard_days.get(prof_to_fix, set())
                non_guard_subject_days = prof_subject_days.get(prof_to_fix, set()) - guard_days

                if non_guard_subject_days and guard_days:
                    day_from = random.choice(list(non_guard_subject_days))
                    day_to = random.choice(list(guard_days))

                    exam_A = next((e for e in all_exams_flat if e['date'] == day_from and e.get('professor') == prof_to_fix), None)

                    partners = [e for e in all_exams_flat if exam_A and e['date'] == day_to and e['level'] == exam_A.get('level')]
                    locked_uuids = {u for u, _p in locked_guards}
                    partners = [e for e in partners if e.get('uuid') not in locked_uuids]
                    blocked = last_day_blocked_slots(settings)
                    partners = [e for e in partners if (e['date'], e['time']) not in blocked]
                    if exam_A and (exam_A['date'], exam_A['time']) in blocked:
                        partners = []
                    if exam_A and partners and exam_A.get('uuid') not in locked_uuids:
                        exam_B = random.choice(partners)

                        props_A = {'subject': exam_A['subject'], 'professor': exam_A['professor'], 'halls': exam_A['halls']}
                        props_B = {'subject': exam_B['subject'], 'professor': exam_B['professor'], 'halls': exam_B['halls']}
                        exam_A.update(props_B)
                        exam_B.update(props_A)

                        for exam in [exam_A, exam_B]:
                            needed = (sum(guards_large_hall for h in exam.get('halls',[]) if h['type']=='كبيرة') +
                                    sum(guards_medium_hall for h in exam.get('halls',[]) if h['type']=='متوسطة') +
                                    sum(guards_small_hall for h in exam.get('halls',[]) if h['type']=='صغيرة'))

                            current_guards = [g for g in exam.get('guards', []) if g != '**نقص**']
                            if len(current_guards) > needed:
                                exam['guards'] = current_guards[:needed]
                            else:
                                exam['guards'] = current_guards + ['**نقص**'] * (needed - len(current_guards))
                        move_made = True

        if not move_made:
            stagnation_counter += 1
        else:
            final_neighbor = neighbor_solution
            new_cost = calculate_cost(final_neighbor, settings, all_professors, duty_patterns, date_map)

            # حساب الفرق
            # الانحراف ×10 والمرن ×1، والمرن المقدَّم ×100 فيُقدَّم على الانحراف
            cost_diff = sum(w * (n - c) for w, n, c in zip((10, 1, 100), new_cost[2:], current_cost[2:]))

            # لا نقبل جاراً يزيد النقص أو الأخطاء الصارمة، ثم التلدين المحاكي على الانحراف والمرن
            better_hard = tuple(new_cost[:2]) < tuple(current_cost[:2])
            no_worse_hard = tuple(new_cost[:2]) <= tuple(current_cost[:2])
            if better_hard or (no_worse_hard and (cost_diff < 0 or random.random() < math.exp(-cost_diff / temp if temp > 0 else float('-inf')))):
                current_solution, current_cost = final_neighbor, new_cost

                if new_cost < best_cost:
                    best_solution, best_cost = copy.deepcopy(current_solution), new_cost
                    log_q.put(_("... [مُحسِّن LNS v16] دورة {cycle}: حل أفضل بتكلفة = {cost}").format(cycle=i+1, cost=format_cost_tuple(best_cost)))
                    stagnation_counter = 0 # تصفير العداد لأننا وجدنا تحسناً
                else:
                    stagnation_counter += 1
            else:
                stagnation_counter += 1

        # --- ⚡ الصدمة الكهربائية (إعادة التسخين) ⚡ ---
        if stagnation_counter >= stagnation_limit:
            log_q.put(_("... ⚡ [تنبيه] الخوارزمية عالقة في الفخ! جاري تنشيط صدمة حرارية في الدورة {cycle} للهروب...").format(cycle=i+1))
            temp = max(temp, initial_temp * 0.4) # نرفع درجة الحرارة لإجبارها على حركات عشوائية
            stagnation_counter = 0 # نصفر العداد ونبدأ المحاولة من جديد

        # التبريد العادي
        temp = max(final_temp, temp * cooling_rate)

        # --- 🕵️‍♂️ رسالة التتبع الصامتة (لتتأكد من أن الخوارزمية تعمل) ---
        if (i + 1) % 500 == 0:
            log_q.put(_("... ⚙️ جاري المعالجة بصمت: وصلنا للدورة {cycle} من أصل {total}...").format(cycle=i+1, total=iterations))

    log_q.put(_("✓ انتهى مُحسِّن LNS v16 بأفضل تكلفة: {cost}").format(cost=format_cost_tuple(best_cost)))
    return best_solution, True

# ===================================================================
# 7. دالة البحث المحلي (تُستخدم كجزء من VNS لتحسين الحلول بعد هزها)
# ===================================================================
def run_post_processing_swaps(schedule, prof_assignments, prof_workload, prof_large_counts, settings, all_professors, date_map, swap_attempts, locked_guards=set(), stop_event=None, log_q=None):
    large_hall_weight = float(settings.get('largeHallWeight', 3.0))
    other_hall_weight = float(settings.get('otherHallWeight', 1.0))
    duty_patterns = settings.get('dutyPatterns', {})
    unavailable_days = settings.get('unavailableDays', {})
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large_hall_shifts = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    
    temp_schedule = copy.deepcopy(schedule)
    
    all_exams_flat = [exam for day in temp_schedule.values() for slot in day.values() for exam in slot]
    per_large = int(settings.get('guardsLargeHall', 4))
    temp_assignments, temp_large_counts, temp_workload = _guard_loads(
        all_exams_flat, per_large, large_hall_weight, other_hall_weight)

    settings_for_validation = {
        'dutyPatterns': duty_patterns,
        'unavailableDays': unavailable_days,
        'maxShifts': max_shifts,
        'maxLargeHallShifts': max_large_hall_shifts,
        'exclusiveProfessors': settings.get('exclusiveProfessors', []),
        'guardsLargeHall': settings.get('guardsLargeHall', 4),
        'enableCustomTargets': settings.get('enableCustomTargets', False),
        'customTargetPatterns': settings.get('customTargetPatterns', []),
        'professorTargets': settings.get('professorTargets', {})
    }
    # مع «الأنماط المستهدفة» يُقاس الانحراف بمطابقة الأنماط لا بتساوي الأعباء،
    # فموازنة الأعباء هنا تُبعد الحل عن هدفه: نتركه للبحث نفسه
    if settings.get('enableCustomTargets') and settings.get('customTargetPatterns'):
        return temp_schedule, temp_assignments, temp_workload, temp_large_counts
    # الأستاذ الذي لا حراسة له مرشح أيضاً (كان يُستبعد لأنه غائب عن قاموس الأعباء)
    for p in all_professors:
        temp_workload[p] += 0.0
    for p, pts in reduction_offsets(settings, all_professors, temp_schedule, other_hall_weight).items():
        temp_workload[p] += pts   # المخفَّف عنه يبدو أثقل فلا يُعطى من غيره
    # أيام مواد كل أستاذ: لا نسحب منه آخر حراسة في يوم مادته (ملاحظة «كفاءة الحضور»)
    subject_days = defaultdict(set)
    for exam in all_exams_flat:
        owner = str(exam.get('professor') or '').strip()
        if owner:
            subject_days[owner].add(exam['date'])

    for i in range(swap_attempts):
        if stop_event and stop_event.is_set():
            if log_q and i > 0: log_q.put(_("... [الصقل] تم الإيقاف بعد {i} محاولة تبديل.").format(i=i))
            break
        if len(temp_workload) < 2: break

        # ننقل حراسة من أثقل الأساتذة (أولهم فالذي يليه) إلى أخفّ من يقبلها،
        # بشرط أن يبقى المستلم بعد النقل أخفّ من المانح (وإلا تبادلا الدور بلا فائدة)
        swap_found = False
        donors = sorted(temp_workload, key=temp_workload.get, reverse=True)[:5]
        receivers = sorted(temp_workload, key=temp_workload.get)
        for donor in donors:
            possible_swaps = [e for e in temp_assignments.get(donor, []) if (e.get('uuid'), donor) not in locked_guards]
            random.shuffle(possible_swaps)
            for exam in possible_swaps:
                date, time = exam['date'], exam['time']
                exam_in_schedule = next((e for e in temp_schedule[date][time] if e.get('uuid') == exam.get('uuid')), None)
                if not exam_in_schedule or donor not in exam_in_schedule.get('guards', []):
                    continue
                idx = exam_in_schedule['guards'].index(donor)
                is_large_hall_exam = idx < _large_slots(exam_in_schedule, per_large)
                duty_weight = large_hall_weight if is_large_hall_exam else other_hall_weight
                if date in subject_days.get(donor, ()) and \
                        sum(1 for e in temp_assignments[donor] if e['date'] == date) <= 1:
                    continue
                # يُقدَّم من له مادة في ذلك اليوم ولا يحرس فيه، ثم الأخف عبئاً
                ordered = sorted(receivers, key=lambda r: (
                    not (date in subject_days.get(r, ()) and all(e['date'] != date for e in temp_assignments[r])),
                    temp_workload[r]))
                for receiver in ordered:
                    if temp_workload[receiver] + duty_weight >= temp_workload[donor]:
                        continue
                    if receiver in exam_in_schedule['guards']:
                        continue
                    if not _valid_at_position(receiver, exam_in_schedule, idx, temp_assignments, temp_large_counts, settings_for_validation, date_map):
                        continue
                    exam_in_schedule['guards'][idx] = receiver
                    temp_workload[donor] -= duty_weight
                    temp_workload[receiver] += duty_weight
                    if is_large_hall_exam:
                        temp_large_counts[donor] -= 1
                        temp_large_counts[receiver] += 1
                    temp_assignments[donor] = [e for e in temp_assignments[donor] if e.get('uuid') != exam.get('uuid')]
                    temp_assignments[receiver].append(exam_in_schedule)
                    swap_found = True
                    break
                if swap_found: break
            if swap_found: break

        if not swap_found:
            break

    return temp_schedule, temp_assignments, temp_workload, temp_large_counts


# ===================================================================
# 8. دالة البحث الجواري المتغير (VNS)
# ===================================================================
def run_variable_neighborhood_search(initial_schedule, settings, all_professors, duty_patterns, date_map, log_q, locked_guards=set(), stop_event=None):
    log_q.put(_(">>> تشغيل VNS (النسخة ذات البصيرة المرحلية)..."))

    iterations = int(settings.get('vnsIterations', 100))
    k_max = int(settings.get('vnsMaxK', 25))
    large_hall_weight = float(settings.get('largeHallWeight', 3.0))
    other_hall_weight = float(settings.get('otherHallWeight', 1.0))
    per_large = int(settings.get('guardsLargeHall', 4))

    settings_for_validation = {
        'dutyPatterns': duty_patterns,
        'unavailableDays': settings.get('unavailableDays', {}),
        'maxShifts': settings.get('maxShifts', '0'),
        'maxLargeHallShifts': settings.get('maxLargeHallShifts', '2'),
        'exclusiveProfessors': settings.get('exclusiveProfessors', []),
        'guardsLargeHall': settings.get('guardsLargeHall', 4),
        'enableCustomTargets': settings.get('enableCustomTargets', False),
        'customTargetPatterns': settings.get('customTargetPatterns', []),
        'professorTargets': settings.get('professorTargets', {})
    }

    current_solution = copy.deepcopy(initial_schedule)
    
    # التكلفة كاملة: المقارنة بالترتيب (النقص ثم الصارمة ثم الانحراف ثم المرنة) تقدّم الأهم وحدها.
    # كان الانحراف والمرنة يُهملان ما دام خطأ صارم واحد، فإن تعذّر إصلاحه عاد الجدول كما دخل.
    current_cost = calculate_cost(current_solution, settings, all_professors, duty_patterns, date_map)
    log_q.put(_("... [VNS] التكلفة الأولية = {cost}").format(cost=format_cost_tuple(current_cost)))

    best_solution_so_far = copy.deepcopy(current_solution)
    best_cost_so_far = current_cost

    i = 0
    while i < iterations:
        if stop_event and stop_event.is_set(): break
        if settings.get('should_stop_event', threading.Event()).is_set(): break

        percent_complete = int(((i + 1) / iterations) * 100)
        log_q.put(f"PROGRESS:{percent_complete}")
        
        if (i + 1) % 10 == 0:
            log_q.put(_("... ⚙️ [VNS] الدورة {cycle}/{total}: المعالجة مستمرة...").format(cycle=i+1, total=iterations))
        
        k = 1
        while k <= k_max:
            if stop_event and stop_event.is_set(): break
            # --- أ. مرحلة الهز الخفيف (Shaking) ---
            shaken_solution = copy.deepcopy(current_solution)
            duties_to_destroy = []
            for day in shaken_solution.values():
                for slot in day.values():
                    for exam in slot:
                        for g_idx, guard in enumerate(exam.get('guards', [])):
                            if guard != '**نقص**' and (exam.get('uuid'), guard) not in locked_guards:
                                duties_to_destroy.append({'exam': exam, 'guard_index': g_idx})

            if not duties_to_destroy: break 
            
            random.shuffle(duties_to_destroy)
            if current_cost[1] > 0 and random.random() < 0.5:
                # هزّ موجَّه: حراسات من عليهم خطأ صارم أولاً
                bad = _lns_violators(shaken_solution, settings, duty_patterns, date_map, per_large)
                if bad:
                    duties_to_destroy.sort(key=lambda d: d['exam']['guards'][d['guard_index']].strip() not in bad)
            for j in range(min(k, len(duties_to_destroy))):
                duty_info = duties_to_destroy[j]
                duty_info['exam']['guards'][duty_info['guard_index']] = '**نقص**'

            # --- ب. مرحلة الإصلاح السريع ---
            all_exams_in_shaken = [exam for day in shaken_solution.values() for slot in day.values() for exam in slot]
            prof_assignments, prof_large_counts, prof_workload = _guard_loads(
                all_exams_in_shaken, per_large, large_hall_weight, other_hall_weight,
                reduction_offsets(settings, all_professors, shaken_solution))
            rank = _make_candidate_ranker(settings, duty_patterns, date_map, all_exams_in_shaken, per_large)
            shortage_slots = [{'exam': exam, 'index_to_fill': idx} for exam in all_exams_in_shaken
                              for idx, guard in enumerate(exam.get('guards', [])) if guard == '**نقص**']

            for repair_info in shortage_slots:
                exam_to_repair = repair_info['exam']
                idx = repair_info['index_to_fill']
                in_large = idx < _large_slots(exam_to_repair, per_large)
                repair_duty_weight = large_hall_weight if in_large else other_hall_weight

                valid_candidates = [prof for prof in all_professors
                                    if prof not in exam_to_repair.get('guards', [])
                                    and _valid_at_position(prof, exam_to_repair, idx, prof_assignments, prof_large_counts, settings_for_validation, date_map)]

                if valid_candidates:
                    best_prof_found = rank(valid_candidates, exam_to_repair, idx, prof_assignments, prof_large_counts, prof_workload)
                    exam_to_repair['guards'][idx] = best_prof_found
                    prof_assignments[best_prof_found].append(exam_to_repair)
                    prof_workload[best_prof_found] += repair_duty_weight
                    if in_large:
                        prof_large_counts[best_prof_found] += 1

            # --- ج. مرحلة البحث المحلي ---
            local_search_solution, _dummy, _dummy, _dummy = run_post_processing_swaps(
                shaken_solution, defaultdict(list), defaultdict(float), defaultdict(int),
                settings, all_professors, date_map, 40, locked_guards
            )

            all_exams_ls = [e for d in local_search_solution.values() for sl in d.values() for e in sl]
            prof_assignments_ls, prof_large_counts_ls, _dummy = _guard_loads(
                all_exams_ls, per_large, large_hall_weight, other_hall_weight)

            # k استبدالاً عشوائياً جائزاً (هزّ إضافي بقدر الجوار)، والحكم للتكلفة بعدها.
            # كانت 30 أياً كان k، فتُفسد ما أصلحته التبادلات ولا يبقى للجوار k معنى.
            for _dummy in range(k):
                duties = [(exam, g, idx) for exam in all_exams_ls for idx, g in enumerate(exam.get('guards', [])) if g != '**نقص**' and (exam.get('uuid'), g) not in locked_guards]
                if not duties: break
                exam_to_change, prof1, guard_idx = random.choice(duties)
                
                possible_profs = [p for p in all_professors if p != prof1 and p not in exam_to_change.get('guards', [])]
                if not possible_profs: continue
                prof2 = random.choice(possible_profs)
                
                if _valid_at_position(prof2, exam_to_change, guard_idx, prof_assignments_ls, prof_large_counts_ls, settings_for_validation, date_map):
                    exam_to_change['guards'][guard_idx] = prof2
                    prof_assignments_ls[prof1] = [e for e in prof_assignments_ls[prof1] if e.get('uuid') != exam_to_change.get('uuid')]
                    prof_assignments_ls[prof2].append(exam_to_change)
                    if guard_idx < _large_slots(exam_to_change, per_large):
                        prof_large_counts_ls[prof1] -= 1
                        prof_large_counts_ls[prof2] += 1

            new_cost = calculate_cost(local_search_solution, settings, all_professors, duty_patterns, date_map)

            if new_cost < current_cost:
                current_solution, current_cost = local_search_solution, new_cost
                if new_cost < best_cost_so_far:
                    best_cost_so_far, best_solution_so_far = new_cost, copy.deepcopy(current_solution)
                    log_q.put(_("... [VNS] دورة {cycle} (k={k}): تم العثور على حل أفضل بتكلفة = {cost}").format(cycle=i+1, k=k, cost=format_cost_tuple(best_cost_so_far)))
                    
                    if not any(best_cost_so_far):
                        log_q.put(_("... [VNS] تم الوصول لجدول مثالي بالكامل! إنهاء مبكر..."))
                        break
                k = 1 
            else:
                k += 1 
        
        if not any(best_cost_so_far):
            break
        i += 1

    # حساب التكلفة الحقيقية الصافية في النهاية لعرضها للمستخدم
    final_cost = calculate_cost(best_solution_so_far, settings, all_professors, duty_patterns, date_map)
    log_q.put(_("✓ انتهى VNS بأفضل تكلفة: {cost}").format(cost=format_cost_tuple(final_cost)))
    
    final_assignments, final_large_counts, final_workload = _guard_loads(
        [e for d in best_solution_so_far.values() for sl in d.values() for e in sl],
        per_large, large_hall_weight, other_hall_weight)

    return best_solution_so_far, final_assignments, final_workload, final_large_counts




# ===================================================================
# 10. دالة توليد تقرير الأخطاء والملاحظات (الإصدار الشامل لجميع القيود)
# ===================================================================
def owner_elsewhere_cases(schedule):
    """[(اليوم، الفترة، امتحان مادته، الامتحان الذي يحرسه، الأستاذ)]: أستاذ يُمتحن طلبة مادته في فترة
    ولا يحرسهم، وهو في الفترة نفسها يحرس امتحاناً آخر ليس من مواده."""
    out = []
    for day, ts in schedule.items():
        for time, exams in ts.items():
            owners_here = {str(e.get('professor') or '').strip() for e in exams}
            for own in exams:
                p = str(own.get('professor') or '').strip()
                if not p or p == 'غير محدد' or p in own.get('guards', []):
                    continue
                for other in exams:
                    if other is own or p not in other.get('guards', []):
                        continue
                    if str(other.get('professor') or '').strip() == p:
                        continue   # يحرس مادته الأخرى: لا يمكن أن يكون في قاعتين
                    out.append((day, time, own, other, p))
    return out


def guard_pattern_counts(schedule, settings):
    """{(كبيرة، أخرى): عدد الأساتذة} حسب موضع كل حارس، لعرض أثر التحسين في الأنماط."""
    per_large = int(settings.get('guardsLargeHall', 4))
    _a, large, _l = _guard_loads([e for d in schedule.values() for sl in d.values() for e in sl], per_large, 1.0, 1.0)
    counts = Counter()
    for p, exams in _a.items():
        counts[(large.get(p, 0), len(exams) - large.get(p, 0))] += 1
    return counts


def improve_owner_guarding(schedule, settings, all_professors, duty_patterns, date_map, locked_guards=frozenset(),
                           relaxed=False):
    """تحسين: الأستاذ الذي يحرس امتحاناً آخر في فترة امتحان مادته يُبادَل بأحد حراس مادته،
    فيحرس مادته ويأخذ زميله مكانه (التبادل في الفترة نفسها لا يغيّر يوم أحد منهما ولا وقته).
    الطريقة الصارمة (آخر كل توليد): لا يُقبل ما يزيد النقص أو الأخطاء الصارمة أو الانحراف أو الملاحظات.
      1. التبادل وحده.
      2. وإلا تبادل معاكس بين الاثنين في فترتين أخريين يعيد لكل منهما نمطه.
      3. وإلا (مع الأنماط المستهدفة) تبادلات بين أساتذة آخرين تعيد أعداد الأنماط إلى ما حُدد.
    relaxed (زر التحسين): بعد الصارمة، يُقبل فيما بقي التبادلُ وحده إن لم يزد النقص ولا الأخطاء الصارمة،
      وانتهى الأستاذان إلى أنماط موجودة في جدول الأنماط (فتختل أعداد الأنماط قليلاً)؛
      ودون أنماط مستهدفة: إن لم يزد الانحراف بأكثر من نقاط حراسة كبيرة واحدة.
    لا يُنقل حارس مثبَّت ولا أستاذ من امتحان مادته. يعيد (الجدول، عدد ما أُصلح، عدد ما بقي)."""
    schedule = copy.deepcopy(schedule)
    per_large = int(settings.get('guardsLargeHall', 4))
    w_large, w_other = float(settings.get('largeHallWeight', 3.0)), float(settings.get('otherHallWeight', 1.0))
    exams_all = [e for d in schedule.values() for sl in d.values() for e in sl]
    use_targets = bool(settings.get('enableCustomTargets') and settings.get('customTargetPatterns'))
    existing = set()
    for pt in settings.get('customTargetPatterns') or []:
        try:
            existing.add((int(pt.get('large', 0)), int(pt.get('other', 0))))
        except (TypeError, ValueError):
            continue
    existing |= set(named_targets(settings).values()) | set(reduced_targets(settings)[0].values())
    cost = calculate_cost(schedule, settings, all_professors, duty_patterns, date_map)
    fixed = 0

    def movable(exam, guard):
        return guard != '**نقص**' and (exam.get('uuid'), guard) not in locked_guards \
            and str(exam.get('professor') or '').strip() != guard

    def kind(exam, idx):
        return idx < _large_slots(exam, per_large)

    def snapshot():
        return [list(e['guards']) for e in exams_all]

    def restore(snap):
        for e, g in zip(exams_all, snap):
            e['guards'][:] = g

    def accept():
        nonlocal cost
        new = calculate_cost(schedule, settings, all_professors, duty_patterns, date_map)
        if new[0] > cost[0] or new[1] > cost[1]:
            return False
        p_new, p_old = (new[4], cost[4])
        # المرن المقدَّم يتحسن (ولو ساء الانحراف)، أو لا يسوء شيء
        if p_new < p_old or (p_new == p_old and new[2] <= cost[2] + 1e-9 and new[3] <= cost[3]):
            cost = new
            return True
        return False

    def pattern_of(p):
        _a, large, _l = _guard_loads(exams_all, per_large, 1.0, 1.0)
        return (large.get(p, 0), len(_a.get(p, [])) - large.get(p, 0))

    def accept_relaxed(p, q):
        nonlocal cost
        new = calculate_cost(schedule, settings, all_professors, duty_patterns, date_map)
        if new[0] > cost[0] or new[1] > cost[1] or new[4] > cost[4]:
            return False
        if use_targets:
            if pattern_of(p) not in existing or pattern_of(q) not in existing:
                return False
        elif new[2] > cost[2] + w_large + 1e-9:
            return False
        cost = new
        return True

    def third_teacher_repair():
        """تبادلات «كبيرة بأخرى» بين أساتذة آخرين (حتى 3) تعيد أعداد الأنماط، حتى يُقبل الحل."""
        totals = _guard_totals(exams_all, per_large)
        for _step in range(3):
            cur = calculate_cost(schedule, settings, all_professors, duty_patterns, date_map)
            improved = False
            for _attempt in range(15):
                snap = snapshot()
                duties = defaultdict(list)
                for e in exams_all:
                    for k, g in enumerate(e['guards']):
                        if g != '**نقص**':
                            duties[g].append({'exam': e, 'guard_index': k})
                assign, large, _l = _guard_loads(exams_all, per_large, w_large, w_other)
                stats = {p: {'large': large.get(p, 0), 'other': len(assign.get(p, [])) - large.get(p, 0)}
                         for p in all_professors}
                keep = set(locked_guards) | {(e.get('uuid'), str(e.get('professor') or '').strip()) for e in exams_all}
                if _pattern_swap_move(duties, assign, large, stats, settings, date_map, keep, all_professors,
                                      per_large, totals):
                    c = calculate_cost(schedule, settings, all_professors, duty_patterns, date_map)
                    if c[0] <= cur[0] and c[1] <= cur[1] and c[4] <= cur[4] and c[2] < cur[2] - 1e-9:
                        improved = True
                        break
                restore(snap)
            if not improved:
                return False
            if accept():
                return True
        return False

    def try_case(own, other, p, relaxed_now):
        i = other['guards'].index(p)
        if (other.get('uuid'), p) in locked_guards:
            return False
        cands = [(j, q) for j, q in enumerate(own.get('guards', [])) if movable(own, q) and q not in other['guards']]
        # صاحب الامتحان الآخر أولاً (فيحرس كلٌّ منهما مادته)، ثم المكان من النوع نفسه
        cands.sort(key=lambda c: (str(other.get('professor') or '').strip() != c[1], kind(own, c[0]) != kind(other, i)))
        for j, q in cands[:4]:
            snap = snapshot()
            other['guards'][i], own['guards'][j] = q, p
            if relaxed_now:
                if accept_relaxed(p, q):
                    return True
                restore(snap)
                continue
            if accept():
                return True
            if kind(own, j) != kind(other, i):
                # تبادل معاكس: p يعطي q حراسة من نوع ما أخذه، ويأخذ منه حراسة من نوع ما أعطاه
                assign, _large, _load = _guard_loads(exams_all, per_large, w_large, w_other)
                give = [(e, k) for e in assign.get(p, []) for k, g in enumerate(e['guards'])
                        if g == p and e is not own and kind(e, k) == kind(own, j) and movable(e, p)]
                take = [(e, k) for e in assign.get(q, []) for k, g in enumerate(e['guards'])
                        if g == q and e is not other and kind(e, k) == kind(other, i) and movable(e, q)]
                random.shuffle(give)
                random.shuffle(take)
                for e3, k3 in give[:5]:
                    for e4, k4 in take[:5]:
                        if (e3['date'], e3['time']) == (e4['date'], e4['time']) or q in e3['guards'] or p in e4['guards']:
                            continue
                        e3['guards'][k3], e4['guards'][k4] = q, p
                        if accept():
                            return True
                        e3['guards'][k3], e4['guards'][k4] = p, q
                # أستاذ ثالث: تبادلات بين آخرين تعيد أعداد الأنماط
                if use_targets and third_teacher_repair():
                    return True
            restore(snap)
        return False

    for relaxed_now in ([False, True] if relaxed else [False]):
        for _round in range(3):
            progress = False
            for _day, _time, own, other, p in owner_elsewhere_cases(schedule):
                if p in own.get('guards', []) or p not in other.get('guards', []):
                    continue   # عولجت في تبادل سابق
                if try_case(own, other, p, relaxed_now):
                    fixed += 1
                    progress = True
            if not progress:
                break
    return schedule, fixed, len(owner_elsewhere_cases(schedule))


IMPROVE_KEYS = ('own_exam', 'boundary', 'attendance')


def attendance_cases(schedule, all_professors):
    """[(الأستاذ، اليوم)]: للأستاذ امتحان مادة في ذلك اليوم ولا يحرس فيه (ملاحظة «كفاءة الحضور»)."""
    profs = set(all_professors)
    subject_days, guard_days = defaultdict(set), defaultdict(set)
    for day, slots in schedule.items():
        for exams in slots.values():
            for e in exams:
                owner = str(e.get('professor') or '').strip()
                if owner in profs:
                    subject_days[owner].add(day)
                for g in e.get('guards', []):
                    guard_days[g].add(day)
    return [(p, d) for p in sorted(subject_days) for d in sorted(subject_days[p]) if d not in guard_days[p]]


def improve_soft_notes(schedule, settings, all_professors, duty_patterns, date_map, locked_guards=frozenset(),
                       max_seconds=90):
    """زر التحسين: يصلح ما بقي من الملاحظات المرنة في جدول مولَّد: حراسة المادة، وبداية العمل ونهايته
    (الحراسة)، وكفاءة الحضور، مبتدئاً بالمقدَّم على الانحراف ثم الأعلى عقوبة.
    - حراسة المادة: أولاً الطريقة التي لا تمس الأنماط (improve_owner_guarding)، ثم ما يلي.
    - يُقبل في سبيل الإصلاح أن تنكسر الأنماط، ومن الحركات الصالحة لمخالفة واحدة تُختار أقلها انحرافاً.
    - لا يُقبل ما يزيد النقص أو الأخطاء الصارمة، ولا ما يسوّئ قيداً أعلى عقوبة أو مقدَّماً،
      ولا ما لا ينقص مجموع نقاط الملاحظات المرنة.
    لا يُنقل حارس مثبَّت، ولا أستاذ من امتحان مادته.
    يعيد (الجدول، {القيد: (قبل، بعد)}، الانحراف قبل، الانحراف بعد)."""
    import time as _time
    t_end = _time.time() + max_seconds
    sw = soft_weights(settings)
    pri = soft_priority(settings)
    order = sorted([k for k in IMPROVE_KEYS if sw[k]], key=lambda k: (k not in pri, -sw[k], IMPROVE_KEYS.index(k)))
    per_large = int(settings.get('guardsLargeHall', 4))
    first_set, last_set = boundary_flags(settings)
    flagged = first_set | last_set

    def evaluate(sch):
        return (calculate_cost(sch, settings, all_professors, duty_patterns, date_map),
                generate_violation_report(sch, settings, all_professors).get('soft_points_by', {}))

    start_cost, start_by = evaluate(schedule)
    if 'own_exam' in order and owner_elsewhere_cases(schedule):
        schedule, _f, _l = improve_owner_guarding(schedule, settings, all_professors, duty_patterns, date_map,
                                                  locked_guards)
    else:
        schedule = copy.deepcopy(schedule)
    exams_all = [e for d in schedule.values() for sl in d.values() for e in sl]
    cur_cost, cur_by = evaluate(schedule)

    def owner(e):
        return str(e.get('professor') or '').strip()

    def movable(e, g):
        return g != '**نقص**' and (e.get('uuid'), g) not in locked_guards and owner(e) != g

    def is_large(e, i):
        return i < _large_slots(e, per_large)

    def structures():
        assign, large, _load = _guard_loads(exams_all, per_large, 1.0, 1.0)
        return assign, large

    def swap_ok(p, e1, i1, q, e2, i2, assign, large):
        """p يأخذ موضع q في e2، وq يأخذ موضع p في e1."""
        if q in e1['guards'] or p in e2['guards']:
            return False
        saved = (assign[p], assign[q], large[p], large[q])
        assign[p] = [e for e in saved[0] if e is not e1]
        assign[q] = [e for e in saved[1] if e is not e2]
        large[p] -= int(is_large(e1, i1))
        large[q] -= int(is_large(e2, i2))
        ok = _valid_at_position(q, e1, i1, assign, large, settings, date_map) and \
            _valid_at_position(p, e2, i2, assign, large, settings, date_map)
        assign[p], assign[q], large[p], large[q] = saved
        return ok

    def swap_move(e1, i1, e2, i2):
        def apply():
            e1['guards'][i1], e2['guards'][i2] = e2['guards'][i2], e1['guards'][i1]
        return apply, apply   # التبادل يُلغى بتكراره

    def set_move(e, i, new):
        old = e['guards'][i]
        return (lambda: e['guards'].__setitem__(i, new)), (lambda: e['guards'].__setitem__(i, old))

    def duties(assign, x, exclude_slot=None):
        out = []
        for e in assign.get(x, []):
            if exclude_slot and (e['date'], e['time']) == exclude_slot:
                continue
            for k, g in enumerate(e['guards']):
                if g == x and movable(e, x):
                    out.append((e, k))
        return out

    def candidates(key, v):
        assign, large = structures()
        moves = []
        if key == 'own_exam':
            _day, _time, own, other, p = v
            if p not in other['guards'] or p in own['guards']:
                return []
            i = other['guards'].index(p)
            if (other.get('uuid'), p) in locked_guards:
                return []
            for j, q in enumerate(own['guards']):
                if movable(own, q) and q != p and q not in other['guards'] and \
                        swap_ok(p, other, i, q, own, j, assign, large):
                    moves.append(swap_move(other, i, own, j))
        elif key == 'boundary':
            p, day, time, _kind = v
            mine = [(e, k) for e, k in duties(assign, p) if (e['date'], e['time']) == (day, time)]
            for e1, i1 in mine:
                big = is_large(e1, i1)
                swaps = []
                for q in all_professors:
                    if q == p:
                        continue
                    for e2, i2 in duties(assign, q, exclude_slot=(day, time)):
                        if swap_ok(p, e1, i1, q, e2, i2, assign, large):
                            swaps.append((is_large(e2, i2) != big, e2['date'] != day, random.random(), e1, i1, e2, i2))
                swaps.sort(key=lambda s: s[:3])
                moves += [swap_move(s[3], s[4], s[5], s[6]) for s in swaps[:25]]
                gives = [q for q in all_professors if q != p and q not in e1['guards']
                         and _valid_at_position(q, e1, i1, assign, large, settings, date_map)]
                gives.sort(key=lambda q: (q in flagged, len(assign.get(q, [])), random.random()))
                moves += [set_move(e1, i1, q) for q in gives[:10]]
        elif key == 'attendance':
            p, sday = v
            theirs = [(q, e2, i2) for q in all_professors if q != p for e2, i2 in duties(assign, q)
                      if e2['date'] == sday and p not in e2['guards']]
            mine = duties(assign, p)
            swaps = []
            for q, e2, i2 in theirs:
                for e1, i1 in mine:
                    if swap_ok(p, e1, i1, q, e2, i2, assign, large):
                        swaps.append((is_large(e1, i1) != is_large(e2, i2), random.random(), e1, i1, e2, i2))
            swaps.sort(key=lambda s: s[:2])
            moves += [swap_move(s[2], s[3], s[4], s[5]) for s in swaps[:25]]
            takes = [(len(assign.get(q, [])), random.random(), e2, i2) for q, e2, i2 in theirs
                     if _valid_at_position(p, e2, i2, assign, large, settings, date_map)]
            takes.sort(key=lambda t: (-t[0], t[1]))   # من الأكثر حراسات أولاً
            moves += [set_move(t[2], t[3], p) for t in takes[:10]]
        return moves

    def violations(key):
        if key == 'own_exam':
            return owner_elsewhere_cases(schedule)
        if key == 'boundary':
            return boundary_violations(schedule, settings)
        return attendance_cases(schedule, all_professors)

    def acceptable(cost, by, key):
        if cost[0] > cur_cost[0] or cost[1] > cur_cost[1]:
            return False
        if by.get(key, 0) >= cur_by.get(key, 0) or sum(by.values()) >= sum(cur_by.values()):
            return False
        higher = set(order[:order.index(key)]) | (pri - {key})
        return all(by.get(k, 0) <= cur_by.get(k, 0) for k in higher)

    for _pass in range(2):
        for key in order:
            for _round in range(4):
                progress = False
                for v in violations(key):
                    if _time.time() > t_end:
                        break
                    if v not in violations(key):
                        continue   # أُصلحت ضمناً
                    best = None
                    for apply, undo in candidates(key, v):
                        apply()
                        cost, by = evaluate(schedule)
                        undo()
                        if acceptable(cost, by, key):
                            score = (cost[2], sum(by.values()))
                            if best is None or score < best[0]:
                                best = (score, apply, cost, by)
                            if cost[2] <= cur_cost[2] + 1e-9:
                                break   # لا ينكسر شيء: لا داعي للبحث عن أرخص
                    if best:
                        best[1]()
                        cur_cost, cur_by = best[2], best[3]
                        progress = True
                if not progress:
                    break

    summary = {k: (start_by.get(k, 0) // sw[k], cur_by.get(k, 0) // sw[k]) for k in order}
    return schedule, summary, start_cost[2], cur_cost[2]


DAY_PATTERN_DAYS = {'one_day_only': 1, 'flexible_2_days': 2, 'consecutive_strict': 2, 'flexible_3_days': 3}


def _pattern_label(pattern):
    return {'one_day_only': _('يوم واحد فقط'), 'flexible_2_days': _('مرن (يومان)'),
            'consecutive_strict': _('يومان متتاليان (إلزامي)'), 'flexible_3_days': _('مرن (2 أو 3 أيام)'),
            'unlimited': _('غير محدد (بدون قيود)')}.get(pattern, pattern)


def pre_generation_check(settings, exam_schedule, all_professors, pinned_schedule=None):
    """فحص ما قبل التوليد: ما لا يمكن تحقيقه بالإعدادات الحالية مهما فعلت الخوارزمية.
    يعيد [(المستوى، النص)]: «error» مؤكَّد، و«warn» مشروط أو محتمل.
    - نمط الأيام: لا يجد الأستاذ من الأيام المتاحة (بعد غيابه) ما يطلبه نمطه.
    - بداية العمل ونهايته (الحراسة): فترات أيامه لا تتسع لحراساته مع ترك الفترة الحدّية.
    - كفاءة الحضور (مع مخطط مواد مثبَّت): أيام موادّه أكثر مما يتسع له نمطه، أو في أيام غيابه."""
    out = []
    days = sorted(d for d, slots in (exam_schedule or {}).items()
                  if any(s.get('primary_levels') or s.get('reserve_levels') for s in (slots or [])))
    if not days:
        return out
    slots = {d: len(exam_schedule[d]) for d in days}
    dm = build_date_map(days, settings)
    pats = settings.get('dutyPatterns') or {}
    unav = settings.get('unavailableDays') or {}
    sw = soft_weights(settings)
    first_set, last_set = boundary_flags(settings)
    named = named_targets(settings)
    red = reduced_targets(settings)[0]
    totals = []
    if settings.get('enableCustomTargets'):
        for pt in settings.get('customTargetPatterns') or []:
            try:
                if int(pt.get('count', 0)) > 0:
                    totals.append(int(pt.get('large', 0)) + int(pt.get('other', 0)))
            except (TypeError, ValueError):
                continue
    if not totals:
        try:
            totals = [int(settings.get('maxShifts') or 0)] if int(settings.get('maxShifts') or 0) > 0 else []
        except (TypeError, ValueError):
            totals = []
    subj_days = defaultdict(set)
    for day, by_time in (pinned_schedule or {}).items():
        for exams in (by_time or {}).values():
            for e in exams or []:
                owner = str(e.get('professor') or '').strip()
                if owner:
                    subj_days[owner].add(day)

    def adjacent_pairs(ds):
        return [(a, b) for a, b in zip(ds, ds[1:]) if dm.get(b, 0) - dm.get(a, 0) == 1]

    for p in all_professors:
        pat = pats.get(p, 'flexible_2_days')
        n_days = DAY_PATTERN_DAYS.get(pat)
        avail = [d for d in days if d not in (unav.get(p) or [])]
        label = _pattern_label(pat)
        # 1. نمط الأيام
        if (pat == 'one_day_only' and not avail) or (pat in ('flexible_2_days', 'consecutive_strict', 'flexible_3_days')
                                                     and len(avail) < 2):
            out.append(('error', _("⛔ {prof}: لا يجد من أيام الامتحان المتاحة (بعد أيام غيابه) ما يطلبه نمط أيامه «{pattern}»، فسيظهر خطأ صارم في نمطه.").format(prof=p, pattern=label)))
            continue
        if pat == 'consecutive_strict' and not adjacent_pairs(avail):
            out.append(('error', _("⛔ {prof}: لا يجد يومين متتاليين متاحين (بعد أيام غيابه) لنمط «{pattern}»، فسيظهر خطأ صارم في نمطه.").format(prof=p, pattern=label)))
            continue
        # 2. بداية العمل ونهايته (الحراسة)
        nflags = int(p in first_set) + int(p in last_set)
        if nflags and sw['boundary'] and n_days:
            if pat == 'consecutive_strict':
                cap = max(slots[a] + slots[b] for a, b in adjacent_pairs(avail))
            else:
                cap = sum(sorted((slots[d] for d in avail), reverse=True)[:n_days])
            free = cap - nflags
            counts = [sum(named[p])] if p in named else ([sum(red[p])] if p in red else totals)
            if counts and min(counts) > free:
                out.append(('error', _("⛔ {prof}: قيد «بداية العمل ونهايته» لا يتحقق كله: نمط أيامه «{pattern}» لا يتسع لأكثر من {cap} فترات، وحراساته {n} على الأقل، فتبقى {k} مخالفة على الأقل. اجعل نمط أيامه أوسع، أو أنقص حراساته.").format(
                    prof=p, pattern=label, cap=cap, n=min(counts), k=min(nflags, min(counts) - free))))
            elif counts and max(counts) > free:
                out.append(('warn', _("⚠️ {prof}: قيد «بداية العمل ونهايته» لا يتحقق كله إن أُعطي {n} حراسات أو أكثر، لأن نمط أيامه «{pattern}» لا يتسع لأكثر من {cap} فترات.").format(
                    prof=p, n=free + 1, pattern=label, cap=cap)))
        # 3. كفاءة الحضور (مع مخطط مواد مثبَّت)
        if pinned_schedule and sw['attendance'] and subj_days.get(p):
            sd = sorted(subj_days[p])
            absent = [d for d in sd if d in (unav.get(p) or [])]
            ok = [d for d in sd if d not in absent]
            if pat == 'consecutive_strict':
                coverable = 2 if adjacent_pairs(ok) else min(1, len(ok))
            elif n_days:
                coverable = min(n_days, len(ok))
            else:
                coverable = len(ok)
            k = len(absent) + max(0, len(ok) - coverable)
            if k:
                out.append(('warn', _("⚠️ {prof}: له امتحانات مواد في {n} أيام (منها {a} في أيام غيابه)، ونمط أيامه «{pattern}» لا يتسع لحراستها كلها، فتبقى {k} ملاحظة «كفاءة الحضور» على الأقل.").format(
                    prof=p, n=len(sd), a=len(absent), pattern=label, k=k)))
    return out


def generate_violation_report(schedule, settings, all_professors):
    """تحليل شامل ودقيق لجميع قيود الجدول (الصارمة والمرنة)"""
    strict_errors = []
    soft_warnings = []
    from collections import defaultdict

    # مخازن البيانات للإحصاء
    prof_proctor_days = defaultdict(set)   # الأيام التي يحرس فيها الأستاذ فعلياً
    prof_subject_days = defaultdict(set)   # الأيام التي تقع فيها مواد الأستاذ
    prof_shift_counts = defaultdict(int)   # إجمالي عدد الحراسات
    prof_large_counts = defaultdict(int)   # عدد الحراسات في قاعات كبيرة

    # جلب الإعدادات والقيود
    professor_pairs = settings.get('professorPartnerships', [])
    exclusive_profs = settings.get('exclusiveProfessors', [])
    unavailable_days = settings.get('unavailableDays', {})
    duty_patterns = settings.get('dutyPatterns', {})
    
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large_hall_shifts = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    guards_per_large_hall = int(settings.get('guardsLargeHall', 4))

    # خريطة الأيام لحساب التتالي (حسب أيام الامتحان أو حسب التقويم)
    sorted_dates = sorted(schedule.keys())
    date_map = build_date_map(sorted_dates, settings)

    # 1. المسح الشامل للجدول لجمع الإحصائيات
    for day, slots in schedule.items():
        for time_slot, exams in slots.items():
            slot_profs = set() # لمنع تكرار الأستاذ في نفس الفترة
            for exam in exams:
                subject_owner = exam.get('professor', _('غير محدد')).strip()
                subject_name = exam.get('subject', _('مادة غير معروفة'))
                
                # حساب عدد الحراس المطلوبين للقاعات الكبيرة في هذا الامتحان
                num_large_halls = len([h for h in exam.get('halls', []) if h.get('type') == 'كبيرة'])
                large_slots_needed = num_large_halls * guards_per_large_hall
                
                # تسجيل يوم المادة لصاحب المادة
                if subject_owner and subject_owner != 'غير محدد':
                    prof_subject_days[subject_owner].add(day)

                # فحص الحراس
                for idx, guard in enumerate(exam.get('guards', [])):
                    if guard == '**نقص**':
                        strict_errors.append(_("🔴 نقص: يوم {day} ({time_slot}) لمادة {subject_name}.").format(day=day, time_slot=time_slot, subject_name=subject_name))
                        continue
                    
                    guard_clean = guard.strip()
                    prof_proctor_days[guard_clean].add(day)
                    prof_shift_counts[guard_clean] += 1
                    
                    # 🌟 تصحيح القاعات الكبيرة: يُحسب فقط إذا كان ترتيب الحارس ضمن حصة القاعة الكبيرة
                    if idx < large_slots_needed:
                        prof_large_counts[guard_clean] += 1

                    # فحص التعارض الزمني
                    if guard_clean in slot_profs:
                        strict_errors.append(_("🔴 تعارض زمني: الأستاذ [{guard_clean}] يحرس في أكثر من مكان يوم {day} ({time_slot}).").format(guard_clean=guard_clean, day=day, time_slot=time_slot))
                    slot_profs.add(guard_clean)

                    # فحص الأيام غير المتاحة
                    if day in unavailable_days.get(guard_clean, []):
                        strict_errors.append(_("🔴 مخالفة توفر: الأستاذ [{guard_clean}] كُلف بالحراسة يوم {day} وهو غير متاح.").format(guard_clean=guard_clean, day=day))

    # 2. فحص سقف الحراسات (إجمالي وقاعات كبيرة)
    for prof in all_professors:
        p_name = prof.strip()
        if prof_shift_counts[p_name] > max_shifts:
            strict_errors.append(_("🔴 تجاوز الحد الأقصى: الأستاذ [{p_name}] يحرس {count} فترات (الحد: {max_shifts}).").format(p_name=p_name, count=prof_shift_counts[p_name], max_shifts=max_shifts))
        
        if prof_large_counts[p_name] > max_large_hall_shifts:
            strict_errors.append(_("🔴 تجاوز القاعات الكبيرة: الأستاذ [{p_name}] يحرس {count} مرات في قاعة كبيرة (الحد: {max_large_hall_shifts}).").format(p_name=p_name, count=prof_large_counts[p_name], max_large_hall_shifts=max_large_hall_shifts))

    # 3. فحص أنماط الدوام (تجاهل نمط unlimited)
    for prof, pattern in duty_patterns.items():
        if pattern == 'unlimited' or not prof_proctor_days.get(prof): continue
        
        indices = sorted(list({date_map[d] for d in prof_proctor_days[prof] if d in date_map}))
        num_days = len(indices)

        if pattern == 'one_day_only' and num_days > 1:
            strict_errors.append(_("🔴 مخالفة نمط (يوم واحد فقط): الأستاذ [{prof}] يحرس في {num_days} أيام.").format(prof=prof, num_days=num_days))
        elif pattern == 'flexible_2_days' and num_days != 2:
            strict_errors.append(_("🔴 مخالفة نمط (يومان مرنان): الأستاذ [{prof}] يحرس في {num_days} أيام (المطلوب 2).").format(prof=prof, num_days=num_days))
        elif pattern == 'consecutive_strict':
            if num_days != 2 or (len(indices) > 1 and indices[1] - indices[0] != 1):
                strict_errors.append(_("🔴 مخالفة نمط (يومان متتاليان): الأستاذ [{prof}] لم يحقق شرط التتالي حصراً.").format(prof=prof))
        elif pattern == 'flexible_3_days' and (num_days < 2 or num_days > 3):
            strict_errors.append(_("🔴 مخالفة نمط (2-3 أيام مرنة): الأستاذ [{prof}] يحرس في {num_days} أيام.").format(prof=prof, num_days=num_days))

    # 4. فحص الارتباط والتنافر
    for p1, p2 in [ (str(pair[0]).strip(), str(pair[1]).strip()) for pair in professor_pairs if len(pair)==2 ]:
        if prof_proctor_days.get(p1, set()) != prof_proctor_days.get(p2, set()):
            strict_errors.append(_("🔴 فك ارتباط: الأستاذان [{p1}] و [{p2}] يجب أن يتشاركا في جميع أيام حراستهما.").format(p1=p1, p2=p2))

    for p1, p2 in [ (str(pair[0]).strip(), str(pair[1]).strip()) for pair in exclusive_profs if len(pair)==2 ]:
        if not prof_proctor_days.get(p1, set()).isdisjoint(prof_proctor_days.get(p2, set())):
            strict_errors.append(_("🔴 تنافر ممنوع: الأستاذان [{p1}] و [{p2}] لا يجب أن يجتمعا في نفس اليوم.").format(p1=p1, p2=p2))

    # 5. القيود المرنة (كفاءة الحضور وتشتت المواد)، بأهميتها التي اختارها المستخدم
    sw = soft_weights(settings)
    pts = defaultdict(int)   # نقاط الملاحظات لكل قيد مرن
    for prof, sub_days in prof_subject_days.items():
        p_name = prof.strip()
        p_days = prof_proctor_days.get(p_name, set())
        
        # كفاءة الحضور
        for s_day in sub_days:
            if s_day not in p_days and sw['attendance']:
                soft_warnings.append(_("🟠 كفاءة الحضور (-{pts}): الأستاذ [{p_name}] لديه امتحان مادة يوم {s_day} ولكنه لا يحرس فيه.").format(pts=_pts(sw['attendance']), p_name=p_name, s_day=s_day))
                pts['attendance'] += sw['attendance']
        
        # تشتت المواد (أكثر من يومين)
        if len(sub_days) > 2 and sw['spread']:
            extra = len(sub_days) - 2
            soft_warnings.append(_("🟠 تشتت المواد (-{pts}): مواد الأستاذ [{p_name}] موزعة على {count} أيام.").format(pts=_pts(extra * sw['spread']), p_name=p_name, count=len(sub_days)))
            pts['spread'] += extra * sw['spread']

    # 6. الأنماط المستهدفة بالاسم: عدم تحققها ملاحظة لا خطأ صارم
    for prof, (t_large, t_other) in named_targets(settings).items():
        a_large = prof_large_counts.get(prof, 0)
        a_other = prof_shift_counts.get(prof, 0) - a_large
        if (a_large, a_other) != (t_large, t_other) and sw['named_target']:
            pts['named_target'] += sw['named_target']
            soft_warnings.append(_("🟠 نمط مستهدف (-{pts}): الأستاذ [{prof}] حرس {a_large} كبيرة + {a_other} أخرى، والمطلوب {t_large} كبيرة + {t_other} أخرى.")
                                 .format(pts=_pts(sw['named_target']), prof=prof, a_large=a_large, a_other=a_other, t_large=t_large, t_other=t_other))

    # 7. أستاذ يحرس امتحاناً آخر في فترة امتحان مادته
    for day, time, own, other, prof in (owner_elsewhere_cases(schedule) if sw['own_exam'] else []):
        pts['own_exam'] += sw['own_exam']
        soft_warnings.append(_("🟠 حراسة المادة (-{pts}): الأستاذ [{prof}] يحرس امتحاناً آخر في فترة امتحان مادته «{subject}» ({day} {time}).").format(pts=_pts(sw['own_exam']), prof=prof, subject=own.get('subject', ''), day=day, time=time))

    # 9. بداية العمل ونهايته للمادة
    for prof, day, time, kind, exam in (subject_boundary_violations(schedule, settings) if sw['boundary_subject'] else []):
        pts["boundary_subject"] += sw["boundary_subject"]
        if kind == 'first':
            soft_warnings.append(_("🟠 بداية العمل (المادة) (-{pts}): امتحان مادة الأستاذ [{prof}] «{subject}» في الفترة الأولى ({time}) من أول أيام حراسته ({day}).").format(pts=_pts(sw["boundary_subject"]), prof=prof, subject=exam.get('subject', ''), time=time, day=day))
        else:
            soft_warnings.append(_("🟠 نهاية العمل (المادة) (-{pts}): امتحان مادة الأستاذ [{prof}] «{subject}» في الفترة الأخيرة ({time}) من آخر أيام حراسته ({day}).").format(pts=_pts(sw["boundary_subject"]), prof=prof, subject=exam.get('subject', ''), time=time, day=day))

    # 8. بداية العمل ونهايته
    for prof, day, time, kind in (boundary_violations(schedule, settings) if sw['boundary'] else []):
        pts["boundary"] += sw["boundary"]
        if kind == 'first':
            soft_warnings.append(_("🟠 بداية العمل (-{pts}): الأستاذ [{prof}] يحرس في الفترة الأولى ({time}) من أول أيام عمله ({day}).").format(pts=_pts(sw["boundary"]), prof=prof, time=time, day=day))
        else:
            soft_warnings.append(_("🟠 نهاية العمل (-{pts}): الأستاذ [{prof}] يحرس في الفترة الأخيرة ({time}) من آخر أيام عمله ({day}).").format(pts=_pts(sw["boundary"]), prof=prof, time=time, day=day))

    return {"strict": strict_errors, "soft": soft_warnings, "soft_points": sum(pts.values()), "soft_points_by": dict(pts)}


# ===================================================================
# 11. دالة الطوارئ لسد النقص (Desperation Repair Pass)
# ===================================================================
def desperation_repair_pass(schedule, settings, all_professors, duty_patterns, date_map):
    """
    تتدخل هذه الدالة في نهاية التوليد للبحث عن أي 'نقص' متبقٍ.
    تقوم بفرز الأساتذة (من الأقل عبئاً للأكثر) وتحاول سد النقص عبر 4 مستويات متدرجة.
    """
    import copy
    from collections import defaultdict

    repaired_schedule = copy.deepcopy(schedule)
    
    unavailable_days = settings.get('unavailableDays', {})
    exclusive_profs = settings.get('exclusiveProfessors', [])
    max_shifts = _parse_limit(settings.get('maxShifts'), '0')
    max_large_hall_shifts = _parse_limit(settings.get('maxLargeHallShifts'), '2')
    guards_per_large_hall = int(settings.get('guardsLargeHall', 4))

    # 1. إحصاء العبء الحالي لكل أستاذ في الجدول شبه النهائي
    prof_assignments = defaultdict(list)
    prof_large_counts = defaultdict(int)
    
    for day, slots in repaired_schedule.items():
        for time_slot, exams in slots.items():
            for exam in exams:
                num_large_halls = len([h for h in exam.get('halls', []) if h.get('type') == 'كبيرة'])
                large_slots_needed = num_large_halls * guards_per_large_hall
                for idx, guard in enumerate(exam.get('guards', [])):
                    if guard == '**نقص**':
                        continue
                    guard_clean = guard.strip()
                    prof_assignments[guard_clean].append(exam)
                    # 🌟 يُحسب كحارس قاعة كبيرة فقط إذا كان في المقاعد المخصصة لها
                    if idx < large_slots_needed:
                        prof_large_counts[guard_clean] += 1
                            
    def is_strictly_forbidden(prof, exam):
        if any(e['date'] == exam['date'] and e['time'] == exam['time'] for e in prof_assignments.get(prof, [])): return True
        if exam['date'] in unavailable_days.get(prof, []): return True
        for pair in exclusive_profs:
            if len(pair) == 2:
                if prof == pair[0].strip() and any(e['date'] == exam['date'] for e in prof_assignments.get(pair[1].strip(), [])): return True
                if prof == pair[1].strip() and any(e['date'] == exam['date'] for e in prof_assignments.get(pair[0].strip(), [])): return True
        return False

    def pattern_broken(prof, exam):
        prof_pattern = duty_patterns.get(prof, 'flexible_2_days')
        if prof_pattern == 'unlimited': return False
        
        duties_dates = {d['date'] for d in prof_assignments.get(prof, [])}
        is_new_day = exam['date'] not in duties_dates
        num_duty_days = len(duties_dates)
        
        if is_new_day:
            if (prof_pattern == 'one_day_only' and num_duty_days >= 1) or \
               (prof_pattern == 'flexible_2_days' and num_duty_days >= 2) or \
               (prof_pattern == 'flexible_3_days' and num_duty_days >= 3) or \
               (prof_pattern == 'consecutive_strict' and num_duty_days >= 2):
                return True
            elif prof_pattern == 'consecutive_strict' and num_duty_days == 1:
                idx1 = date_map.get(list(duties_dates)[0])
                idx2 = date_map.get(exam['date'])
                if idx1 is None or idx2 is None or abs(idx1 - idx2) != 1: return True
        return False

    # 2. البحث عن النقص وسده بالتدرج
    for day, slots in repaired_schedule.items():
        for time_slot, exams in slots.items():
            for exam in exams:
                while '**نقص**' in exam.get('guards', []):
                    num_large_halls = len([h for h in exam.get('halls', []) if h.get('type') == 'كبيرة'])
                    large_slots_needed = num_large_halls * guards_per_large_hall
                    fill_idx = exam['guards'].index('**نقص**')

                    # 🌟 هل هذا النقص يقع ضمن مقاعد القاعة الكبيرة؟ (حسب موضعه، فيُملأ في مكانه)
                    is_large_hall_position = fill_idx < large_slots_needed
                    
                    sorted_profs = sorted(all_professors, key=lambda p: len(prof_assignments.get(p.strip(), [])))
                    assigned = False
                    
                    for level in range(4):
                        for prof in sorted_profs:
                            prof_clean = prof.strip()
                            if is_strictly_forbidden(prof_clean, exam): continue
                            
                            shifts = len(prof_assignments.get(prof_clean, []))
                            large_shifts = prof_large_counts.get(prof_clean, 0)
                            
                            if level == 0:
                                if shifts >= max_shifts: continue
                                if is_large_hall_position and large_shifts >= max_large_hall_shifts: continue
                                if pattern_broken(prof_clean, exam): continue
                            elif level == 1:
                                if shifts >= max_shifts: continue
                                if pattern_broken(prof_clean, exam): continue
                            elif level == 2:
                                if pattern_broken(prof_clean, exam): continue
                            elif level == 3:
                                pass
                            
                            exam['guards'][fill_idx] = prof_clean
                            prof_assignments[prof_clean].append(exam)
                            if is_large_hall_position:
                                prof_large_counts[prof_clean] += 1
                            assigned = True
                            break 
                        
                        if assigned: break 
                    if not assigned: break 
                    
    return repaired_schedule