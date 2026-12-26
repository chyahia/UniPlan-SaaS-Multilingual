# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
import io
import json

from flask import Blueprint, jsonify, request, session, send_file
from app.database import db, Teacher, Course, Setting
from flask_babel import _  # ✨ استيراد دالة الترجمة

assignments_bp = Blueprint('assignments', __name__)

# جلب كافة الأساتذة والمواد مع حالة الإسناد الحالية
@assignments_bp.route('/api/assignments/data', methods=['GET'])
def get_assignments_data():
    tenant_id = session.get('tenant_id')
    
    teachers = Teacher.query.filter_by(tenant_id=tenant_id).all()
    teachers_data = [{"id": t.id, "name": t.name} for t in teachers]
    
    courses = Course.query.filter_by(tenant_id=tenant_id).all()
    courses_data = []
    
    for c in courses:
        levels_str = _("، ").join([l.name for l in c.levels]) # ✨ ترجمة الفاصلة
        
        # التصحيح هنا: التحقق من وجود الأستاذ فعلياً
        teacher_name = None
        if c.teacher_id:
            teacher_obj = next((t for t in teachers if t.id == c.teacher_id), None)
            if teacher_obj:
                teacher_name = teacher_obj.name
            else:
                # إذا كان teacher_id موجوداً في المادة لكنه محذوف من جدول الأساتذة
                c.teacher_id = None
                db.session.commit()
        
        courses_data.append({
            "id": c.id,
            "name": c.name,
            "room_type": c.room_type,
            "teacher_id": c.teacher_id, # سيصبح None تلقائياً إذا تم حذفه
            "teacher_name": teacher_name, # سيكون None إذا تم حذفه
            "levels": levels_str,
            "units": course_units(c.course_nature),
            "kind": course_kind(c.course_nature),
        })

    last_year, archive_label = last_year_teachers(tenant_id, courses)
    for cd in courses_data:
        cd["last_year_teacher"] = last_year.get(cd["id"])
    targets = load_targets(tenant_id)
    valid = {t.id for t in teachers}
    return jsonify({'teachers': teachers_data, 'courses': courses_data, 'last_year_label': archive_label,
                    'load_targets': {str(k): v for k, v in targets.items() if k in valid}})


# عبء المادة بوحدة «الأعمال الموجهة»: 4 محاضرات = محاضرتان + 3 أعمال موجهة = 6 أعمال موجهة
LECTURE_NATURE = 'محاضرة'


def course_units(nature):
    return 1.5 if (nature or '').strip() == LECTURE_NATURE else 1.0


def course_kind(nature):
    """'lecture' أو 'tp' (أعمال تطبيقية) أو 'td' (أعمال موجهة، وكل ما سواها)."""
    n = (nature or '').strip()
    if n == LECTURE_NATURE:
        return 'lecture'
    return 'tp' if 'تطبيقي' in n else 'td'


# ⚖️ النصيب الخاص لبعض الأساتذة (تخفيف لمسؤولية إدارية، أو زيادة): {معرّف الأستاذ: وحدات}
LOAD_TARGETS_KEY = 'assignment_load_targets'


def load_targets(tenant_id):
    s = Setting.query.filter_by(key=LOAD_TARGETS_KEY, tenant_id=tenant_id).first()
    try:
        raw = json.loads(s.value) if s else {}
        return {int(k): float(v) for k, v in raw.items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def teacher_shares(total_units, teacher_ids, targets):
    """نصيب كل أستاذ: نصيبه الخاص إن حُدِّد، وإلا ما بقي من العبء مقسوماً على البقية."""
    teacher_ids = list(teacher_ids)
    custom = {t: targets[t] for t in teacher_ids if t in targets}
    rest = len(teacher_ids) - len(custom)
    fair = max(0.0, total_units - sum(custom.values())) / rest if rest else 0.0
    return {t: custom.get(t, fair) for t in teacher_ids}, fair


@assignments_bp.route('/api/assignments/load_target', methods=['POST'])
def set_load_target():
    """يحدّد نصيباً خاصاً لأستاذ، أو يلغيه (target = null)."""
    tenant_id = session.get('tenant_id')
    data = request.json or {}
    teacher = Teacher.query.filter_by(id=data.get('teacher_id'), tenant_id=tenant_id).first()
    if not teacher:
        return jsonify({'error': _('الأستاذ غير موجود')}), 404
    target = data.get('target')
    targets = load_targets(tenant_id)
    if target is None or target == '':
        targets.pop(teacher.id, None)
    else:
        try:
            target = round(float(target), 2)
        except (ValueError, TypeError):
            return jsonify({'error': _('قيمة غير صالحة')}), 400
        if not 0 <= target <= 100:
            return jsonify({'error': _('قيمة غير صالحة')}), 400
        targets[teacher.id] = target
    value = json.dumps({str(k): v for k, v in targets.items()})
    s = Setting.query.filter_by(key=LOAD_TARGETS_KEY, tenant_id=tenant_id).first()
    if s:
        s.value = value
    else:
        db.session.add(Setting(key=LOAD_TARGETS_KEY, value=value, tenant_id=tenant_id))
    db.session.commit()
    return jsonify({'success': True, 'load_targets': {str(k): v for k, v in targets.items()}})


@assignments_bp.route('/api/assignments/bulk_assign', methods=['POST'])
def bulk_assign():
    """إسناد دفعة من الأزواج (مادة، أستاذ). لا تُمسّ مادة مسندة من قبل."""
    tenant_id = session.get('tenant_id')
    pairs = (request.json or {}).get('pairs') or []
    teacher_ids = {t.id for t in Teacher.query.filter_by(tenant_id=tenant_id).all()}
    assigned, skipped = 0, 0
    for p in pairs:
        try:
            cid, tid = int(p.get('course_id')), int(p.get('teacher_id'))
        except (ValueError, TypeError, AttributeError):
            skipped += 1
            continue
        course = Course.query.filter_by(id=cid, tenant_id=tenant_id).first()
        if not course or course.teacher_id is not None or tid not in teacher_ids:
            skipped += 1
            continue
        course.teacher_id = tid
        assigned += 1
    db.session.commit()
    return jsonify({'success': True, 'assigned': assigned, 'skipped': skipped})


def load_report_rows(tenant_id):
    """صفوف جدول توزيع العبء: لكل أستاذ عدد محاضراته وأعماله الموجهة والتطبيقية ووحداته ونصيبه والفرق،
    ثم صف المواد غير المسندة. تُرتَّب بحسب الاسم."""
    teachers = Teacher.query.filter_by(tenant_id=tenant_id).all()
    courses = Course.query.filter_by(tenant_id=tenant_id).all()
    targets = load_targets(tenant_id)
    total = sum(course_units(c.course_nature) for c in courses)
    shares, fair = teacher_shares(total, [t.id for t in teachers], targets)
    valid = {t.id for t in teachers}
    stats = {t.id: {'lecture': 0, 'td': 0, 'tp': 0, 'units': 0.0} for t in teachers}
    free = {'lecture': 0, 'td': 0, 'tp': 0, 'units': 0.0}
    for c in courses:
        st = stats[c.teacher_id] if c.teacher_id in valid else free
        st[course_kind(c.course_nature)] += 1
        st['units'] += course_units(c.course_nature)
    rows = []
    for t in sorted(teachers, key=lambda t: t.name or ''):
        st = stats[t.id]
        rows.append({'name': t.name, **st, 'share': round(shares[t.id], 2), 'custom': t.id in targets,
                     'diff': round(st['units'] - shares[t.id], 2)})
    return rows, free, round(fair, 2)


@assignments_bp.route('/api/assignments/load_report.xlsx', methods=['GET'])
def load_report_excel():
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    tenant_id = session.get('tenant_id')
    rows, free, fair = load_report_rows(tenant_id)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _("توزيع العبء")
    ws.sheet_view.rightToLeft = True
    headers = [_("الأستاذ"), _("المحاضرات"), _("الأعمال الموجهة"), _("الأعمال التطبيقية"),
               _("مجموع الوحدات"), _("النصيب"), _("الفرق")]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(start_color="2c3e50", fill_type="solid")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True, readingOrder=2)

    red = PatternFill(start_color="FADBD8", fill_type="solid")
    orange = PatternFill(start_color="FDEBD0", fill_type="solid")
    for r in rows:
        share = f"{r['share']:g} *" if r['custom'] else r['share']
        ws.append([r['name'], r['lecture'], r['td'], r['tp'], r['units'], share, r['diff']])
        if r['diff'] < -1:
            ws.cell(ws.max_row, 7).fill = red
        elif r['diff'] > 1:
            ws.cell(ws.max_row, 7).fill = orange
    if free['lecture'] + free['td'] + free['tp']:
        ws.append([_("مواد غير مسندة"), free['lecture'], free['td'], free['tp'], free['units'], '', ''])
        for cell in ws[ws.max_row]:
            cell.font = Font(italic=True, color="C0392B")
    total_row = [_("المجموع"), sum(r['lecture'] for r in rows) + free['lecture'],
                 sum(r['td'] for r in rows) + free['td'], sum(r['tp'] for r in rows) + free['tp'],
                 sum(r['units'] for r in rows) + free['units'], '', '']
    ws.append(total_row)
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="center", vertical="center", readingOrder=2)
    ws.append([])
    ws.append([_("الوحدة: الأعمال الموجهة؛ المحاضرة = 1.5. النصيب العادل لمن لا نصيب خاصاً له: %(fair)s. (*) نصيب خاص.", fair=f"{fair:g}")])
    ws.column_dimensions['A'].width = 30
    for col in 'BCDEFG':
        ws.column_dimensions[col].width = 14

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     download_name="Teaching_Load.xlsx", as_attachment=True)


def last_year_teachers(tenant_id, courses):
    """({معرّف المادة: من درّسها في السداسي نفسه من السنة الماضية}, تسمية ذلك الأرشيف) من آخر أرشيف له.
    تُطابَق المادة باسمها (ويحمل اسمها مستواها). لا أرشيف: ({}، None)."""
    from app.terms import get_current, previous_year, latest_archive
    try:
        current = get_current(tenant_id, 'teaching')
        if not current:
            return {}, None
        prev = previous_year(current['year'])
        archive = latest_archive(tenant_id, 'teaching', prev, current['term'])
        if not archive:
            return {}, None
        data = json.loads(archive.data)
    except (ValueError, TypeError, AttributeError):
        return {}, None
    by_name = {}
    for c in data.get('courses') or []:
        name, teacher = (c.get('name') or '').strip(), c.get('teacher_name')
        if name and teacher:
            by_name.setdefault(name, teacher)
    out = {c.id: by_name[c.name.strip()] for c in courses if c.name and c.name.strip() in by_name}
    return out, f"{prev} {current['term']}"

# تخصيص (إسناد) مجموعة مواد لأستاذ
@assignments_bp.route('/api/assignments/assign', methods=['POST'])
def assign_courses():
    tenant_id = session.get('tenant_id')
    data = request.json
    teacher_id = data.get('teacher_id')
    course_ids = data.get('course_ids', [])
    
    if not teacher_id or not course_ids:
        return jsonify({'error': _('بيانات مفقودة')}), 400 # ✨ ترجمة نص الخطأ
        
    # فلترة المواد بـ tenant_id لضمان أن رئيس القسم لا يسند مواد أقسام أخرى
    courses = Course.query.filter(Course.id.in_(course_ids), Course.tenant_id == tenant_id).all()
    
    for course in courses:
        course.teacher_id = teacher_id
        
    db.session.commit()
    return jsonify({'success': True})

# إلغاء إسناد مادة واحدة (للنقر المزدوج على المادة)
@assignments_bp.route('/api/assignments/unassign_course/<int:course_id>', methods=['POST'])
def unassign_course(course_id):
    tenant_id = session.get('tenant_id')
    
    course = Course.query.filter_by(id=course_id, tenant_id=tenant_id).first()
    if course:
        course.teacher_id = None
        db.session.commit()
        
    return jsonify({'success': True})