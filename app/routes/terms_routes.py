# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""مسارات السنة الجامعية والسداسي والأرشيف (لرئيس القسم فقط)."""
import io
import json
import re

from flask import Blueprint, jsonify, request, send_file, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
from flask_babel import _

from app.database import db, Tenant
from app import terms
from app.terms import TermError

terms_bp = Blueprint('terms', __name__)


def _guard(program):
    """رئيس القسم فقط، والبرنامج مفعّل لقسمه."""
    if session.get('role') != 'tenant_admin':
        return jsonify({"success": False, "error": _("غير مصرح")}), 403
    if program not in terms.PROGRAMS:
        return jsonify({"success": False, "error": _("برنامج غير معروف.")}), 404
    tenant = Tenant.query.get(session.get('tenant_id'))
    enabled = tenant.has_teaching if program == 'teaching' else tenant.has_exams
    if not enabled:
        return jsonify({"success": False, "error": _("هذا النظام غير مفعل لقسمك حالياً. يرجى التواصل مع الإدارة المركزية لتفعيله.")}), 403
    return None


def _fail(e):
    db.session.rollback()
    if isinstance(e, TermError):
        return jsonify({"success": False, "error": str(e), "code": e.code}), 400
    return jsonify({"success": False, "error": _("حدث خطأ: {error}").format(error=public_error(e))}), 500


def _state(tid, program):
    current = terms.get_current(tid, program)
    return {
        "success": True,
        "program": program,
        "current": current,
        "label": terms.label(program, current['year'], current['term']) if current else None,
        "archives": terms.list_archives(tid, program),
    }


@terms_bp.route('/api/terms/<program>', methods=['GET'])
def get_terms(program):
    denied = _guard(program)
    if denied:
        return denied
    return jsonify(_state(session['tenant_id'], program))


@terms_bp.route('/api/terms/<program>/label', methods=['POST'])
def set_label(program):
    """تسمية فضاء العمل الحالي (أول مرة، أو لتصحيح تسمية خاطئة)."""
    denied = _guard(program)
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    try:
        terms.set_current(session['tenant_id'], program, data.get('year'), data.get('term'))
        db.session.commit()
    except Exception as e:
        return _fail(e)
    return jsonify({**_state(session['tenant_id'], program), "message": _("تم حفظ السنة والسداسي.")})


@terms_bp.route('/api/terms/<program>/archive', methods=['POST'])
def archive_now(program):
    denied = _guard(program)
    if denied:
        return denied
    try:
        terms.archive_current(session['tenant_id'], program, kind='manual')
        db.session.commit()
    except Exception as e:
        return _fail(e)
    return jsonify({**_state(session['tenant_id'], program), "message": _("✅ حُفظت نسخة من فضاء العمل في الأرشيف.")})


@terms_bp.route('/api/terms/<program>/start', methods=['POST'])
def start_new(program):
    denied = _guard(program)
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    try:
        notes = terms.start_new_term(session['tenant_id'], program, data.get('year'), data.get('term'),
                                     data.get('options') or {})
        db.session.commit()
    except Exception as e:
        return _fail(e)
    return jsonify({**_state(session['tenant_id'], program), "notes": notes,
                    "message": _("✅ بدأ السداسي الجديد.")})


@terms_bp.route('/api/terms/<program>/archives/<int:archive_id>/download', methods=['GET'])
def download_archive(program, archive_id):
    denied = _guard(program)
    if denied:
        return denied
    try:
        a = terms.get_archive(session['tenant_id'], program, archive_id)
    except TermError as e:
        return _fail(e)
    safe = re.sub(r'[^0-9A-Za-z_-]+', '_', f"UniPlan_{program}_{a.year}_{a.term}_{a.id}")
    return send_file(io.BytesIO(a.data.encode('utf-8')), mimetype='application/json',
                     as_attachment=True, download_name=f"{safe}.json")


@terms_bp.route('/api/terms/<program>/archives/<int:archive_id>/restore', methods=['POST'])
def restore_archive(program, archive_id):
    denied = _guard(program)
    if denied:
        return denied
    try:
        terms.restore_archive(session['tenant_id'], program, archive_id)
        db.session.commit()
    except Exception as e:
        return _fail(e)
    return jsonify({**_state(session['tenant_id'], program),
                    "message": _("✅ استُعيدت النسخة المؤرشفة، وحُفظ فضاء العمل السابق في الأرشيف.")})


@terms_bp.route('/api/terms/<program>/archives/<int:archive_id>', methods=['DELETE'])
def delete_archive(program, archive_id):
    denied = _guard(program)
    if denied:
        return denied
    try:
        terms.delete_archive(session['tenant_id'], program, archive_id)
        db.session.commit()
    except Exception as e:
        return _fail(e)
    return jsonify({**_state(session['tenant_id'], program), "message": _("تم حذف النسخة المؤرشفة نهائياً.")})


def current_term_label(program):
    """لعرض السداسي الحالي في القوالب (بوابة رئيس القسم)."""
    tid = session.get('tenant_id')
    if not tid:
        return None
    current = terms.get_current(tid, program)
    return terms.label(program, current['year'], current['term']) if current else None


# ==========================================
# عرض سداسٍ مؤرشف وتصديره دون استعادته
# ==========================================
def _export_view(program, kind):
    """دالة التصدير الأصلية في كل برنامج (تُستدعى كما هي، بعد توجيهها إلى بيانات الأرشيف)."""
    if program == 'teaching':
        from app.routes import export as ex
        return {'levels': ex.export_all_levels_word, 'professors': ex.export_all_professors_word,
                'free_rooms': ex.export_free_rooms, 'rooms': ex.export_rooms_schedule_excel}.get(kind)
    if program == 'exams':
        from app.routes.exams_routes import exams_export as ex
        return {'exams': ex.export_exams_word, 'simplified': ex.export_exams_simplified_word,
                'profs': ex.export_profs_word,
                'profs_anonymous': ex.export_profs_anonymous_word, 'excel': ex.export_final_excel}.get(kind)
    from app.routes import resit_exams_routes as rx
    return {'levels': lambda: rx.download_doc('levels'), 'teachers': lambda: rx.download_doc('teachers'),
            'excel': rx.export_excel}.get(kind)


@terms_bp.route('/terms/<program>/archives/<int:archive_id>/view', methods=['GET'])
def view_archive(program, archive_id):
    from flask import render_template
    denied = _guard(program)
    if denied:
        return denied
    try:
        a = terms.get_archive(session['tenant_id'], program, archive_id)
    except TermError as e:
        return _fail(e)
    data = json.loads(a.data)
    return render_template('terms_archive_view.html', program=program, archive=terms.archive_meta(a),
                           sched=terms.archive_schedule(program, data),
                           exam_source=(terms.exams_archive_source(data) if program == 'exams'
                                        else terms.teaching_archive_source(data) if program == 'teaching' else None))


@terms_bp.route('/api/terms/<program>/archives/<int:archive_id>/export/<kind>', methods=['GET'])
def export_archive(program, archive_id, kind):
    from flask import g
    denied = _guard(program)
    if denied:
        return denied
    view = _export_view(program, kind)
    if view is None:
        return jsonify({"success": False, "error": _("نوع تصدير غير معروف.")}), 404
    try:
        a = terms.get_archive(session['tenant_id'], program, archive_id)
    except TermError as e:
        return _fail(e)
    data = json.loads(a.data)
    sched = terms.archive_schedule(program, data)
    if not sched:
        return jsonify({"success": False, "error": _("لا يوجد جدول في هذا السداسي المؤرشف.")}), 404

    if program == 'teaching':
        grid = {'professors': sched['prof_schedules'], 'free_rooms': sched['free_rooms']}.get(kind, sched['schedule'])
        key = {'professors': 'prof_schedules', 'free_rooms': 'free_rooms'}.get(kind, 'schedule')
        g.teaching_export_payload = {'schedule': grid, key: grid, 'days': sched['days'], 'slots': sched['slots'],
                                     'lang': request.args.get('lang', 'ar')}
    elif program == 'exams':
        g.exam_export_source = data
        g.exam_export_schedule = sched
    else:
        g.resit_export_db = data

    response = view()
    if getattr(response, 'status_code', 200) == 200 and getattr(response, 'mimetype', '') != 'application/json':
        ext = 'xlsx' if 'spreadsheet' in (response.mimetype or '') else 'docx'
        name = re.sub(r'[^0-9A-Za-z_-]+', '_', f"UniPlan_{program}_{kind}_{a.year}_{a.term}")
        response.headers['Content-Disposition'] = f'attachment; filename="{name}.{ext}"'
    return response
