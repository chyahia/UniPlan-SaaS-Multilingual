# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, request, jsonify, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
import json
from app.database import db, ExamTeacher, ExamRoom, ExamLevel, ExamSubject, ExamSetting
from flask_babel import _


def _exam_setting(tenant_id, key):
    s = ExamSetting.query.filter_by(key=key, tenant_id=tenant_id).first()
    try:
        return s, (json.loads(s.value) if s and s.value else None)
    except (ValueError, TypeError):
        return s, None


def _requested_name():
    """الاسم الجديد من الطلب بعد التنظيف، أو '' إن غاب."""
    return str((request.get_json(silent=True) or {}).get('name') or '').strip()


def _rename_in_pairs(pairs, old, new):
    return [[new if x == old else x for x in p] if isinstance(p, list) else p for p in pairs]


def rename_professor_refs(tenant_id, old, new):
    """قيود المرحلة 5 تحفظ الأساتذة بأسمائهم، فننقلها إلى الاسم الجديد."""
    setting, st = _exam_setting(tenant_id, 'main_settings')
    if not isinstance(st, dict):
        return
    for key in ('dutyPatterns', 'unavailableDays', 'professorTargets', 'professorReductions'):
        d = st.get(key)
        if isinstance(d, dict) and old in d:
            d[new] = d.pop(old)
    for key in ('professorPartnerships', 'exclusiveProfessors'):
        if isinstance(st.get(key), list):
            st[key] = _rename_in_pairs(st[key], old, new)
    for key in ('noFirstSlotFirstDay', 'noLastSlotLastDay', 'noFirstSlotFirstDaySubject', 'noLastSlotLastDaySubject'):
        if isinstance(st.get(key), list):
            st[key] = [new if p == old else p for p in st[key]]
    setting.value = json.dumps(st)


def rename_level_refs(tenant_id, old, new):
    """أيام الامتحانات ومجموعات العزل تحفظ المستويات بأسمائها."""
    setting, sched = _exam_setting(tenant_id, 'exam_schedule')
    if isinstance(sched, dict):
        for slots in sched.values():
            for slot in slots if isinstance(slots, list) else []:
                for key in ('primary_levels', 'reserve_levels'):
                    if isinstance(slot, dict) and isinstance(slot.get(key), list):
                        slot[key] = [new if l == old else l for l in slot[key]]
        setting.value = json.dumps(sched)
    setting, st = _exam_setting(tenant_id, 'main_settings')
    if isinstance(st, dict) and isinstance(st.get('isolation_groups'), dict):
        st['isolation_groups'] = {g: [new if l == old else l for l in lv] if isinstance(lv, list) else lv
                                  for g, lv in st['isolation_groups'].items()}
        setting.value = json.dumps(st)

def purge_professor_refs(tenant_id, name):
    """أستاذ محذوف يُزال من قيود المرحلة 5: لو بقي في «اشتراك الأساتذة» لظهر خطأ صارم لا يُحل
    (شريكه يحرس وهو لا يحرس أبداً)."""
    setting, st = _exam_setting(tenant_id, 'main_settings')
    if not isinstance(st, dict):
        return
    for key in ('dutyPatterns', 'unavailableDays', 'professorTargets', 'professorReductions'):
        if isinstance(st.get(key), dict):
            st[key].pop(name, None)
    for key in ('professorPartnerships', 'exclusiveProfessors'):
        if isinstance(st.get(key), list):
            st[key] = [p for p in st[key] if not (isinstance(p, list) and name in p)]
    for key in ('noFirstSlotFirstDay', 'noLastSlotLastDay', 'noFirstSlotFirstDaySubject', 'noLastSlotLastDaySubject'):
        if isinstance(st.get(key), list):
            st[key] = [p for p in st[key] if p != name]
    setting.value = json.dumps(st)


def purge_level_refs(tenant_id, name):
    """مستوى محذوف يُزال من أيام الامتحانات ومجموعات العزل."""
    setting, sched = _exam_setting(tenant_id, 'exam_schedule')
    if isinstance(sched, dict):
        for slots in sched.values():
            for slot in slots if isinstance(slots, list) else []:
                for key in ('primary_levels', 'reserve_levels'):
                    if isinstance(slot, dict) and isinstance(slot.get(key), list):
                        slot[key] = [l for l in slot[key] if l != name]
        setting.value = json.dumps(sched)
    setting, st = _exam_setting(tenant_id, 'main_settings')
    if isinstance(st, dict) and isinstance(st.get('isolation_groups'), dict):
        st['isolation_groups'] = {g: [l for l in lv if l != name] if isinstance(lv, list) else lv
                                  for g, lv in st['isolation_groups'].items()}
        setting.value = json.dumps(st)


exams_manage_data_bp = Blueprint('exams_manage_data', __name__)

# ==========================================
# 🗑️ دوال الحذف (Delete) - مع التنظيف الشامل المعزول
# ==========================================
@exams_manage_data_bp.route('/exams/api/delete-<entity>/<int:id>', methods=['DELETE'])
def delete_entity(entity, id):
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({"error": _("غير مصرح")}), 403

    # خريطة تربط الكيان بالكائن الصحيح في قاعدة البيانات
    allowed_entities = {
        'professor': ExamTeacher,
        'hall': ExamRoom,
        'level': ExamLevel,
        'subject': ExamSubject
    }
    
    if entity not in allowed_entities:
        return jsonify({'success': False, 'message': _('كيان غير صالح')})

    ModelClass = allowed_entities[entity]
    item = ModelClass.query.filter_by(id=id, tenant_id=tenant_id).first()
    
    if item:
        try:
            # ✨ التعديل: تنظيف العلاقات (Many-to-Many) قبل الحذف لتفادي أخطاء الربط
            if entity == 'professor' and hasattr(item, 'subjects'):
                item.subjects = []
            if entity == 'professor':
                purge_professor_refs(tenant_id, item.name)
            
            if entity == 'level':
                purge_level_refs(tenant_id, item.name)
                if hasattr(item, 'rooms'): item.rooms = []
                if hasattr(item, 'subjects'): item.subjects = [] # فك ارتباط المواد بهذا المستوى
                
            if entity == 'subject':
                if hasattr(item, 'levels'): item.levels = [] # فك ارتباط المادة بمستوياتها المتعددة
                # إزالة إسناد هذه المادة من جميع الأساتذة الذين يدرسونها
                teachers = ExamTeacher.query.filter_by(tenant_id=tenant_id).all()
                for t in teachers:
                    if item in t.subjects:
                        t.subjects.remove(item)

            db.session.delete(item)
            db.session.commit()
            return jsonify({'success': True})
        except Exception as e:
            db.session.rollback()
            return jsonify({'success': False, 'message': public_error(e)})
            
    return jsonify({'success': False, 'message': _('العنصر غير موجود')})

# ==========================================
# ✏️ دوال التعديل (Edit)
# ==========================================
@exams_manage_data_bp.route('/exams/api/edit-professor/<int:id>', methods=['PUT'])
def edit_professor(id):
    tenant_id = session.get('tenant_id')
    name = _requested_name()
    if not name:
        return jsonify({'success': False, 'message': _('الاسم مطلوب')}), 400
    
    item = ExamTeacher.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not item: return jsonify({'success': False})
    
    duplicate = ExamTeacher.query.filter_by(name=name, tenant_id=tenant_id).first()
    if duplicate and duplicate.id != id:
        return jsonify({'success': False, 'message': _('هذا الأستاذ موجود مسبقاً')})
        
    if name and name != item.name:
        rename_professor_refs(tenant_id, item.name, name)
    item.name = name
    db.session.commit()
    return jsonify({'success': True})

@exams_manage_data_bp.route('/exams/api/edit-hall/<int:id>', methods=['PUT'])
def edit_hall(id):
    tenant_id = session.get('tenant_id')
    name = _requested_name()
    if not name:
        return jsonify({'success': False, 'message': _('الاسم مطلوب')}), 400
    hall_type = (request.get_json(silent=True) or {}).get('type')
    if hall_type not in ('صغيرة', 'متوسطة', 'كبيرة'):
        return jsonify({'success': False, 'message': _('نوع القاعة غير صالح! يجب أن يكون: صغيرة أو متوسطة أو كبيرة')}), 400
    
    item = ExamRoom.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not item: return jsonify({'success': False})
    
    # منع التكرار (منع تسمية قاعتين بنفس الاسم في نفس القسم)
    duplicate = ExamRoom.query.filter_by(name=name, tenant_id=tenant_id).first()
    if duplicate and duplicate.id != id:
        return jsonify({'success': False, 'message': _('هذه القاعة موجودة مسبقاً')})
        
    item.name = name
    item.type = hall_type
    db.session.commit()
    return jsonify({'success': True})

@exams_manage_data_bp.route('/exams/api/edit-level/<int:id>', methods=['PUT'])
def edit_level(id):
    tenant_id = session.get('tenant_id')
    name = _requested_name()
    if not name:
        return jsonify({'success': False, 'message': _('الاسم مطلوب')}), 400
    
    item = ExamLevel.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not item: return jsonify({'success': False})
    
    duplicate = ExamLevel.query.filter_by(name=name, tenant_id=tenant_id).first()
    if duplicate and duplicate.id != id:
        return jsonify({'success': False, 'message': _('هذا المستوى موجود مسبقاً')})
        
    if name and name != item.name:
        rename_level_refs(tenant_id, item.name, name)
    item.name = name
    db.session.commit()
    return jsonify({'success': True})

@exams_manage_data_bp.route('/exams/api/edit-subject/<int:id>', methods=['PUT'])
def edit_subject(id):
    tenant_id = session.get('tenant_id')
    name = _requested_name()
    if not name:
        return jsonify({'success': False, 'message': _('الاسم مطلوب')}), 400
    
    item = ExamSubject.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not item: return jsonify({'success': False})
    
    duplicate = ExamSubject.query.filter_by(name=name, tenant_id=tenant_id).first()
    if duplicate and duplicate.id != id:
        return jsonify({'success': False, 'message': _('هذه المادة موجودة مسبقاً')})
        
    item.name = name
    db.session.commit()
    return jsonify({'success': True})