# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, request, jsonify, session
import json
from app.database import db, ExamSetting
from flask_babel import _

# تسمية Blueprint بشكل مستقل لمنع التضارب
exams_conditions_bp = Blueprint('exams_conditions', __name__)


@exams_conditions_bp.route('/exams/api/unlinked-teachers', methods=['GET'])
def unlinked_exam_teachers():
    """أساتذة الحراسة الذين لا يقابلهم حساب أستاذ، فلن يروا حراساتهم في البوابة."""
    from app.database import ExamTeacher
    from app.names import unlinked_names
    tenant_id = session.get('tenant_id')
    names = [t.name for t in ExamTeacher.query.filter_by(tenant_id=tenant_id).order_by(ExamTeacher.name).all()]
    return jsonify({'unlinked': unlinked_names(tenant_id, names)})

@exams_conditions_bp.route('/exams/api/settings', methods=['GET'])
def get_settings():
    """جلب كل إعدادات وقيود البرنامج المحفوظة (للإمتحانات)"""
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({"error": _("غير مصرح")}), 403

    setting = ExamSetting.query.filter_by(key='main_settings', tenant_id=tenant_id).first()
    
    if setting and setting.value:
        return jsonify(json.loads(setting.value))
    return jsonify({})

@exams_conditions_bp.route('/exams/api/adjust-target-patterns', methods=['POST'])
def adjust_target_patterns():
    """زر «تحديث الأنماط»: يعيد جدول الأنماط المستهدفة بعد مطابقته مجموع الحراسات،
    بالتصحيح نفسه الذي يجريه التوليد بعد التخفيف. تُرسَل الأنماط التي وضعها المستخدم بنفسه
    (لا المعدَّلة)، فإلغاء التخفيف يعيدها كما كانت. لا يحفظ شيئاً."""
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({"error": _("غير مصرح")}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': _('بيانات غير صالحة')}), 400
    from app.services.exams_algorithms import rebalance_target_patterns
    try:
        total_large, total_other = int(data.get('totalLarge')), int(data.get('totalOther'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': _('بيانات غير صالحة')}), 400
    keys = ('customTargetPatterns', 'professorTargets', 'professorReductions', 'maxShifts',
            'maxLargeHallShifts', 'largeHallWeight', 'otherHallWeight')
    settings = {k: data.get(k) for k in keys if data.get(k) is not None}
    settings['enableCustomTargets'] = True
    professors = [str(p) for p in data.get('professors') or []]
    patterns, matches = rebalance_target_patterns(settings, professors, total_large, total_other)
    return jsonify({'success': True, 'patterns': patterns, 'matches': matches})


@exams_conditions_bp.route('/exams/api/settings', methods=['POST'])
def save_settings():
    """حفظ إعدادات وقيود البرنامج (للإمتحانات)"""
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({"error": _("غير مصرح")}), 403

    settings_data = request.get_json(silent=True)
    if not isinstance(settings_data, dict):
        return jsonify({'success': False, 'message': _('بيانات غير صالحة')}), 400
    value_str = json.dumps(settings_data)
    
    setting = ExamSetting.query.filter_by(key='main_settings', tenant_id=tenant_id).first()
    
    if setting:
        setting.value = value_str
    else:
        new_setting = ExamSetting(key='main_settings', value=value_str, tenant_id=tenant_id)
        db.session.add(new_setting)
        
    db.session.commit()
    return jsonify({'success': True, 'message': _('تم حفظ القيود والشروط بنجاح.')})