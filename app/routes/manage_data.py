# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, jsonify, request, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
import json
from app.database import db, Teacher, Room, Level, Course, CourseNature, User, TeacherRequest, Setting
from flask_babel import _  # ✨ استيراد دالة الترجمة


def _load_setting(tenant_id, key):
    s = Setting.query.filter_by(key=key, tenant_id=tenant_id).first()
    try:
        return s, (json.loads(s.value) if s and s.value else None)
    except (ValueError, TypeError):
        return s, None


def purge_teacher_refs(tenant_id, teacher_id):
    """تنظيف كل ما يشير إلى أستاذ قبل حذفه.

    قاعدة SQLite لا تطبق قيود المفاتيح الأجنبية، وقد تعيد استعمال رقم الأستاذ المحذوف
    لأستاذ جديد؛ فلو بقيت هذه المراجع لورث الأستاذ الجديد مواد المحذوف وحساب دخوله وقيوده.
    """
    Course.query.filter_by(teacher_id=teacher_id, tenant_id=tenant_id).update({'teacher_id': None}, synchronize_session=False)
    User.query.filter_by(teacher_id=teacher_id, tenant_id=tenant_id, role='teacher').delete(synchronize_session=False)
    TeacherRequest.query.filter_by(teacher_id=teacher_id, tenant_id=tenant_id).delete(synchronize_session=False)

    setting, cond = _load_setting(tenant_id, 'schedule_conditions')
    if isinstance(cond, dict):
        tid = str(teacher_id)
        for key in ('teacher_rules', 'special_teachers'):
            if isinstance(cond.get(key), dict):
                cond[key].pop(tid, None)
        pairs = cond.get('pairs')
        if isinstance(pairs, dict):
            for kind in ('share', 'noshare'):
                if isinstance(pairs.get(kind), list):
                    pairs[kind] = [p for p in pairs[kind] if tid not in [str(x) for x in p]]
        opt = cond.get('optimization')
        if isinstance(opt, dict) and isinstance(opt.get('teachers'), list):
            opt['teachers'] = [x for x in opt['teachers'] if str(x) != tid]
        if isinstance(cond.get('domino_teachers'), list):
            cond['domino_teachers'] = [x for x in cond['domino_teachers'] if str(x) != tid]
        setting.value = json.dumps(cond)


def rename_level_refs(tenant_id, old, new):
    """القيود والهيكل يحفظان المستويات بأسمائها، فننقلها إلى الاسم الجديد."""
    setting, cond = _load_setting(tenant_id, 'schedule_conditions')
    if isinstance(cond, dict):
        for key in ('identifiers', 'level_amphis', 'level_small_rooms', 'level_exclusive_rooms'):
            d = cond.get(key)
            if isinstance(d, dict) and old in d:
                d[new] = d.pop(old)
        setting.value = json.dumps(cond)

    setting, struct = _load_setting(tenant_id, 'schedule_structure')
    if isinstance(struct, list):
        for day in struct:
            for slot in (day or {}).get('slots', []) or []:
                for c in (slot or {}).get('constraints', []) or []:
                    if isinstance(c, dict) and isinstance(c.get('levels'), list):
                        c['levels'] = [new if l == old else l for l in c['levels']]
        setting.value = json.dumps(struct)

def _structure_halls(tenant_id, fn):
    """يطبّق fn على قائمة «القاعات المحددة» في كل قيد من قيود هيكل الجدول."""
    setting, struct = _load_setting(tenant_id, 'schedule_structure')
    if isinstance(struct, list):
        for day in struct:
            for slot in (day or {}).get('slots', []) or []:
                for c in (slot or {}).get('constraints', []) or []:
                    if isinstance(c, dict) and isinstance(c.get('specific_halls'), list):
                        c['specific_halls'] = fn(c['specific_halls'])
        setting.value = json.dumps(struct)


def rename_room_refs(tenant_id, old, new):
    """الهيكل وقيد توالي المدرجات يحفظان القاعة باسمها."""
    if not old or old == new:
        return
    _structure_halls(tenant_id, lambda halls: [new if h == old else h for h in halls])
    setting, cond = _load_setting(tenant_id, 'schedule_conditions')
    if isinstance(cond, dict) and isinstance(cond.get('global'), dict) and cond['global'].get('consecutive_hall_ban') == old:
        cond['global']['consecutive_hall_ban'] = new
        setting.value = json.dumps(cond)


def purge_room_refs(tenant_id, room_id, room_name):
    """قاعة محذوفة لا تبقى مدرجاً ثابتاً ولا قاعة أعمال موجهة ولا قاعة محددة في الهيكل
    (وإلا ورثتها قاعة جديدة يُعاد لها الرقم نفسه)."""
    rid = str(room_id)
    setting, cond = _load_setting(tenant_id, 'schedule_conditions')
    if isinstance(cond, dict):
        if isinstance(cond.get('level_amphis'), dict):
            cond['level_amphis'] = {l: v for l, v in cond['level_amphis'].items() if str(v) != rid}
        if isinstance(cond.get('level_small_rooms'), dict):
            small = {}
            for l, v in cond['level_small_rooms'].items():
                v = [x for x in (v if isinstance(v, list) else [v]) if str(x) != rid]
                if v: small[l] = v
            cond['level_small_rooms'] = small
        if isinstance(cond.get('global'), dict) and cond['global'].get('consecutive_hall_ban') == room_name:
            cond['global']['consecutive_hall_ban'] = 'none'
        setting.value = json.dumps(cond)
    _structure_halls(tenant_id, lambda halls: [h for h in halls if h != room_name])


def purge_level_refs(tenant_id, name):
    """مستوى محذوف يُزال من القيود ومن هيكل الجدول (وإلا ورثها مستوى جديد بالاسم نفسه)."""
    setting, cond = _load_setting(tenant_id, 'schedule_conditions')
    if isinstance(cond, dict):
        for key in ('identifiers', 'level_amphis', 'level_small_rooms', 'level_exclusive_rooms'):
            if isinstance(cond.get(key), dict):
                cond[key].pop(name, None)
        setting.value = json.dumps(cond)
    setting, struct = _load_setting(tenant_id, 'schedule_structure')
    if isinstance(struct, list):
        for day in struct:
            for slot in (day or {}).get('slots', []) or []:
                if isinstance(slot, dict) and isinstance(slot.get('constraints'), list):
                    for c in slot['constraints']:
                        if isinstance(c, dict) and isinstance(c.get('levels'), list):
                            c['levels'] = [l for l in c['levels'] if l != name]
                    slot['constraints'] = [c for c in slot['constraints']
                                           if not (isinstance(c, dict) and c.get('levels') == [])]
        setting.value = json.dumps(struct)


def purge_course_refs(tenant_id, course_id):
    """مادة محذوفة تُزال من رغبات الأساتذة (وإلا ورثتها مادة جديدة يُعاد لها الرقم نفسه)."""
    cid = str(course_id)
    for req in TeacherRequest.query.filter_by(tenant_id=tenant_id).all():
        try:
            courses = json.loads(req.requested_courses) if req.requested_courses else []
        except ValueError:
            continue
        kept = [c for c in courses if str(c) != cid]
        if len(kept) != len(courses):
            req.requested_courses = json.dumps(kept)


manage_data_bp = Blueprint('manage_data', __name__)

def adjust_course_name_by_nature(name, nature, nature_dict):
    """دالة ديناميكية لتحديث القوسين في نهاية اسم المادة بناءً على طبيعتها من قاعدة البيانات"""
    if not nature or not name: return name
    
    # تنظيف الاسم من أي رمز بيداغوجي مسجل مسبقاً (ديناميكياً)
    clean_name = name
    for symbol in nature_dict.values():
        clean_name = clean_name.replace(f" {symbol}", "").replace(symbol, "").strip()
    
    # إضافة الرمز الجديد
    new_symbol = nature_dict.get(nature, "")
    if new_symbol:
        return f"{clean_name} {new_symbol}"
    return clean_name

# ====== مسارات الحذف (معزولة بـ tenant_id) ======

@manage_data_bp.route('/api/teachers/<int:id>', methods=['DELETE'])
def delete_teacher(id):
    tenant_id = session.get('tenant_id')
    teacher = Teacher.query.filter_by(id=id, tenant_id=tenant_id).first()
    if teacher:
        purge_teacher_refs(tenant_id, teacher.id)
        db.session.delete(teacher)
        db.session.commit()
    return jsonify({"success": True})

@manage_data_bp.route('/api/rooms/<int:id>', methods=['DELETE'])
def delete_room(id):
    tenant_id = session.get('tenant_id')
    room = Room.query.filter_by(id=id, tenant_id=tenant_id).first()
    if room:
        purge_room_refs(tenant_id, room.id, room.name)
        db.session.delete(room)
        db.session.commit()
    return jsonify({"success": True})

@manage_data_bp.route('/api/levels/<string:name>', methods=['DELETE'])
def delete_level(name):
    tenant_id = session.get('tenant_id')
    level = Level.query.filter_by(name=name, tenant_id=tenant_id).first()
    if level:
        purge_level_refs(tenant_id, level.name)
        db.session.delete(level)
        db.session.commit()
    return jsonify({"success": True})

@manage_data_bp.route('/api/courses/<int:id>', methods=['DELETE'])
def delete_course(id):
    tenant_id = session.get('tenant_id')
    course = Course.query.filter_by(id=id, tenant_id=tenant_id).first()
    if course:
        purge_course_refs(tenant_id, course.id)
        db.session.delete(course)
        db.session.commit()
    return jsonify({"success": True})

# ====== مسارات التعديل (معزولة بـ tenant_id) ======

@manage_data_bp.route('/api/rooms/rename/<int:id>', methods=['POST'])
def rename_room(id):
    tenant_id = session.get('tenant_id')
    new_name = (request.get_json(silent=True) or {}).get('name')
    if not new_name or not str(new_name).strip():
        return jsonify({"success": False, "error": _("الاسم مطلوب")}), 400 # ✨ ترجمة
        
    new_name = str(new_name).strip()
    room = Room.query.filter_by(id=id, tenant_id=tenant_id).first()
    if room:
        dup = Room.query.filter_by(name=new_name, tenant_id=tenant_id).first()
        if dup and dup.id != room.id:
            return jsonify({"success": False, "error": _("هذه القاعة موجودة مسبقاً")}), 400
        rename_room_refs(tenant_id, room.name, new_name)
        room.name = new_name
        db.session.commit()
        return jsonify({"success": True})
    return jsonify({"success": False, "error": _("القاعة غير موجودة")}), 404 # ✨ ترجمة

@manage_data_bp.route('/api/courses/bulk-nature', methods=['POST'])
def update_course_nature_bulk():
    tenant_id = session.get('tenant_id')
    course_ids = request.json.get('course_ids', [])
    new_nature = request.json.get('course_nature')
    
    if not course_ids or not new_nature:
        return jsonify({"success": False, "error": _("بيانات غير مكتملة")}), 400 # ✨ ترجمة

    # جلب رموز الطبيعة الخاصة بهذا القسم فقط
    natures = CourseNature.query.filter_by(tenant_id=tenant_id).all()
    nature_dict = {n.name: n.symbol for n in natures}

    courses = Course.query.filter(Course.id.in_(course_ids), Course.tenant_id == tenant_id).all()
    for crs in courses:
        updated_name = adjust_course_name_by_nature(crs.name, new_nature, nature_dict)
        crs.name = updated_name
        crs.course_nature = new_nature
        
    db.session.commit()
    # ✨ ترجمة مع ضبط المتغير
    return jsonify({"success": True, "message": _("تم تعديل طبيعة {count} مواد بنجاح!").format(count=len(courses))})

@manage_data_bp.route('/api/courses/bulk-properties', methods=['POST'])
def update_course_properties_bulk():
    tenant_id = session.get('tenant_id')
    data = request.json
    course_ids = data.get('course_ids', [])
    new_division = data.get('division')
    new_specialization = data.get('specialization')
    new_nature = data.get('course_nature')

    if not course_ids:
        return jsonify({"success": False, "error": _("لم يتم تحديد أي مواد")}), 400 # ✨ ترجمة
        
    try:
        courses = Course.query.filter(Course.id.in_(course_ids), Course.tenant_id == tenant_id).all()
        
        # إذا تم طلب تغيير طبيعة المادة، نجلب القاموس أولاً لتحديث الاسم
        if new_nature is not None:
            natures = CourseNature.query.filter_by(tenant_id=tenant_id).all()
            nature_dict = {n.name: n.symbol for n in natures}
            
            for crs in courses:
                updated_name = adjust_course_name_by_nature(crs.name, new_nature, nature_dict)
                crs.name = updated_name
                crs.course_nature = new_nature
                
        # تحديث الشعبة والتخصص إن وجدا
        for crs in courses:
            if new_division is not None:
                crs.division = new_division
            if new_specialization is not None:
                crs.specialization = new_specialization
                
        db.session.commit()
        # ✨ ترجمة مع ضبط المتغير
        return jsonify({"success": True, "message": _("تم تعديل {count} مواد بنجاح!").format(count=len(courses))})
        
    except Exception as e:
        db.session.rollback()
        # ✨ تغليف رسالة الخطأ لتتوافق مع الترجمة
        return jsonify({"success": False, "error": _("حدث خطأ: {error}").format(error=public_error(e))}), 500
    
# ==============================================================
# ✏️ مسارات التعديل المباشر (PUT) الفردية (معزولة بـ tenant_id)
# ==============================================================

@manage_data_bp.route('/api/teachers/<int:id>', methods=['PUT'])
def edit_teacher(id):
    tenant_id = session.get('tenant_id')
    data = request.get_json()
    new_name = data.get('name')
    
    teacher = Teacher.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not teacher:
        return jsonify({"success": False, "error": _("الأستاذ غير موجود")}), 404 # ✨ ترجمة
        
    if new_name:
        new_name = new_name.strip()
        dup = Teacher.query.filter_by(name=new_name, tenant_id=tenant_id).first()
        if dup and dup.id != teacher.id:
            return jsonify({"success": False, "error": _("هذا الأستاذ موجود مسبقاً")}), 400
        teacher.name = new_name
        db.session.commit()
        return jsonify({"success": True})
    return jsonify({"success": False, "error": _("الاسم مطلوب")}), 400 # ✨ ترجمة

@manage_data_bp.route('/api/rooms/<int:id>', methods=['PUT'])
def edit_room(id):
    tenant_id = session.get('tenant_id')
    data = request.get_json()
    new_name = data.get('name')
    new_type = data.get('type')
    
    room = Room.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not room:
        return jsonify({"success": False, "error": _("القاعة غير موجودة")}), 404 # ✨ ترجمة
        
    if new_name:
        new_name = new_name.strip()
        dup = Room.query.filter_by(name=new_name, tenant_id=tenant_id).first()
        if dup and dup.id != room.id:
            return jsonify({"success": False, "error": _("هذه القاعة موجودة مسبقاً")}), 400
        rename_room_refs(tenant_id, room.name, new_name)
        room.name = new_name
        if new_type:
            room.type = new_type.strip()
        db.session.commit()
        return jsonify({"success": True})
    return jsonify({"success": False, "error": _("الاسم مطلوب")}), 400 # ✨ ترجمة

@manage_data_bp.route('/api/levels/<string:name>', methods=['PUT'])
def edit_level(name):
    tenant_id = session.get('tenant_id')
    data = request.get_json()
    new_name = data.get('name')
    
    level = Level.query.filter_by(name=name, tenant_id=tenant_id).first()
    if not level:
        return jsonify({"success": False, "error": _("المستوى غير موجود")}), 404 # ✨ ترجمة
        
    if new_name:
        new_name = new_name.strip()
        if new_name != level.name:
            dup = Level.query.filter_by(name=new_name, tenant_id=tenant_id).first()
            if dup:
                return jsonify({"success": False, "error": _("هذا المستوى موجود مسبقاً")}), 400
            rename_level_refs(tenant_id, level.name, new_name)
            level.name = new_name
        db.session.commit()
        return jsonify({"success": True})
    return jsonify({"success": False, "error": _("الاسم مطلوب")}), 400 # ✨ ترجمة

@manage_data_bp.route('/api/courses/<int:id>', methods=['PUT'])
def edit_course(id):
    tenant_id = session.get('tenant_id')
    data = request.get_json()
    
    course = Course.query.filter_by(id=id, tenant_id=tenant_id).first()
    if not course:
        return jsonify({"success": False, "error": _("المادة غير موجودة")}), 404 # ✨ ترجمة
        
    try:
        if 'name' in data and data['name']: 
            course.name = data['name'].strip()
        if 'room_type' in data: 
            course.room_type = data['room_type']
        if 'division' in data: 
            course.division = data['division']
        if 'specialization' in data: 
            course.specialization = data['specialization']
        if 'course_nature' in data: 
            course.course_nature = data['course_nature']
        
        # تحديث المستويات المرتبطة بالمادة (Many-to-Many)
        if 'levels' in data and isinstance(data['levels'], list):
            level_names = data['levels']
            new_levels = Level.query.filter(Level.name.in_(level_names), Level.tenant_id == tenant_id).all()
            course.levels = new_levels
            
        db.session.commit()
        return jsonify({"success": True})
    except Exception as e:
        db.session.rollback()
        # ✨ تغليف رسالة الخطأ المتغيرة
        return jsonify({"success": False, "error": _("حدث خطأ: {error}").format(error=public_error(e))}), 500