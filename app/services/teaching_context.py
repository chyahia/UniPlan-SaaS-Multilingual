# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""قراءة بيانات القسم وقيوده لخوارزميات الجداول الدراسية، في مكان واحد.

كانت هذه القراءة منسوخة في التوليد وأداة الضغط والدومينو، فاختلفت النسخ
(اليوم المقيَّد والقفل الشامل للأجنحة لم يصلا إلى أداة الضغط ولا إلى الدومينو).
تُستدعى داخل سياق التطبيق."""
import json
from collections import defaultdict

from app.database import Teacher, Room, Level, Course, Setting

RULES_MAP = {'group2': 'يومان متتاليان', 'group3': 'ثلاثة أيام متتالية',
             'sep2': 'يومان منفصلان', 'sep3': 'ثلاثة أيام منفصلة'}
SEVERITY_LEVELS = {'strict': 'hard', '20': 'high', '10': 'medium', '1': 'low', '0': 'disabled'}


def _room_type(t):
    if t in ['عادية', 'قاعة', 'صغيرة']:
        return 'صغيرة'
    if t in ['مدرج', 'كبيرة']:
        return 'كبيرة'
    return t


def structure_days_slots(structure_data):
    """أسماء الأيام، وتسميات الفترات من اليوم الأكثر فترات.
    (كانت تؤخذ من اليوم الأول وحده: يوم أطول منه تُهمل فتراته الزائدة، ويوم أقصر منه
    تُوضع فيه حصص في فترات لا وجود لها. فترات اليوم الأقصر الناقصة تُمنع في السياق.)"""
    structure_data = structure_data or []
    days = [d['name'] for d in structure_data]
    longest = max(structure_data, key=lambda d: len(d.get('slots') or []), default=None)
    slots = [f"{s['start']}-{s['end']}" for s in longest['slots']] if longest and longest.get('slots') else []
    return days, slots


def _edge_count(value):
    try:
        k = int(value)
    except (TypeError, ValueError):
        return 0
    return k if 0 < k <= 3 else 0


def day_edge_blocked_slots(structure_data, prevent_first=None, prevent_last=None):
    """الخانات (اليوم، الفترة) الممنوعة على أستاذ: أول prevent_first وآخر prevent_last فترات من كل يوم،
    محسوبة بعدد فترات ذلك اليوم كما أُدخلت في الهيكل (لا بترقيم الأسبوع). القيمتان: «1» أو «2» أو «3» أو لا شيء."""
    first, last = _edge_count(prevent_first), _edge_count(prevent_last)
    if not first and not last:
        return frozenset()
    out = set()
    for d, day_obj in enumerate(structure_data or []):
        n = len(day_obj.get('slots') or [])
        out.update((d, s) for s in range(min(first, n)))
        out.update((d, s) for s in range(max(n - last, 0), n))
    return frozenset(out)


def load_teaching_context(tenant_id):
    teachers_list = Teacher.query.filter_by(tenant_id=tenant_id).all()
    teacher_map = {t.id: t.name for t in teachers_list}
    teachers = [{"id": t.id, "name": t.name} for t in teachers_list]
    name_of = {str(t['id']): t['name'] for t in teachers}

    rooms_data = [{"id": r.id, "name": r.name, "type": _room_type(r.type)}
                  for r in Room.query.filter_by(tenant_id=tenant_id).all()]
    levels = [lvl.name for lvl in Level.query.filter_by(tenant_id=tenant_id).order_by(Level.name).all()]

    all_lectures = []
    lectures_by_teacher_map = defaultdict(list)
    for c in Course.query.filter_by(tenant_id=tenant_id).all():
        lec = {'id': c.id, 'name': c.name, 'room_type': _room_type(c.room_type),
               'course_nature': c.course_nature, 'teacher_name': teacher_map.get(c.teacher_id),
               'levels': [l.name for l in c.levels]}
        lec['level_names'] = ",".join(lec['levels'])
        all_lectures.append(lec)
        if lec['teacher_name']:
            lectures_by_teacher_map[lec['teacher_name']].append(lec)
    lectures_by_teacher_map['__all_lectures__'] = all_lectures

    struct_setting = Setting.query.filter_by(key='schedule_structure', tenant_id=tenant_id).first()
    cond_setting = Setting.query.filter_by(key='schedule_conditions', tenant_id=tenant_id).first()
    structure_data = json.loads(struct_setting.value) if struct_setting and struct_setting.value else []
    conditions_data = json.loads(cond_setting.value) if cond_setting and cond_setting.value else {}

    days, slots = structure_days_slots(structure_data)
    day_to_idx = {d: i for i, d in enumerate(days)}

    rules_grid = [[[] for _s in slots] for _d in days]
    rule_types = {'regular': 'SMALL_HALLS_ONLY', 'specific': 'SPECIFIC_LARGE_HALL', 'none': 'NO_HALLS_ALLOWED'}
    for d_idx, day_obj in enumerate(structure_data):
        for s_idx, slot_obj in enumerate(day_obj.get('slots') or []):
            if s_idx >= len(slots):
                continue
            for constr in slot_obj.get('constraints') or []:
                halls = [h for h in (constr.get('specific_halls') or []) if h]
                rules_grid[d_idx][s_idx].append({
                    'rule_type': rule_types.get(constr.get('room_rule'), 'ANY_HALL'),
                    'levels': constr.get('levels', []),
                    'hall_name': halls[0] if halls else None,
                    'hall_names': halls})   # كل المدرجات المحددة (كان يُعتمد الأول وحده)

    teacher_rules = conditions_data.get('teacher_rules') or {}
    global_rules = conditions_data.get('global') or {}
    weights = conditions_data.get('weights') or {}
    spec_teachers = conditions_data.get('special_teachers') or {}

    teacher_constraints, special_constraints = {}, {}
    saturday_teachers, last_slot_restrictions = [], {}
    for t_id_str, rule in teacher_rules.items():
        t_name = name_of.get(str(t_id_str))
        if not t_name or not rule:
            continue
        if rule.get('days'):
            teacher_constraints[t_name] = {'allowed_days': {day_to_idx[d] for d in rule['days'] if d in day_to_idx}}
        s_const = {}
        limits = rule.get('limits') or []
        if 'always_s2_e4' in limits: s_const['always_s2_to_s4'] = True
        if 's2' in limits: s_const['start_d1_s2'] = True
        if 's3' in limits: s_const['start_d1_s3'] = True
        if 'e3' in limits: s_const['end_s3'] = True
        if 'e4' in limits: s_const['end_s4'] = True
        if rule.get('rule') and rule.get('rule') != 'unspecified':
            s_const['distribution_rule'] = RULES_MAP.get(rule['rule'], 'غير محدد')
        special_constraints[t_name] = s_const

    for t_id_str, spec in spec_teachers.items():
        t_name = name_of.get(str(t_id_str))
        if not t_name or not spec:
            continue
        if spec.get('allow_saturday'): saturday_teachers.append(t_name)
        # فترات اليوم الممنوعة: أول k وآخر k فترات من كل يوم، بعدد فترات ذلك اليوم في الهيكل
        blocked = day_edge_blocked_slots(structure_data, spec.get('prevent_first'), spec.get('prevent_last'))
        if blocked:
            last_slot_restrictions[t_name] = blocked

    days_rule_val = global_rules.get('days_rule') or global_rules.get('days_interpretation')
    distribution_rule_type = 'strict' if days_rule_val == 'strict' else 'allowed'
    max_sess = global_rules.get('max_slots')
    max_sessions_per_day = int(max_sess) if max_sess and str(max_sess).isdigit() else None
    consecutive_large_hall_rule = global_rules.get('consecutive_hall_ban', 'none')

    globally_unavailable_slots = set()
    for d_idx, day_obj in enumerate(structure_data):
        for s_idx in range(len(day_obj.get('slots') or []), len(slots)):
            globally_unavailable_slots.add((d_idx, s_idx))
    if global_rules.get('rest_tue_pm') and 'الثلاثاء' in day_to_idx and len(slots) >= 2:
        globally_unavailable_slots.update([(day_to_idx['الثلاثاء'], len(slots) - 1), (day_to_idx['الثلاثاء'], len(slots) - 2)])
    if global_rules.get('rest_last_day_pm') and days and slots:
        num_slots_to_block = int(global_rules.get('rest_last_day_slots', 2))
        for i in range(1, num_slots_to_block + 1):
            if len(slots) - i >= 0:
                globally_unavailable_slots.add((len(days) - 1, len(slots) - i))

    room_name_of = {str(r['id']): r['name'] for r in rooms_data}
    level_specific_large_rooms = {}
    for lvl, r_id in (conditions_data.get('level_amphis') or {}).items():
        if room_name_of.get(str(r_id)):
            level_specific_large_rooms[lvl] = room_name_of[str(r_id)]

    specific_small_room_assignments = {}
    for lvl, r_ids in (conditions_data.get('level_small_rooms') or {}).items():
        if not isinstance(r_ids, list): r_ids = [r_ids]
        room_names = [room_name_of[str(r)] for r in r_ids if str(r) in room_name_of]
        if room_names:
            is_excl = (conditions_data.get('level_exclusive_rooms') or {}).get(lvl)
            specific_small_room_assignments[lvl] = [f"EXCL_{n}" if is_excl else n for n in room_names]
    specific_small_room_assignments['__GLOBAL_EXCLUSIVE__'] = global_rules.get('global_exclusive_rooms', False)

    pairs_data = conditions_data.get('pairs') or {'share': [], 'noshare': []}
    def _pairs(key):
        out = []
        for p in pairs_data.get(key) or []:
            t1, t2 = name_of.get(str(p[0])), name_of.get(str(p[1]))
            if t1 and t2: out.append((t1, t2))
        return out
    teacher_pairs, non_sharing_teacher_pairs = _pairs('share'), _pairs('noshare')

    constraint_severities = {
        'distribution': weights.get('distribution', '10'),
        'non_sharing_days': weights.get('no_share', '10'),
        'saturday_work': weights.get('saturday', '10'),
        'last_slot': weights.get('last_slot', '10'),
        'max_sessions': weights.get('max_daily', '10'),
        'teacher_pairs': weights.get('share_pairs', '10'),
        'consecutive_halls': weights.get('consecutive_halls', '10'),
        'prefer_morning': weights.get('morning_pref', '10'),
        'consecutive_lectures': weights.get('consecutive_lectures', '0'),
        'max_consecutive_lectures_limit': weights.get('max_consecutive_lectures_limit', 2),
        'restricted_day': weights.get('restricted_day', 'السبت'),
    }
    # اليوم المقيَّد: تقرؤه دوال التحقق من القيود العامة
    teacher_constraints['__GLOBAL__'] = {'restricted_day': constraint_severities['restricted_day'],
                                         'weight': constraint_severities['saturday_work']}
    for k, v in list(constraint_severities.items()):
        if k in ('restricted_day', 'max_consecutive_lectures_limit'):
            continue
        constraint_severities[k] = SEVERITY_LEVELS.get(str(v), v)

    domino_teacher_names = [name_of[str(t)] for t in (conditions_data.get('domino_teachers') or []) if str(t) in name_of]

    return dict(
        teachers=teachers, rooms_data=rooms_data, levels=levels, all_lectures=all_lectures,
        lectures_by_teacher_map=lectures_by_teacher_map, structure_data=structure_data, conditions_data=conditions_data,
        days=days, slots=slots, day_to_idx=day_to_idx, rules_grid=rules_grid,
        identifiers_by_level=conditions_data.get('identifiers') or {},
        teacher_constraints=teacher_constraints, special_constraints=special_constraints,
        saturday_teachers=saturday_teachers, last_slot_restrictions=last_slot_restrictions,
        distribution_rule_type=distribution_rule_type, max_sessions_per_day=max_sessions_per_day,
        consecutive_large_hall_rule=consecutive_large_hall_rule, globally_unavailable_slots=globally_unavailable_slots,
        level_specific_large_rooms=level_specific_large_rooms, specific_small_room_assignments=specific_small_room_assignments,
        teacher_pairs=teacher_pairs, non_sharing_teacher_pairs=non_sharing_teacher_pairs,
        constraint_severities=constraint_severities, domino_teacher_names=domino_teacher_names,
    )


def teaching_pre_check(ctx, tr):
    """فحص ما قبل التوليد: ما لا يمكن تحقيقه بالإعدادات الحالية مهما فعلت الخوارزمية.
    يعيد [(«error» أو «warn»، النص)]. tr دالة الترجمة (flask_babel في الطلب، ومترجم الخوارزمية في المهمة).
    - حصص الأستاذ أكثر من الفترات المتاحة له (أيامه المسموحة، والراحة العامة، واليوم المقيَّد الصارم، وحدود البدء،
      وفترات اليوم الممنوعة من أوله وآخره إن كان قيدها صارماً).
    - نمط التوزيع (يومان/ثلاثة أيام): أيامه لا تتسع لحصصه.
    - الحد الأقصى للحصص في اليوم: لا يتسع لحصص الأستاذ في أيامه.
    - نوع القاعة: حصص النوع أكثر من عدد قاعاته في فترات الأسبوع."""
    out = []
    days, slots = ctx['days'], ctx['slots']
    if not days or not slots:
        return out
    unavailable = ctx['globally_unavailable_slots']
    sev = ctx['constraint_severities']
    restricted = ctx['day_to_idx'].get(sev.get('restricted_day', 'السبت'), -1)
    restricted_hard = sev.get('saturday_work') == 'hard'
    max_day = ctx['max_sessions_per_day']
    open_slots = [(d, s) for d in range(len(days)) for s in range(len(slots)) if (d, s) not in unavailable]

    for t in ctx['teachers']:
        name = t['name']
        lectures = ctx['lectures_by_teacher_map'].get(name) or []
        n = len(lectures)
        if not n:
            continue
        allowed = (ctx['teacher_constraints'].get(name) or {}).get('allowed_days')
        spec = ctx['special_constraints'].get(name) or {}
        usable_days = [d for d in range(len(days)) if (not allowed or d in allowed)
                       and not (restricted_hard and d == restricted and name not in ctx['saturday_teachers'])]
        per_day = {}
        edges = ctx.get('last_slot_restrictions', {}).get(name) or ()
        edges = () if isinstance(edges, str) else edges
        edges_hard = sev.get('last_slot') == 'hard'
        edge_free = 0   # الفترات الباقية بعد منع أول اليوم وآخره (للتنبيه حين يكون القيد مرناً)
        for d in usable_days:
            ss = [s for s in range(len(slots)) if (d, s) not in unavailable]
            if spec.get('always_s2_to_s4'):
                ss = [s for s in ss if 1 <= s <= 3]
            kept = [s for s in ss if (d, s) not in edges]
            edge_free += len(kept)
            per_day[d] = len(kept) if edges_hard else len(ss)   # فترات اليوم الممنوعة (صارمة)
        cap = sum(per_day.values())
        if n > cap:
            out.append(('error', tr("⛔ {teacher}: له {n} حصص، والفترات المتاحة له في أيامه المسموحة {cap} فقط، فستبقى {k} حصة دون برمجة على الأقل.").format(
                teacher=name, n=n, cap=cap, k=n - cap)))
            continue
        if edges and not edges_hard and n > edge_free and sev.get('last_slot') != 'disabled':
            out.append(('warn', tr("⚠️ {teacher}: له {n} حصص، والفترات التي يتركها له قيد «فترات اليوم» في أيامه المسموحة {cap} فقط، فسيعمل في فترة ممنوعة عليه {k} مرة على الأقل.").format(
                teacher=name, n=n, cap=edge_free, k=n - edge_free)))
        rule = spec.get('distribution_rule') or ''
        target = 2 if ('يومان' in rule or 'يومين' in rule) else (3 if 'ثلاثة أيام' in rule else 0)
        if target:
            # «بالضبط» (صارم في القيود العامة) أو «على الأكثر»، كما تحكم دالة التحقق في الخوارزمية
            exact = ctx['distribution_rule_type'] == 'strict'
            best = sum(sorted(per_day.values(), reverse=True)[:target])
            level = 'error' if sev.get('distribution') == 'hard' else 'warn'
            mark = '⛔' if level == 'error' else '⚠️'
            if exact and n < target:
                out.append((level, tr("{mark} {teacher}: نمط توزيعه «{rule}» يطلب العمل {target} أيام بالضبط، وليس له إلا {n} حصة.").format(
                    mark=mark, teacher=name, rule=rule, target=target, n=n)))
            elif exact and target > len(per_day):
                out.append((level, tr("{mark} {teacher}: نمط توزيعه «{rule}» يطلب العمل {target} أيام بالضبط، وأيامه المسموحة {d} فقط.").format(
                    mark=mark, teacher=name, rule=rule, target=target, d=len(per_day))))
            elif n > best:
                out.append((level, tr("{mark} {teacher}: نمط توزيعه «{rule}» لا يتسع لحصصه ({n})، فأكثر ما تتسع له أيامه {best} حصص.").format(
                    mark=mark, teacher=name, rule=rule, n=n, best=best)))
        if max_day and n > max_day * len(per_day):
            level = 'error' if sev.get('max_sessions') == 'hard' else 'warn'
            out.append((level, tr("{mark} {teacher}: له {n} حصص، والحد الأقصى {m} حصص في اليوم على {d} أيام مسموحة لا يتسع لها.").format(
                mark='⛔' if level == 'error' else '⚠️', teacher=name, n=n, m=max_day, d=len(per_day))))

    # أنواع القاعات
    rooms_by_type = {}
    for r in ctx['rooms_data']:
        rooms_by_type[r['type']] = rooms_by_type.get(r['type'], 0) + 1
    need = {}
    for lec in ctx['all_lectures']:
        rt = lec.get('room_type')
        if rt:
            need[rt] = need.get(rt, 0) + 1
    for rt, k in sorted(need.items()):
        cap = rooms_by_type.get(rt, 0) * len(open_slots)
        if k > cap:
            out.append(('error', tr("⛔ القاعات من نوع «{type}»: لها {k} حصة، وعددها {rooms} قاعة في {slots} فترة متاحة في الأسبوع، أي {cap} موضعاً فقط.").format(
                type=rt, k=k, rooms=rooms_by_type.get(rt, 0), slots=len(open_slots), cap=cap)))
    return out
