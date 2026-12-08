# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""مسارات السنة الجامعية والسداسي والأرشيف (لرئيس القسم فقط)."""
import io
import re

from flask import Blueprint, jsonify, request, send_file, session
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
    return jsonify({"success": False, "error": _("حدث خطأ: {error}").format(error=str(e))}), 500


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
