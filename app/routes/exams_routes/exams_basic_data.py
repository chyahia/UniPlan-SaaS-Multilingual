# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, request, jsonify, session, render_template, redirect
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
from app.database import db, ExamTeacher, ExamRoom, ExamLevel, ExamSubject
from flask_babel import _

# تغيير اسم الـ Blueprint لمنع أي تضارب
exams_basic_data_bp = Blueprint('exams_basic_data', __name__)

# ==========================================
# 🌐 مسار عرض واجهة برنامج الامتحانات (HTML)
# ==========================================
@exams_basic_data_bp.route('/exams')
@exams_basic_data_bp.route('/exams/')
def index():
    # التأكد من تسجيل الدخول وحماية المسار (يسمح فقط لرئيس القسم)
    if 'user_id' not in session or session.get('role') in ['teacher', 'super_admin']:
        return redirect('/')
    return render_template('exams/exams_index.html')

# ==========================================
# 🔍 دوال جلب البيانات (Get Data) للمعاينة الفورية
# ==========================================

@exams_basic_data_bp.route('/exams/api/get-professors', methods=['GET'])
def get_professors():
    """جلب قائمة كل الأساتذة في القسم"""
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify([])
    
    professors = ExamTeacher.query.filter_by(tenant_id=tenant_id).order_by(ExamTeacher.name).all()
    return jsonify([{"id": p.id, "name": p.name} for p in professors])

@exams_basic_data_bp.route('/exams/api/get-halls', methods=['GET'])
def get_halls():
    """جلب قائمة كل القاعات في القسم"""
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify([])
    
    halls = ExamRoom.query.filter_by(tenant_id=tenant_id).order_by(ExamRoom.type, ExamRoom.name).all()
    return jsonify([{"id": r.id, "name": r.name, "type": r.type} for r in halls])

@exams_basic_data_bp.route('/exams/api/get-levels', methods=['GET'])
def get_levels():
    """جلب قائمة كل المستويات الدراسية في القسم"""
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify([])
    
    levels = ExamLevel.query.filter_by(tenant_id=tenant_id).order_by(ExamLevel.name).all()
    return jsonify([{"id": l.id, "name": l.name} for l in levels])

@exams_basic_data_bp.route('/exams/api/get-subjects', methods=['GET'])
def get_subjects():
    """جلب قائمة كل المواد مع دمج أسماء مستوياتها بذكاء"""
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify([])
    
    subjects = ExamSubject.query.filter_by(tenant_id=tenant_id).order_by(ExamSubject.name).all()
    
    data = []
    for s in subjects:
        # ✨ التعديل: جلب كل المستويات ودمجها بعلامة +
        level_names = " + ".join([l.name for l in s.levels]) if hasattr(s, 'levels') and s.levels else _("غير محدد")
        data.append({
            "id": s.id, 
            "name": s.name, 
            "level_name": level_names
        })
    return jsonify(data)

# ==========================================
# ➕ دوال الإضافة المتعددة (Bulk Add)
# ==========================================

@exams_basic_data_bp.route('/exams/api/add-professors', methods=['POST'])
def add_professors():
    """إضافة عدة أساتذة مرة واحدة مع فلترة المكرر في نفس القسم"""
    tenant_id = session.get('tenant_id')
    professors = request.json.get('professors', [])
    added, duplicates = 0, 0
    
    for prof_name in professors:
        prof_name = prof_name.strip()
        if prof_name:
            # التحقق الذكي من التكرار داخل القسم فقط
            exists = ExamTeacher.query.filter_by(name=prof_name, tenant_id=tenant_id).first()
            if not exists:
                db.session.add(ExamTeacher(name=prof_name, tenant_id=tenant_id))
                added += 1
            else:
                duplicates += 1
                
    db.session.commit()
    return jsonify({'success': True, 'added': added, 'duplicates': duplicates})

@exams_basic_data_bp.route('/exams/api/add-halls', methods=['POST'])
def add_halls():
    """إضافة عدة قاعات مرة واحدة مع نوعها"""
    tenant_id = session.get('tenant_id')
    data = request.json
    halls = data.get('halls', [])
    hall_type = data.get('type')
    added, duplicates = 0, 0
    
    for hall_name in halls:
        hall_name = hall_name.strip()
        if hall_name:
            exists = ExamRoom.query.filter_by(name=hall_name, tenant_id=tenant_id).first()
            if not exists:
                db.session.add(ExamRoom(name=hall_name, type=hall_type, tenant_id=tenant_id))
                added += 1
            else:
                duplicates += 1
                
    db.session.commit()
    return jsonify({'success': True, 'added': added, 'duplicates': duplicates})

@exams_basic_data_bp.route('/exams/api/add-levels', methods=['POST'])
def add_levels():
    """إضافة عدة مستويات دراسية مرة واحدة"""
    tenant_id = session.get('tenant_id')
    levels = request.json.get('levels', [])
    added, duplicates = 0, 0
    
    for level_name in levels:
        level_name = level_name.strip()
        if level_name:
            exists = ExamLevel.query.filter_by(name=level_name, tenant_id=tenant_id).first()
            if not exists:
                db.session.add(ExamLevel(name=level_name, tenant_id=tenant_id))
                added += 1
            else:
                duplicates += 1
                
    db.session.commit()
    return jsonify({'success': True, 'added': added, 'duplicates': duplicates})

@exams_basic_data_bp.route('/exams/api/add-subjects', methods=['POST'])
def add_subjects():
    """إضافة عدة مواد وربطها بعدة مستويات"""
    tenant_id = session.get('tenant_id')
    data = request.json
    # ✨ التعديل: استقبال قائمة المستويات بدلاً من مستوى واحد
    level_ids = data.get('level_ids', [])
    subjects = data.get('subjects', [])
    
    if not level_ids:
        return jsonify({'success': False, 'message': _('لا بد من تحديد مستوى واحد على الأقل من القائمة')})
        
    levels = ExamLevel.query.filter(ExamLevel.id.in_(level_ids), ExamLevel.tenant_id == tenant_id).all()
    if not levels: 
        return jsonify({'success': False, 'message': _('المستويات المحددة غير موجودة')})

    added, duplicates = 0, 0
    
    for subj_name in subjects:
        subj_name = subj_name.strip()
        if subj_name:
            # البحث عن المادة في القسم بأكمله
            existing_subject = ExamSubject.query.filter_by(name=subj_name, tenant_id=tenant_id).first()
            if existing_subject:
                # إذا كانت موجودة، نقوم بإضافة المستويات الجديدة لها
                for lvl in levels:
                    if lvl not in existing_subject.levels:
                        existing_subject.levels.append(lvl)
                duplicates += 1
            else:
                # إنشاء مادة جديدة وربطها بالمستويات المحددة
                new_subject = ExamSubject(name=subj_name, tenant_id=tenant_id)
                new_subject.levels.extend(levels)
                db.session.add(new_subject)
                added += 1
                
    db.session.commit()
    return jsonify({'success': True, 'added': added, 'duplicates': duplicates})

# ==========================================
# 🔄 مسار سحب البيانات المشتركة من نظام التدريس (محدث ومحافظ على المنطق الخاص بك)
# ==========================================
@exams_basic_data_bp.route('/exams/api/sync-from-teaching', methods=['POST'])
def sync_from_teaching():
    """
    استيراد الأساتذة والمستويات والمواد (المحاضرات فقط) والإسناد من الجداول الدراسية،
    من السداسي نفسه الذي عليه الحراسة: من فضاء عمل الجداول إن كان على السداسي نفسه، وإلا من أرشيفها.
    """
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify({"error": _("غير مصرح")}), 403

    from app.terms import import_exams_from_teaching, TermError
    try:
        counts = import_exams_from_teaching(tenant_id)
        db.session.commit()
        return jsonify({"success": True, **counts})
    except TermError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)})  # رسالة موجّهة للمستخدم أصلاً
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "error": public_error(e)})
