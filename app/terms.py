# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
السنة الجامعية والسداسي، والأرشيف
=================================
لكل برنامج (الجداول الدراسية / الحراسة السداسية / الاستدراكي) فضاء عمل واحد كما كان،
تُضاف إليه «بطاقة» تذكر سنته وسداسيه، وأرشيف يحفظ صورة كاملة من الفضاء عند الانتقال
إلى سداسٍ جديد.

قواعد ثابتة:
- الاستعادة من الأرشيف لا تمسّ حسابات الأساتذة ولا كلمات مرورهم أبداً
  (يُربط الأستاذ في الأرشيف بالأستاذ الحالي عن طريق اسمه).
- كل عملية تغيّر فضاء العمل تؤرشفه أولاً، فلا يضيع شيء.
- الاستيراد بين البرامج يكون من السداسي نفسه: من فضاء العمل إن كان على السداسي نفسه،
  وإلا من الأرشيف.
"""
import json
import re

from flask_babel import _

from app.database import (db, Teacher, Room, Level, Course, CourseNature, Setting, TeacherRequest,
                          ExamTeacher, ExamSubject, ExamDay, ExamSetting, ResitExamData,
                          ProgramTerm, TermArchive)

PROGRAMS = ('teaching', 'exams', 'resit')
TERMS = ('S1', 'S2')

# إعدادات الجداول الدراسية التي تخص السداسي المنتهي ولا تنتقل إلى السداسي الجديد
TEACHING_TERM_SETTINGS = {'schedule_result', 'published_schedule', 'published_levels', 'is_published', 'requests_locked',
                          'schedule_result_history'}
EXAMS_TERM_SETTINGS = {'exam_schedule', 'published_exam_schedule', 'is_exam_published', 'last_exam_generation',
                       'last_exam_generation_history'}
RESIT_TERM_KEYS = ('subjects', 'teacher_subjects', 'schedule', 'final_schedule', 'final_violations', 'final_replacements',
                   'final_history')


class TermError(Exception):
    """خطأ يُعرض لرئيس القسم كما هو. code يسمح للواجهة بالتصرف (مثل no_previous)."""
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


# ==========================================
# التسميات
# ==========================================
def term_name(program, term):
    if program == 'resit':
        return _("استدراكي السداسي الأول") if term == 'S1' else _("استدراكي السداسي الثاني")
    return _("السداسي الأول") if term == 'S1' else _("السداسي الثاني")


def _ui_lang():
    try:
        from flask_babel import get_locale
        return str(get_locale() or 'ar')[:2]
    except Exception:
        return 'ar'


def label(program, year, term):
    # الخط المائل يُبقي الرقمين كما كُتبا داخل النص العربي في كل المتصفحات (الشرطة قد تقلبهما).
    # بالعربية تُكتب السنة الأحدث أولاً «2027/2026» فتُقرأ من اليمين: 2026 ثم 2027،
    # وبالفرنسية والإنجليزية «2026/2027». (السنة المخزّنة تبقى 2026-2027.)
    parts = str(year).split('-')
    if len(parts) == 2 and _ui_lang() == 'ar':
        shown = f"{parts[1]}/{parts[0]}"
    else:
        shown = str(year).replace('-', '/')
    return f"{term_name(program, term)} — {shown}"


# ما قد يأتي مع السنة عند النسخ من الصفحة أو الكتابة بلوحة مفاتيح عربية
_BIDI_MARKS = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c\\s]')
_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
_DASHES = re.compile('[\u2010-\u2015\u2212\u0640/]')


def normalize_year(year):
    """«2026-2027» مهما كُتبت: أرقام عربية، شرطة أخرى، علامات اتجاه خفية، أو بترتيب معكوس."""
    y = _BIDI_MARKS.sub('', str(year or '')).translate(_DIGITS)
    y = _DASHES.sub('-', y)
    m = re.fullmatch(r'(\d{4})-(\d{4})', y)
    if not m:
        return y
    a, b = int(m.group(1)), int(m.group(2))
    if a == b + 1:          # كُتبت أو لُصقت معكوسة: 2027-2026
        a, b = b, a
    return f"{a}-{b}"


def validate_label(year, term):
    year = normalize_year(year)
    m = re.fullmatch(r'(\d{4})-(\d{4})', year)
    if not m or int(m.group(2)) != int(m.group(1)) + 1:
        raise TermError(_("صيغة السنة الجامعية غير صحيحة. مثال: 2026-2027"))
    if term not in TERMS:
        raise TermError(_("السداسي غير صحيح."))
    return year, term


def previous_year(year):
    a, b = year.split('-')
    return f"{int(a) - 1}-{int(b) - 1}"


def _check_program(program):
    if program not in PROGRAMS:
        raise TermError(_("برنامج غير معروف."))


# ==========================================
# السداسي الحالي لكل برنامج
# ==========================================
def get_current(tenant_id, program):
    row = ProgramTerm.query.filter_by(tenant_id=tenant_id, program=program).first()
    return {'year': row.year, 'term': row.term} if row else None


def set_current(tenant_id, program, year, term):
    _check_program(program)
    year, term = validate_label(year, term)
    row = ProgramTerm.query.filter_by(tenant_id=tenant_id, program=program).first()
    if row:
        row.year, row.term = year, term
    else:
        db.session.add(ProgramTerm(tenant_id=tenant_id, program=program, year=year, term=term))
    db.session.flush()


# ==========================================
# الصور (snapshots) والاستعادة لكل برنامج
# ==========================================
def _course_ids(raw):
    try:
        ids = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    out = []
    for i in ids if isinstance(ids, list) else []:
        try:
            out.append(int(i))
        except (TypeError, ValueError):
            pass
    return out


def teaching_snapshot(tenant_id):
    teachers = Teacher.query.filter_by(tenant_id=tenant_id).all()
    t_name = {t.id: t.name for t in teachers}
    courses = Course.query.filter_by(tenant_id=tenant_id).all()
    c_name = {c.id: c.name for c in courses}
    return {
        'teachers': [{'name': t.name, 'show_assigned': t.show_assigned or 0} for t in teachers],
        'rooms': [{'name': r.name, 'type': r.type} for r in Room.query.filter_by(tenant_id=tenant_id)],
        'levels': [{'name': l.name} for l in Level.query.filter_by(tenant_id=tenant_id)],
        'course_natures': [{'name': n.name, 'symbol': n.symbol} for n in CourseNature.query.filter_by(tenant_id=tenant_id)],
        'courses': [{'name': c.name, 'room_type': c.room_type, 'division': c.division,
                     'specialization': c.specialization, 'course_nature': c.course_nature,
                     'teacher_name': t_name.get(c.teacher_id),
                     'level_names': [l.name for l in c.levels]} for c in courses],
        'settings': [{'key': s.key, 'value': s.value} for s in Setting.query.filter_by(tenant_id=tenant_id)
                     if s.key != 'schedule_result_history'],   # سجل التراجع لا يدخل الأرشيف
        'teacher_requests': [{'teacher_name': t_name.get(r.teacher_id),
                              'requested_courses': [c_name[i] for i in _course_ids(r.requested_courses) if i in c_name],
                              'requested_days': r.requested_days, 'status': r.status}
                             for r in TeacherRequest.query.filter_by(tenant_id=tenant_id)],
    }


def _teachers_by_name(tenant_id, wanted):
    """الأساتذة الحاليون بأسمائهم، مع إضافة من لا يوجد منهم (الحسابات الحالية لا تُمسّ)."""
    existing = {t.name: t for t in Teacher.query.filter_by(tenant_id=tenant_id)}
    for t in wanted:
        name = t['name'] if isinstance(t, dict) else t
        if name and name not in existing:
            obj = Teacher(name=name, tenant_id=tenant_id,
                          show_assigned=(t.get('show_assigned', 0) if isinstance(t, dict) else 0))
            db.session.add(obj)
            existing[name] = obj
    db.session.flush()
    return existing


def _levels_by_name(tenant_id, names):
    existing = {l.name: l for l in Level.query.filter_by(tenant_id=tenant_id)}
    for n in names:
        if n and n not in existing:
            obj = Level(name=n, tenant_id=tenant_id)
            db.session.add(obj)
            existing[n] = obj
    db.session.flush()
    return existing


def _replace_courses(tenant_id, courses, teachers, with_teachers=True):
    for c in Course.query.filter_by(tenant_id=tenant_id).all():
        c.levels = []
        db.session.delete(c)
    db.session.flush()
    levels = _levels_by_name(tenant_id, {n for c in courses for n in c.get('level_names', [])})
    for c in courses:
        teacher = teachers.get(c.get('teacher_name')) if with_teachers else None
        obj = Course(name=c['name'], room_type=c.get('room_type') or '', division=c.get('division'),
                     specialization=c.get('specialization'), course_nature=c.get('course_nature'),
                     teacher_id=teacher.id if teacher else None, tenant_id=tenant_id)
        obj.levels = [levels[n] for n in c.get('level_names', []) if n in levels]
        db.session.add(obj)
    db.session.flush()


def teaching_restore(tenant_id, data):
    teachers = _teachers_by_name(tenant_id, data.get('teachers', []))
    for t in data.get('teachers', []):
        if t['name'] in teachers:
            teachers[t['name']].show_assigned = t.get('show_assigned', 0)

    TeacherRequest.query.filter_by(tenant_id=tenant_id).delete()
    _replace_courses(tenant_id, data.get('courses', []), teachers)

    CourseNature.query.filter_by(tenant_id=tenant_id).delete()
    Room.query.filter_by(tenant_id=tenant_id).delete()
    used_levels = {n for c in data.get('courses', []) for n in c.get('level_names', [])}
    wanted_levels = {l['name'] for l in data.get('levels', [])} | used_levels
    for l in Level.query.filter_by(tenant_id=tenant_id).all():
        if l.name not in wanted_levels:
            db.session.delete(l)
    Setting.query.filter_by(tenant_id=tenant_id).delete()
    db.session.flush()

    _levels_by_name(tenant_id, wanted_levels)
    for n in data.get('course_natures', []):
        db.session.add(CourseNature(name=n['name'], symbol=n['symbol'], tenant_id=tenant_id))
    for r in data.get('rooms', []):
        db.session.add(Room(name=r['name'], type=r['type'], tenant_id=tenant_id))
    for s in data.get('settings', []):
        db.session.add(Setting(key=s['key'], value=s['value'], tenant_id=tenant_id))
    db.session.flush()

    course_id = {}
    for c in Course.query.filter_by(tenant_id=tenant_id):
        course_id.setdefault(c.name, c.id)
    for r in data.get('teacher_requests', []):
        teacher = teachers.get(r.get('teacher_name'))
        if not teacher:
            continue
        ids = [course_id[n] for n in r.get('requested_courses', []) if n in course_id]
        db.session.add(TeacherRequest(teacher_id=teacher.id, tenant_id=tenant_id, status=r.get('status'),
                                      requested_courses=json.dumps(ids), requested_days=r.get('requested_days')))
    db.session.flush()


def _resit_state(tenant_id):
    from app.resit_data_manager import get_tenant_state
    return get_tenant_state(tenant_id_override=tenant_id)


def resit_snapshot(tenant_id):
    from app.routes.exams_routes.exams_backup import RESIT_SETTING_KEYS
    data = json.loads(json.dumps(_resit_state(tenant_id).db_dict))  # نسخة مستقلة
    data.pop('final_history', None)   # سجل التراجع لا يدخل الأرشيف
    data['_publication'] = {s.key: s.value for s in ExamSetting.query.filter(
        ExamSetting.tenant_id == tenant_id, ExamSetting.key.in_(RESIT_SETTING_KEYS))}
    return data


def resit_restore(tenant_id, data):
    from sqlalchemy.orm.attributes import flag_modified
    from app.routes.exams_routes.exams_backup import RESIT_SETTING_KEYS
    data = dict(data)
    publication = data.pop('_publication', {}) or {}
    state = _resit_state(tenant_id)
    state.db_dict = data
    flag_modified(state, 'db_dict')
    ExamSetting.query.filter(ExamSetting.tenant_id == tenant_id,
                             ExamSetting.key.in_(RESIT_SETTING_KEYS)).delete(synchronize_session=False)
    for k, v in publication.items():
        db.session.add(ExamSetting(key=k, value=v, tenant_id=tenant_id))
    db.session.flush()


def snapshot(tenant_id, program):
    _check_program(program)
    if program == 'teaching':
        return teaching_snapshot(tenant_id)
    if program == 'exams':
        from app.routes.exams_routes.exams_backup import build_exams_backup
        return build_exams_backup(tenant_id)
    return resit_snapshot(tenant_id)


def restore(tenant_id, program, data):
    _check_program(program)
    if program == 'teaching':
        teaching_restore(tenant_id, data)
    elif program == 'exams':
        from app.routes.exams_routes.exams_backup import restore_exams_data
        restore_exams_data(tenant_id, data)
    else:
        resit_restore(tenant_id, data)


# ==========================================
# الأرشيف
# ==========================================
def archive_meta(a):
    return {'id': a.id, 'program': a.program, 'year': a.year, 'term': a.term,
            'label': label(a.program, a.year, a.term), 'kind': a.kind,
            'created_at': a.created_at.strftime('%Y-%m-%d %H:%M') if a.created_at else '',
            'size_kb': max(1, (a.size or 0) // 1024)}


def list_archives(tenant_id, program):
    rows = (TermArchive.query.filter_by(tenant_id=tenant_id, program=program)
            .order_by(TermArchive.created_at.desc(), TermArchive.id.desc()).all())
    return [archive_meta(a) for a in rows]


def get_archive(tenant_id, program, archive_id):
    a = TermArchive.query.filter_by(id=archive_id, tenant_id=tenant_id, program=program).first()
    if not a:
        raise TermError(_("هذه النسخة المؤرشفة غير موجودة."))
    return a


def archive_current(tenant_id, program, kind='manual'):
    current = get_current(tenant_id, program)
    if not current:
        raise TermError(_("حدد أولاً السنة الجامعية والسداسي لفضاء العمل الحالي، ليُؤرشف بهما."), code='no_label')
    text = json.dumps(snapshot(tenant_id, program), ensure_ascii=False)
    a = TermArchive(tenant_id=tenant_id, program=program, year=current['year'], term=current['term'],
                    kind=kind, size=len(text.encode('utf-8')), data=text)
    db.session.add(a)
    db.session.flush()
    return a


def latest_archive(tenant_id, program, year, term):
    return (TermArchive.query.filter_by(tenant_id=tenant_id, program=program, year=year, term=term)
            .order_by(TermArchive.created_at.desc(), TermArchive.id.desc()).first())


def restore_archive(tenant_id, program, archive_id):
    """يُؤرشف الفضاء الحالي أولاً (إن كانت له تسمية)، ثم يستعيد النسخة ويتبنّى سنتها وسداسيها."""
    a = get_archive(tenant_id, program, archive_id)
    if get_current(tenant_id, program):
        archive_current(tenant_id, program, kind='before_restore')
    restore(tenant_id, program, json.loads(a.data))
    set_current(tenant_id, program, a.year, a.term)


def delete_archive(tenant_id, program, archive_id):
    db.session.delete(get_archive(tenant_id, program, archive_id))
    db.session.flush()


# ==========================================
# مصدر بيانات السداسي نفسه (للاستيراد بين البرامج)
# ==========================================
def source_for_term(tenant_id, source_program, year, term):
    """
    بيانات البرنامج المصدر للسنة والسداسي المطلوبين:
    من فضاء عمله إن كان على السداسي نفسه، وإلا من أحدث نسخة مؤرشفة له.
    يعيد None إن لم توجد. وإن لم تكن للسداسي المطلوب تسمية، يُستعمل فضاء العمل كما كان سابقاً.
    """
    current = get_current(tenant_id, source_program)
    if year is None or current is None or (current['year'], current['term']) == (year, term):
        return snapshot(tenant_id, source_program)
    a = latest_archive(tenant_id, source_program, year, term)
    return json.loads(a.data) if a else None


def source_for_program(tenant_id, target_program, source_program):
    """بيانات المصدر المطابقة لسداسي البرنامج الهدف، مع رسالة واضحة إن لم توجد."""
    target = get_current(tenant_id, target_program)
    year, term = (target['year'], target['term']) if target else (None, None)
    data = source_for_term(tenant_id, source_program, year, term)
    if data is None:
        raise TermError(_("لا توجد بيانات {source} لـ {label}: لا في فضاء العمل ولا في الأرشيف.").format(
            source=_("الجداول الدراسية") if source_program == 'teaching' else _("الحراسة السداسية"),
            label=label(source_program, year, term)), code='no_source')
    return data


# ==========================================
# بدء سداسٍ جديد
# ==========================================
def start_new_term(tenant_id, program, year, term, options=None):
    """
    options (الجداول الدراسية):
      courses: 'previous_year' (افتراضي: نسخ مواد السداسي المماثل من السنة الماضية) | 'keep' | 'empty'
      keep_assignments: الإبقاء على إسناد المواد للأساتذة (افتراضي True)
      keep_constraints: الإبقاء على القيود والشروط (افتراضي True)
    options (الحراسة والاستدراكي):
      auto_import: استيراد بيانات السداسي نفسه من البرنامج المصدر مباشرة (افتراضي True)
    يعيد ملخصاً نصياً لما حدث.
    """
    _check_program(program)
    options = options or {}
    year, term = validate_label(year, term)
    current = get_current(tenant_id, program)
    if not current:
        raise TermError(_("حدد أولاً السنة الجامعية والسداسي لفضاء العمل الحالي، ليُؤرشف بهما."), code='no_label')
    if (current['year'], current['term']) == (year, term):
        raise TermError(_("فضاء العمل على هذا السداسي أصلاً."))

    notes = []
    if program == 'teaching':
        mode = options.get('courses', 'previous_year')
        keep_assign = options.get('keep_assignments', True)
        previous = None
        if mode == 'previous_year':
            previous = latest_archive(tenant_id, 'teaching', previous_year(year), term)
            if not previous:
                raise TermError(_("لا يوجد في الأرشيف {label} لنسخ موادّه. اختر إبقاء المواد الحالية أو البدء دونها.").format(
                    label=label('teaching', previous_year(year), term)), code='no_previous')

    archived = archive_current(tenant_id, program, kind='term_end')
    notes.append(_("أُرشف {label}.").format(label=label(program, archived.year, archived.term)))

    if program == 'teaching':
        if mode == 'previous_year':
            old = json.loads(previous.data)
            teachers = {t.name: t for t in Teacher.query.filter_by(tenant_id=tenant_id)}
            _replace_courses(tenant_id, old.get('courses', []), teachers, with_teachers=keep_assign)
            present = {n.name for n in CourseNature.query.filter_by(tenant_id=tenant_id)}
            for n in old.get('course_natures', []):
                if n['name'] not in present:
                    db.session.add(CourseNature(name=n['name'], symbol=n['symbol'], tenant_id=tenant_id))
            notes.append(_("نُسخت {n} مادة من {label}.").format(
                n=len(old.get('courses', [])), label=label('teaching', previous.year, previous.term)))
        elif mode == 'empty':
            _replace_courses(tenant_id, [], {})
            notes.append(_("فُرّغت قائمة المواد."))
        elif not keep_assign:
            for c in Course.query.filter_by(tenant_id=tenant_id):
                c.teacher_id = None
        TeacherRequest.query.filter_by(tenant_id=tenant_id).delete()
        drop = set(TEACHING_TERM_SETTINGS)
        if not options.get('keep_constraints', True):
            drop.add('schedule_conditions')
        Setting.query.filter(Setting.tenant_id == tenant_id, Setting.key.in_(drop)).delete(synchronize_session=False)
        set_current(tenant_id, program, year, term)

    elif program == 'exams':
        for t in ExamTeacher.query.filter_by(tenant_id=tenant_id):
            t.subjects = []
        for s in ExamSubject.query.filter_by(tenant_id=tenant_id).all():
            s.levels = []
            db.session.delete(s)
        ExamDay.query.filter_by(tenant_id=tenant_id).delete()
        ExamSetting.query.filter(ExamSetting.tenant_id == tenant_id,
                                 ExamSetting.key.in_(EXAMS_TERM_SETTINGS)).delete(synchronize_session=False)
        db.session.flush()
        set_current(tenant_id, program, year, term)
        if options.get('auto_import', True):
            def _exams_import():
                c = import_exams_from_teaching(tenant_id)
                return _("استُورد من الجداول الدراسية للسداسي نفسه: {p} أستاذ، {s} مادة، {a} إسناد.").format(
                    p=c['added_profs'], s=c['added_subjects'], a=c['added_assignments'])
            notes.append(_import_note(_exams_import))

    else:  # resit
        from sqlalchemy.orm.attributes import flag_modified
        from app.routes.exams_routes.exams_backup import RESIT_SETTING_KEYS
        state = _resit_state(tenant_id)
        d = dict(state.db_dict)
        for k in RESIT_TERM_KEYS:
            d[k] = [] if k in ('subjects', 'final_violations', 'final_replacements', 'final_history') else {}
        state.db_dict = d
        flag_modified(state, 'db_dict')
        ExamSetting.query.filter(ExamSetting.tenant_id == tenant_id,
                                 ExamSetting.key.in_(RESIT_SETTING_KEYS)).delete(synchronize_session=False)
        db.session.flush()
        set_current(tenant_id, program, year, term)
        if options.get('auto_import', True):
            notes.append(_import_note(lambda: import_resit_from_exams(tenant_id)))

    db.session.flush()
    return notes


def _import_note(fn):
    try:
        return fn()
    except TermError as e:
        return str(e)


# ==========================================
# الاستيراد بين البرامج (من السداسي نفسه)
# ==========================================
def import_exams_from_teaching(tenant_id):
    """استيراد الأساتذة والمستويات والمواد (المحاضرات) والإسناد من الجداول الدراسية للسداسي نفسه."""
    from app.database import ExamLevel
    src = source_for_program(tenant_id, 'exams', 'teaching')
    settings = {s['key']: s['value'] for s in src.get('settings', [])}
    sym_td = settings.get('symbol_td') or _("[أم]")
    sym_tp = settings.get('symbol_tp') or _("[أت]")

    counts = {'added_profs': 0, 'added_levels': 0, 'added_subjects': 0, 'added_assignments': 0}
    teachers = {t.name: t for t in ExamTeacher.query.filter_by(tenant_id=tenant_id)}
    for t in src.get('teachers', []):
        if t['name'] not in teachers:
            teachers[t['name']] = ExamTeacher(name=t['name'], tenant_id=tenant_id)
            db.session.add(teachers[t['name']])
            counts['added_profs'] += 1
    levels = {l.name: l for l in ExamLevel.query.filter_by(tenant_id=tenant_id)}
    for l in src.get('levels', []):
        if l['name'] not in levels:
            levels[l['name']] = ExamLevel(name=l['name'], tenant_id=tenant_id)
            db.session.add(levels[l['name']])
            counts['added_levels'] += 1
    db.session.flush()

    subjects = {s.name: s for s in ExamSubject.query.filter_by(tenant_id=tenant_id)}
    for c in src.get('courses', []):
        if sym_td in c['name'] or sym_tp in c['name']:
            continue  # الأعمال الموجهة والتطبيقية لا امتحان مستقل لها
        lvl_objs = [levels[n] for n in c.get('level_names', []) if n in levels]
        if not lvl_objs:
            continue
        subject = subjects.get(c['name'])
        if not subject:
            subject = ExamSubject(name=c['name'], tenant_id=tenant_id)
            db.session.add(subject)
            subjects[c['name']] = subject
            counts['added_subjects'] += 1
        for lvl in lvl_objs:
            if lvl not in subject.levels:
                subject.levels.append(lvl)
        teacher = teachers.get(c.get('teacher_name'))
        if teacher and subject not in teacher.subjects:
            teacher.subjects.append(subject)
            counts['added_assignments'] += 1
    db.session.flush()
    return counts


def import_resit_from_exams(tenant_id):
    """استيراد الأساتذة والقاعات والمستويات والمواد والإسناد من الحراسة السداسية للسداسي نفسه."""
    from sqlalchemy.orm.attributes import flag_modified
    src = source_for_program(tenant_id, 'resit', 'exams')
    if not src.get('teachers') and not src.get('subjects'):
        raise TermError(_("⚠️ البيانات في نظام الامتحانات السداسية تبدو فارغة. تأكد من إدخالها هناك أولاً."), code='empty')

    no_level = _("بدون مستوى")

    def combined(level_names):
        names = sorted(level_names or [])
        return " + ".join(names) if names else no_level

    subject_level = {}
    for s in src.get('subjects', []):
        names = s.get('level_names')
        if names is None:
            names = [s['level_name']] if s.get('level_name') else []
        subject_level[s.get('old_id', s['name'])] = (s['name'], combined(names))

    state = _resit_state(tenant_id)
    d = dict(state.db_dict)
    d['teachers'] = [t['name'] for t in src.get('teachers', [])]
    d['rooms'] = {r['name']: r['type'] for r in src.get('rooms', [])}
    levels = {l['name'] for l in src.get('levels', [])}
    d['subjects'] = []
    for name, lvl in subject_level.values():
        if lvl != no_level:
            levels.add(lvl)
        d['subjects'].append({'name': name, 'level': lvl})
    d['levels'] = sorted(levels)

    by_name = {}
    for key, (name, lvl) in subject_level.items():
        by_name.setdefault(name, (name, lvl))
    ts = {}
    for t in src.get('teachers', []):
        if t.get('subject_ids') is not None:
            subs = [subject_level[i] for i in t['subject_ids'] if i in subject_level]
        else:
            subs = [by_name[n] for n in t.get('subjects', []) if n in by_name]
        if subs:
            ts[t['name']] = [f"{n} ({l})" for n, l in subs]
    d['teacher_subjects'] = ts
    state.db_dict = d
    flag_modified(state, 'db_dict')
    db.session.flush()
    return _("✅ تم سحب البيانات بنجاح! استُورِد: ({t_count}) أستاذ، ({r_count}) قاعة، و({s_count}) مادة.").format(
        t_count=len(d['teachers']), r_count=len(d['rooms']), s_count=len(d['subjects']))


# ==========================================
# عرض سداسٍ مؤرشف وتصديره دون استعادته
# ==========================================
def _setting_value(data, key):
    raw = next((s['value'] for s in data.get('settings', []) if s['key'] == key), None)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def teaching_archive_schedule(data):
    """
    جداول سداسٍ مؤرشف للجداول الدراسية بالصيغة التي تستعملها التصديرات:
    schedule (المستويات)، prof_schedules (الأساتذة)، free_rooms (القاعات الشاغرة)، days، slots.
    يعيد None إن لم يُولَّد جدول في ذلك السداسي.
    """
    # الجدول المنشور أولاً (كما وصل إلى الأساتذة)، وإلا آخر جدول مولَّد
    published = _setting_value(data, 'published_levels') or {}
    if published.get('schedule'):
        schedule = published['schedule']
        days, slots = list(published.get('days') or []), list(published.get('slots') or [])
    else:
        schedule = _setting_value(data, 'schedule_result')
        if not schedule:
            return None
        days, slots = [], []
    structure = _setting_value(data, 'schedule_structure') or []
    days = days or [d['name'] for d in structure]
    slots = slots or ([f"{s['start']}-{s['end']}" for s in structure[0].get('slots', [])] if structure else [])
    if not days or not slots:  # احتياط: استنتاج الأبعاد من الجدول نفسه
        grid = next(iter(schedule.values()), [])
        days = days or [str(i + 1) for i in range(len(grid))]
        slots = slots or [str(i + 1) for i in range(len(grid[0]) if grid else 0)]

    prof = {}
    for level, grid in schedule.items():
        for d, day in enumerate(grid):
            for s, slot in enumerate(day):
                for lec in slot:
                    name = lec.get('teacher_name')
                    if not name:
                        continue
                    p = prof.setdefault(name, [[[] for _x in slots] for _y in days])
                    copy = dict(lec)
                    copy['level'] = level
                    if d < len(days) and s < len(slots):
                        p[d][s].append(copy)

    free = [[[] for _x in slots] for _y in days]
    rooms = [r['name'] for r in data.get('rooms', [])]
    for d in range(len(days)):
        for s in range(len(slots)):
            busy = {lec.get('room') for grid in schedule.values()
                    if d < len(grid) and s < len(grid[d]) for lec in grid[d][s] if lec.get('room')}
            free[d][s] = [r for r in rooms if r not in busy]

    return {'schedule': schedule, 'prof_schedules': dict(sorted(prof.items())),
            'free_rooms': free, 'days': days, 'slots': slots}


def teaching_archive_source(data):
    """'published' إن حُفظ جدول منشور في ذلك السداسي، وإلا 'generated' إن وُجد جدول مولَّد، وإلا None."""
    if (_setting_value(data, 'published_levels') or {}).get('schedule'):
        return 'published'
    return 'generated' if _setting_value(data, 'schedule_result') else None


def exams_archive_source(data):
    """'published' إن نُشر جدول في ذلك السداسي، وإلا 'generated' إن حُفظ جدول مولَّد، وإلا None."""
    if _setting_value(data, 'published_exam_schedule'):
        return 'published'
    last = _setting_value(data, 'last_exam_generation') or {}
    return 'generated' if last.get('schedule') else None


def exams_archive_schedule(data):
    """جدول الحراسة المنشور في ذلك السداسي، وإلا آخر جدول مولَّد لم يُنشر."""
    published = _setting_value(data, 'published_exam_schedule')
    if published:
        return published
    return (_setting_value(data, 'last_exam_generation') or {}).get('schedule') or None


def resit_archive_schedule(data):
    return data.get('final_schedule') or None


def archive_schedule(program, data):
    if program == 'teaching':
        return teaching_archive_schedule(data)
    if program == 'exams':
        return exams_archive_schedule(data)
    return resit_archive_schedule(data)
