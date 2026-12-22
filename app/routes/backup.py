# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, send_file, request, jsonify, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
import json
import io
from app.database import db, Teacher, Room, Level, Course, CourseNature, Setting, TeacherRequest, User
from flask_babel import _ # ✨ استيراد دالة الترجمة

backup_bp = Blueprint('backup', __name__)


# ==========================================
# إعادة ربط المعرّفات بعد الاستعادة
# ==========================================
# القيود (أيام الأساتذة، الأزواج، الدومينو، المدرجات...) محفوظة بمعرّفات الأساتذة والقاعات.
# المعرّفات تتغير عند الاستعادة (قاعدة مشتركة بين الأقسام، أو PostgreSQL)، فإن لم تُترجم
# ضاعت القيود بصمت أو التصقت بأساتذة آخرين.
def _remap_conditions(cond, tmap, rmap):
    if not isinstance(cond, dict):
        return cond
    t = lambda i: str(tmap.get(str(i), i))
    r = lambda i: str(rmap.get(str(i), i)) if rmap else i
    for key in ('teacher_rules', 'special_teachers'):
        if isinstance(cond.get(key), dict):
            cond[key] = {t(k): v for k, v in cond[key].items() if str(k) in tmap or not tmap}
    pairs = cond.get('pairs')
    if isinstance(pairs, dict):
        for key in ('share', 'noshare'):
            pairs[key] = [[t(a), t(b)] for a, b in (pairs.get(key) or []) if str(a) in tmap and str(b) in tmap]
    if isinstance(cond.get('domino_teachers'), list):
        cond['domino_teachers'] = [t(i) for i in cond['domino_teachers'] if str(i) in tmap]
    opt = cond.get('optimization')
    if isinstance(opt, dict) and isinstance(opt.get('teachers'), list):
        opt['teachers'] = [t(i) for i in opt['teachers'] if str(i) in tmap]
    if rmap:
        if isinstance(cond.get('level_amphis'), dict):
            cond['level_amphis'] = {lvl: r(v) for lvl, v in cond['level_amphis'].items()}
        if isinstance(cond.get('level_small_rooms'), dict):
            cond['level_small_rooms'] = {lvl: ([r(x) for x in v] if isinstance(v, list) else r(v))
                                         for lvl, v in cond['level_small_rooms'].items()}
    return cond


def _remap_lecture_ids(obj, cmap):
    """معرّف المادة داخل الجداول المحفوظة (النتيجة والمنشور) بعد تغيّره."""
    if isinstance(obj, dict):
        if 'id' in obj and 'name' in obj and str(obj['id']) in cmap:
            obj['id'] = cmap[str(obj['id'])]
        for v in obj.values():
            _remap_lecture_ids(v, cmap)
    elif isinstance(obj, list):
        for v in obj:
            _remap_lecture_ids(v, cmap)
    return obj


def _restore_setting_value(key, value, tmap, rmap, cmap):
    try:
        if key == 'schedule_conditions':
            return json.dumps(_remap_conditions(json.loads(value), tmap, rmap), ensure_ascii=False)
        if key == 'saved_profiles':
            profiles = json.loads(value)
            for p in (profiles.values() if isinstance(profiles, dict) else []):
                if isinstance(p, dict) and isinstance(p.get('conditions'), dict):
                    _remap_conditions(p['conditions'], tmap, rmap)
            return json.dumps(profiles, ensure_ascii=False)
        if key in ('schedule_result', 'published_levels', 'published_schedule'):
            return json.dumps(_remap_lecture_ids(json.loads(value), cmap), ensure_ascii=False)
    except (ValueError, TypeError):
        pass
    return value

# ==========================================
# 1. مسار تصدير (تحميل) النسخة الاحتياطية (SaaS Export)
# ==========================================
@backup_bp.route('/api/backup/export', methods=['GET'])
def export_db():
    if session.get('role') not in ['super_admin', 'tenant_admin']: 
        return jsonify({"error": _("غير مصرح بهذا الإجراء")}), 403
        
    tenant_id = session.get('tenant_id')
    
    try:
        # تجميع كل بيانات القسم في قاموس واحد
        backup_data = {
            # سجل التراجع لا يدخل النسخة الاحتياطية
            "settings": [{"key": s.key, "value": s.value} for s in Setting.query.filter_by(tenant_id=tenant_id).all()
                         if s.key != 'schedule_result_history'],
            "course_natures": [{"name": n.name, "symbol": n.symbol} for n in CourseNature.query.filter_by(tenant_id=tenant_id).all()],
            "rooms": [{"old_id": r.id, "name": r.name, "type": r.type} for r in Room.query.filter_by(tenant_id=tenant_id).all()],
            "levels": [{"name": l.name} for l in Level.query.filter_by(tenant_id=tenant_id).all()],
            "teachers": [{"old_id": t.id, "name": t.name, "show_assigned": getattr(t, 'show_assigned', 0)} for t in Teacher.query.filter_by(tenant_id=tenant_id).all()],
            # جلب حسابات الأساتذة فقط (للحفاظ على كلمات المرور الخاصة بهم)
            "users": [{"username": u.username, "password_hash": u.password_hash, "old_teacher_id": u.teacher_id} for u in User.query.filter_by(tenant_id=tenant_id, role='teacher').all()],
            "courses": [],
            "teacher_requests": []
        }
        
        # تجميع المواد (بما فيها ربطها بالمستويات والأستاذ)
        for c in Course.query.filter_by(tenant_id=tenant_id).all():
            backup_data["courses"].append({
                "old_id": c.id,
                "name": c.name,
                "room_type": c.room_type,
                "division": c.division,
                "specialization": c.specialization,
                "course_nature": c.course_nature,
                "old_teacher_id": c.teacher_id,
                "level_names": [l.name for l in c.levels]
            })
            
        # تجميع طلبات الأساتذة
        for req in TeacherRequest.query.filter_by(tenant_id=tenant_id).all():
            backup_data["teacher_requests"].append({
                "old_teacher_id": req.teacher_id,
                "requested_courses": req.requested_courses,
                "requested_days": req.requested_days,
                "status": req.status
            })
            
        # تحويل البيانات لملف JSON وإرسالها للتحميل
        json_data = json.dumps(backup_data, ensure_ascii=False, indent=2)
        output = io.BytesIO(json_data.encode('utf-8'))
        
        return send_file(output, mimetype='application/json', as_attachment=True, download_name='uniplan_backup.json')
        
    except Exception as e:
        # ✨ تغليف الرسالة بشكل متوافق مع Babel
        return jsonify({"error": _("حدث خطأ أثناء التصدير: {error}").format(error=public_error(e))}), 500


# ==========================================
# 2. مسار استيراد (رفع) النسخة الاحتياطية (SaaS Import)
# ==========================================
@backup_bp.route('/api/backup/import', methods=['POST'])
def import_db():
    if session.get('role') not in ['super_admin', 'tenant_admin']: 
        return jsonify({"error": _("غير مصرح")}), 403
        
    if 'file' not in request.files:
        return jsonify({"error": _("لم يتم إرفاق ملف")}), 400
        
    file = request.files['file']
    if file.filename == '' or not file.filename.endswith('.json'):
        return jsonify({"error": _("صيغة الملف غير صالحة. يجب رفع ملف بصيغة .json")}), 400
        
    tenant_id = session.get('tenant_id')
    
    try:
        # 1. قراءة الملف المرفوع
        backup_data = json.loads(file.read().decode('utf-8'))

        # اسم مستخدم في النسخة يملكه قسم آخر: نرفض قبل أي مسح، برسالة واضحة
        names = [u.get("username") for u in backup_data.get("users", []) if u.get("username")]
        taken = [u.username for u in User.query.filter(User.username.in_(names), User.tenant_id != tenant_id).all()] if names else []
        if taken:
            return jsonify({"error": _("لا يمكن الاستعادة: أسماء المستخدمين التالية مستعملة في قسم آخر: {names}").format(
                names="، ".join(sorted(taken)))}), 400
        
        # 2. مسح البيانات الحالية للقسم بأمان (Factory Reset)
        # يجب تفريغ الجداول الفرعية أولاً
        User.query.filter_by(tenant_id=tenant_id, role='teacher').delete()
        TeacherRequest.query.filter_by(tenant_id=tenant_id).delete()
        for c in Course.query.filter_by(tenant_id=tenant_id).all():
            c.levels = []  # فك الارتباط بالمستويات
            db.session.delete(c)
        CourseNature.query.filter_by(tenant_id=tenant_id).delete()
        Room.query.filter_by(tenant_id=tenant_id).delete()
        Level.query.filter_by(tenant_id=tenant_id).delete()
        Teacher.query.filter_by(tenant_id=tenant_id).delete()
        Setting.query.filter_by(tenant_id=tenant_id).delete()
        # flush لا commit: إن فشلت قراءة الملف أدناه يعيد rollback البيانات القديمة كاملة
        db.session.flush()

        # 3. زراعة البيانات الجديدة مع بناء الروابط (ID Mapping)
        
        # أ- طبيعة المواد والقاعات (الإعدادات في الأخير بعد معرفة المعرّفات الجديدة)
        for n in backup_data.get("course_natures", []): db.session.add(CourseNature(name=n["name"], symbol=n["symbol"], tenant_id=tenant_id))
        room_map = {}
        for r in backup_data.get("rooms", []):
            new_r = Room(name=r["name"], type=r["type"], tenant_id=tenant_id)
            db.session.add(new_r)
            db.session.flush()
            if "old_id" in r:      # النسخ القديمة لا تحمل معرّف القاعة
                room_map[str(r["old_id"])] = new_r.id
        
        # ب- المستويات (تخزينها في قاموس لربطها بالمواد لاحقاً)
        level_map = {}
        for l in backup_data.get("levels", []):
            new_l = Level(name=l["name"], tenant_id=tenant_id)
            db.session.add(new_l)
            level_map[l["name"]] = new_l
            
        # ج- الأساتذة (بناء خريطة للـ ID القديم والجديد)
        teacher_map = {}
        for t in backup_data.get("teachers", []):
            new_t = Teacher(name=t["name"], tenant_id=tenant_id)
            if "show_assigned" in t: new_t.show_assigned = t["show_assigned"]
            db.session.add(new_t)
            db.session.flush() # الحصول على الـ ID الجديد فوراً
            teacher_map[t["old_id"]] = new_t.id
            
        # د- حسابات الدخول (ربطها بالأساتذة الجدد)
        for u in backup_data.get("users", []):
            new_u = User(username=u["username"], password_hash=u["password_hash"], role='teacher', tenant_id=tenant_id)
            old_t_id = u.get("old_teacher_id")
            if old_t_id in teacher_map:
                new_u.teacher_id = teacher_map[old_t_id]
            db.session.add(new_u)
            
        # هـ- المواد (ربطها بالأساتذة والمستويات الجدد)
        course_map = {}
        for c in backup_data.get("courses", []):
            new_c = Course(name=c["name"], room_type=c["room_type"], division=c.get("division"), specialization=c.get("specialization"), course_nature=c.get("course_nature"), tenant_id=tenant_id)
            old_t_id = c.get("old_teacher_id")
            if old_t_id in teacher_map: new_c.teacher_id = teacher_map[old_t_id]
            
            for l_name in c.get("level_names", []):
                if l_name in level_map: new_c.levels.append(level_map[l_name])
                
            db.session.add(new_c)
            db.session.flush()
            course_map[c["old_id"]] = new_c.id
            
        # و- طلبات الأساتذة (تحديث أرقام المواد بداخل مصفوفة الـ JSON)
        for req in backup_data.get("teacher_requests", []):
            old_t_id = req.get("old_teacher_id")
            if old_t_id in teacher_map:
                try:
                    old_courses = json.loads(req["requested_courses"]) if req["requested_courses"] else []
                except ValueError:
                    old_courses = []
                new_courses = [str(course_map[int(cid)]) for cid in old_courses
                               if str(cid).isdigit() and int(cid) in course_map]
                
                new_req = TeacherRequest(teacher_id=teacher_map[old_t_id], requested_courses=json.dumps(new_courses), requested_days=req["requested_days"], status=req["status"], tenant_id=tenant_id)
                db.session.add(new_req)

        # ز- الإعدادات، بعد ترجمة معرّفات الأساتذة والقاعات والمواد التي بداخلها
        tmap = {str(k): v for k, v in teacher_map.items()}
        cmap = {str(k): v for k, v in course_map.items()}
        for s in backup_data.get("settings", []):
            db.session.add(Setting(key=s["key"], value=_restore_setting_value(s["key"], s["value"], tmap, room_map, cmap),
                                   tenant_id=tenant_id))

        db.session.commit()
        return jsonify({"success": True, "message": _("تم استعادة النسخة الاحتياطية بنجاح وتحديث النظام بالكامل!")})
        
    except Exception as e:
        db.session.rollback()
        # ✨ تغليف الرسالة بشكل متوافق مع Babel
        return jsonify({"error": _("حدث خطأ أثناء الاستعادة. تأكد من سلامة الملف. التفاصيل: {error}").format(error=public_error(e))}), 500


# ==========================================
# 3. مسار ضبط المصنع (مسح كل بيانات القسم ما عدا حساب المدير)
# ==========================================
@backup_bp.route('/api/admin/factory_reset', methods=['POST'])
def factory_reset():
    if session.get('role') not in ['super_admin', 'tenant_admin']: 
        return jsonify({"error": _("غير مصرح بهذا الإجراء")}), 403
    
    try:
        tenant_id = session.get('tenant_id')
        
        # مسح كل شيء للقسم (باستثناء حساب الإدارة نفسه)
        User.query.filter_by(tenant_id=tenant_id, role='teacher').delete()
        TeacherRequest.query.filter_by(tenant_id=tenant_id).delete()
        for c in Course.query.filter_by(tenant_id=tenant_id).all():
            c.levels = []
            db.session.delete(c)
        CourseNature.query.filter_by(tenant_id=tenant_id).delete()
        Room.query.filter_by(tenant_id=tenant_id).delete()
        Level.query.filter_by(tenant_id=tenant_id).delete()
        Teacher.query.filter_by(tenant_id=tenant_id).delete()
        Setting.query.filter_by(tenant_id=tenant_id).delete()
        
        db.session.commit()
        return jsonify({"success": True, "message": _("تم مسح جميع بيانات القسم بنجاح. النظام الآن فارغ كلياً.")})
        
    except Exception as e:
        db.session.rollback()
        # ✨ تغليف الرسالة بشكل متوافق مع Babel
        return jsonify({"error": _("حدث خطأ أثناء ضبط المصنع: {error}").format(error=public_error(e))}), 500