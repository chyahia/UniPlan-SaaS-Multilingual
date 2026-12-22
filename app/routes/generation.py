# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, request, jsonify, Response, stream_with_context, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
import time
import json
import traceback
import copy
import io
import openpyxl
from openpyxl.styles import Alignment, PatternFill, Font
from flask import current_app
import threading
from flask_babel import _  # ✨ استيراد دالة الترجمة

# استدعاء الخوارزميات (بدون المتغيرات العامة القديمة)
from app.services.algorithms import (
    run_large_neighborhood_search, run_variable_neighborhood_search, 
    run_greedy_search_for_best_result, refine_and_compact_schedule,
    set_algorithm_language, StopByUserException,
    calculate_fitness, calculate_lecture_difficulty
)
from app.services.teaching_context import load_teaching_context

from app.database import db, Teacher, Room, Level, Course, Setting

# ✨ استدعاء أدوات السحابة الجديدة
from app.celery_setup import celery_app


generation_bp = Blueprint('generation', __name__)

# ✨ الدالة الذكية (المحوّل) لاختيار مسار الذاكرة أو مسار السحابة
def get_log_queue(tenant_id):
    from flask import current_app
    if current_app.config.get('APP_MODE') == 'desktop':
        from app.memory_logger import MemoryLogQueue
        return MemoryLogQueue(tenant_id)
    else:
        from app.redis_logger import RedisLogQueue
        return RedisLogQueue(tenant_id)

# ✨ كائن ذكي (Proxy) مطوّر ليعمل في البيئتين
class SchedulingStateProxy:
    def __init__(self, tenant_id):
        self.tenant_id = tenant_id
        self.log_q = get_log_queue(tenant_id)
        from flask import current_app
        self.mode = current_app.config.get('APP_MODE')
        self.best_solution = None   # أفضل حل وجدته LNS/VNS، يُعرض إن أوقف المستخدم البحث

    def get(self, key, default=None):
        if key == 'should_stop': 
            return self.log_q.should_stop()
        if key == 'force_mutation': 
            if self.mode == 'desktop': return self.log_q.get_mutation() is not None
            from app.redis_logger import redis_client
            return redis_client.get(f"mutation:tenant_{self.tenant_id}") is not None
        if key == 'mutation_intensity':
            if self.mode == 'desktop':
                val = self.log_q.get_mutation()
                return int(val) if val else default
            from app.redis_logger import redis_client
            val = redis_client.get(f"mutation:tenant_{self.tenant_id}")
            return int(val) if val else default
        return default

    def __setitem__(self, key, value): 
        if key == 'best_solution_so_far':
            self.best_solution = value
            return
        if key == 'force_mutation' and not value:
            if self.mode == 'desktop': self.log_q.clear_mutation()
            else: 
                from app.redis_logger import redis_client
                redis_client.delete(f"mutation:tenant_{self.tenant_id}")
            
    def pop(self, key, default=None): 
        if key == 'mutation_intensity':
            if self.mode == 'desktop': self.log_q.clear_mutation()
            else: 
                from app.redis_logger import redis_client
                redis_client.delete(f"mutation:tenant_{self.tenant_id}")

    def __contains__(self, key):
        return key in ['should_stop', 'force_mutation', 'mutation_intensity']


# ================= استعادة هوية المحاضرات بعد الاستيراد من Excel =================
import re as _re
_TAG_RE = _re.compile(r'\[(مح|أم|أت)\]')


def _clean_course_name(name):
    """اسم المادة دون وسم الطبيعة ودون فراغات زائدة (كما في «القائمة الشاملة»)."""
    return ' '.join(_TAG_RE.sub(' ', str(name or '')).split())


def _sheet_safe(name):
    return str(name).replace("/", "-").replace("\\", "-").replace("*", "").replace("?", "")[:31]


def _restore_imported_lectures(schedule, tenant_id):
    """يربط كل محاضرة مستوردة بمادتها في قاعدة البيانات: يعيد اسمها الأصلي ومعرّفها ونوع قاعتها
    وطبيعتها ومستوياتها، مع الإبقاء على الأستاذ والقاعة كما في الملف (قد يكون المستخدم عدّلهما).
    بدون ذلك لا تعمل أداة الضغط على الجدول المستورد، وتتغير أسماء بعض المواد."""
    teacher_map = {t.id: t.name for t in Teacher.query.filter_by(tenant_id=tenant_id).all()}
    by_full, by_clean, by_clean_any = {}, {}, {}
    for c in Course.query.filter_by(tenant_id=tenant_id).all():
        rtype = c.room_type
        if rtype in ['عادية', 'قاعة', 'صغيرة']: rtype = 'صغيرة'
        elif rtype in ['مدرج', 'كبيرة']: rtype = 'كبيرة'
        info = {'id': c.id, 'name': c.name, 'room_type': rtype, 'course_nature': c.course_nature,
                'levels': [l.name for l in c.levels], 'teacher': teacher_map.get(c.teacher_id)}
        for lvl in info['levels']:
            by_full.setdefault((lvl, c.name.strip()), []).append(info)
            by_clean.setdefault((lvl, _clean_course_name(c.name)), []).append(info)
        by_clean_any.setdefault(_clean_course_name(c.name), []).append(info)

    def pick(cands, teacher):
        if not cands: return None
        same_teacher = [x for x in cands if x['teacher'] and x['teacher'] == teacher]
        return (same_teacher or cands)[0]

    for level, grid in schedule.items():
        for day in grid:
            for slot in day:
                for lec in slot:
                    name = str(lec.get('name', '')).strip()
                    teacher = lec.get('teacher_name')
                    info = (pick(by_full.get((level, name)), teacher)
                            or pick(by_clean.get((level, _clean_course_name(name))), teacher)
                            or pick(by_clean_any.get(_clean_course_name(name)), teacher))
                    if not info: continue
                    lec.update({'id': info['id'], 'name': info['name'], 'room_type': info['room_type'],
                                'course_nature': info['course_nature'], 'levels': info['levels']})
    return schedule


def _save_schedule_result(tenant_id, schedule, label=None):
    """يحفظ الجدول الحالي؛ ومع label تُحفظ قبله نسخة من السابق ليمكن التراجع."""
    from app.services.schedule_history import save_schedule_result
    save_schedule_result(tenant_id, schedule, label)


def _schedule_payload(tenant_id, schedule):
    """ما تحتاجه الواجهة لعرض جدول: الأيام والفترات، وجداول الأساتذة، والقاعات الشاغرة."""
    from app.services.teaching_context import structure_days_slots
    days, slots = [], []
    struct = Setting.query.filter_by(key='schedule_structure', tenant_id=tenant_id).first()
    if struct and struct.value:
        try:
            days, slots = structure_days_slots(json.loads(struct.value))
        except (ValueError, TypeError):
            days, slots = [], []
    prof = {}
    busy = {}
    for level, grid in (schedule or {}).items():
        for d, row in enumerate(grid or []):
            for s, cell in enumerate(row or []):
                for lec in cell or []:
                    t = lec.get('teacher_name')
                    if t:
                        prof.setdefault(t, [[[] for _x in slots] for _y in days])
                        if d < len(days) and s < len(slots):
                            prof[t][d][s].append(dict(lec, level=level))
                    rm = str(lec.get('room') or '').strip()
                    if rm:
                        busy.setdefault((d, s), set()).add(rm)
    rooms = [r.name for r in Room.query.filter_by(tenant_id=tenant_id).all()]
    free = [[[r for r in rooms if r.strip() not in busy.get((d, s), set())] for s in range(len(slots))]
            for d in range(len(days))]
    return {'success': True, 'schedule': schedule, 'prof_schedules': prof, 'free_rooms': free,
            'days': days, 'slots': slots}


@generation_bp.route('/api/pre-check', methods=['GET'])
def teaching_pre_check_route():
    """زر «🔍 فحص الإعدادات»: ما لا يمكن تحقيقه بالإعدادات الحالية، قبل التوليد."""
    from app.services.teaching_context import load_teaching_context, teaching_pre_check
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    ctx = load_teaching_context(tenant_id)
    items = teaching_pre_check(ctx, _)
    return jsonify({'success': True, 'items': [{'level': lv, 'text': t} for lv, t in items],
                    'has_structure': bool(ctx['days'] and ctx['slots'])})


@generation_bp.route('/api/schedule/current', methods=['GET'])
def current_schedule_route():
    """آخر جدول محفوظ (لعرضه بعد إعادة فتح الصفحة) ومعلومات التراجع."""
    from app.services.schedule_history import undo_info
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    row = Setting.query.filter_by(key='schedule_result', tenant_id=tenant_id).first()
    try:
        schedule = json.loads(row.value) if row and row.value else None
    except ValueError:
        schedule = None
    out = _schedule_payload(tenant_id, schedule) if schedule else {'success': False}
    out.update(undo_info(tenant_id))
    return jsonify(out)


@generation_bp.route('/api/schedule/set', methods=['POST'])
def set_schedule_route():
    """اعتماد جدول من الواجهة جدولاً حالياً (استعادة نتيجة محفوظة في المتصفح)، مع نسخة للتراجع."""
    from app.services.schedule_history import undo_info
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    if get_log_queue(tenant_id).is_running():
        return jsonify({'success': False, 'error': _('عملية التوزيع تعمل حالياً في قسمك.')}), 400
    data = request.get_json(silent=True) or {}
    schedule = data.get('schedule')
    if not isinstance(schedule, dict) or not schedule:
        return jsonify({'success': False, 'error': _('الجدول غير موجود أو فارغ.')}), 400
    _save_schedule_result(tenant_id, schedule, str(data.get('label') or _('استعادة نتيجة محفوظة')))
    return jsonify(dict(success=True, **undo_info(tenant_id)))


@generation_bp.route('/api/schedule/undo', methods=['POST'])
def undo_schedule_route():
    """↩️ يعيد الجدول إلى ما قبل آخر تغيير؛ والمنشور معه إن كان هو نفسه."""
    from app.services.schedule_history import undo, undo_info
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    if get_log_queue(tenant_id).is_running():
        return jsonify({'success': False, 'error': _('عملية التوزيع تعمل حالياً في قسمك.')}), 400
    result = undo(tenant_id)
    if not result:
        return jsonify({'success': False, 'error': _('لا يوجد تغيير يمكن التراجع عنه.')}), 404
    restored, before, snap = result
    out = _schedule_payload(tenant_id, restored)
    published_updated = False
    lv = Setting.query.filter_by(key='published_levels', tenant_id=tenant_id).first()
    if lv and lv.value and before is not None:
        try:
            pub = json.loads(lv.value)
        except ValueError:
            pub = {}
        if isinstance(pub, dict) and pub.get('schedule') == before:
            lv.value = json.dumps({'schedule': restored, 'days': out['days'], 'slots': out['slots']})
            ps = Setting.query.filter_by(key='published_schedule', tenant_id=tenant_id).first()
            if ps:
                ps.value = json.dumps(out['prof_schedules'])
            db.session.commit()
            flag = Setting.query.filter_by(key='is_published', tenant_id=tenant_id).first()
            published_updated = bool(flag and str(flag.value).lower() in ('1', 'true'))
    out.update(undo_info(tenant_id))
    out.update({'undone_label': snap.get('label', ''), 'published_updated': published_updated})
    return jsonify(out)


# ================= مسارات الواجهة الأمامية (Flask API) =================

@generation_bp.route('/api/generate', methods=['POST'])
def generate_schedule():
    tenant_id = session.get('tenant_id')
    # ✨ 1. التقاط لغة المستخدم من الجلسة (افترضنا أن مفتاحها 'lang'، عدله إذا كان مختلفاً)
    user_lang = session.get('lang', 'ar') 
    
    log_q = get_log_queue(tenant_id)
    
    if log_q.is_running():
        return jsonify({"success": False, "error": _("عملية التوزيع تعمل حالياً في قسمك.")}), 400

    data = request.json
    log_q.clear_logs()
    log_q.set_running(True)
    log_q.set_stop_flag(False)

    mode = current_app.config.get('APP_MODE')
    if mode == 'desktop':
        log_q.clear_mutation()
        app_obj = current_app._get_current_object()
        def run_thread():
            with app_obj.app_context():
                # ✨ 2. تمرير اللغة هنا
                background_generation_task(tenant_id, data.get('strict_hierarchy'), data.get('algorithms'), data.get('settings', {}), user_lang)
        threading.Thread(target=run_thread).start()
    else:
        from app.redis_logger import redis_client
        redis_client.delete(f"mutation:tenant_{tenant_id}") 
        # ✨ 3. وتمرير اللغة للسليري هنا
        background_generation_task.delay(tenant_id, data.get('strict_hierarchy'), data.get('algorithms'), data.get('settings', {}), user_lang)
        
    return jsonify({"success": True})


@generation_bp.route('/api/refine', methods=['POST'])
def start_refinement():
    tenant_id = session.get('tenant_id')
    user_lang = session.get('lang', 'ar') # ✨ التقاط اللغة
    log_q = get_log_queue(tenant_id)
    
    if log_q.is_running():
        return jsonify({"error": _("هناك عملية قيد التشغيل بالفعل")}), 400
    
    data = request.json
    current_schedule = data.get('schedule')
    if not current_schedule: return jsonify({"error": _("الجدول غير موجود أو فارغ.")}), 400
        
    # ✨ التقاط المستوى وعدد الضحايا
    req_level = data.get('level') or data.get('refinement_level') or 'balanced'
    max_victims = data.get('max_victims', 4)
    avoid_gaps = bool(data.get('avoid_gaps', False))   # خانة «مراعاة الفجوات» في المستوى المتوازن
    
    # 🛡️ الحماية الأمنية (الدفاع بعمق): التحقق من تفعيل الميزة الجراحية
    if req_level == 'deep_surgical' and not current_app.config.get('ENABLE_SURGICAL_FEATURE'):
        return jsonify({"error": _("ميزة التدخل الجراحي غير مفعلة في هذه النسخة.")}), 403
    
    log_q.clear_logs()
    log_q.set_running(True)
    log_q.set_stop_flag(False)
    
    # ✨ ترجمة رسالة السجل (Log)
    log_q.put(_("🔍 تم بدء عملية التحسين باختيار المستوى: [{level}]").format(level=req_level))

    mode = current_app.config.get('APP_MODE')
    if mode == 'desktop':
        app_obj = current_app._get_current_object()
        def run_thread():
            with app_obj.app_context():
                # ✨ التمرير
                background_refinement_task(tenant_id, current_schedule, req_level, data.get('teachers', []), max_victims, user_lang, avoid_gaps)
        threading.Thread(target=run_thread).start()
    else:
        # ✨ التمرير
        background_refinement_task.delay(tenant_id, current_schedule, req_level, data.get('teachers', []), max_victims, user_lang, avoid_gaps)
        
    return jsonify({"success": True})


@generation_bp.route('/api/stream_logs')
@generation_bp.route('/stream-logs', methods=['GET'])
def stream_logs():
    tenant_id = session.get('tenant_id')
    log_q = get_log_queue(tenant_id)
    
    def generate():
        last_idx = 0
        import time
        while True:
            logs = log_q.get_logs(start_index=last_idx)
            
            if logs:
                # إذا كانت هناك سجلات جديدة، أرسلها
                for msg in logs:
                    # ✨ السحر هنا: إصلاح مشكلة الأسطر المتعددة والـ Traceback!
                    safe_msg = str(msg).replace('\n', '\ndata: ')
                    yield f"data: {safe_msg}\n\n"
                last_idx += len(logs)
            else:
                # 🚀 نبضة الحياة (Heartbeat)
                yield ": heartbeat\n\n"
            
            if not log_q.is_running() and not logs:
                break
                
            time.sleep(0.5)
            
    return Response(stream_with_context(generate()), mimetype='text/event-stream', headers={
        'X-Accel-Buffering': 'no', 
        'Cache-Control': 'no-cache',
        'Connection': 'keep-alive'
    })

@generation_bp.route('/api/stop-generation', methods=['POST'])
def stop_generation():
    tenant_id = session.get('tenant_id')
    log_q = get_log_queue(tenant_id)
    log_q.set_stop_flag(True)
    return jsonify({"success": True})


@generation_bp.route('/api/generate/force_mutation', methods=['POST'])
def force_mutation_route():
    tenant_id = session.get('tenant_id')
    data = request.get_json() or {}
    intensity = data.get('intensity', 4) 
    
    mode = current_app.config.get('APP_MODE')
    if mode == 'desktop':
        get_log_queue(tenant_id).set_mutation(intensity)
    else:
        from app.redis_logger import redis_client
        redis_client.set(f"mutation:tenant_{tenant_id}", intensity, ex=3600)
    return jsonify({"success": True})


@generation_bp.route('/api/force_reset', methods=['POST'])
def force_reset():
    tenant_id = session.get('tenant_id')
    log_q = get_log_queue(tenant_id)
    log_q.set_running(False)
    log_q.set_stop_flag(True)
    # ✨ ترجمة رسالة الإيقاف
    log_q.put(_("🛑 تم فرض إيقاف الخادم وإعادة التهيئة يدوياً بواسطة المستخدم."))
    return jsonify({"success": True})


# ================= مسارات التصدير والاستيراد (Excel) =================

@generation_bp.route('/api/export_excel', methods=['POST'])
def export_excel():
    data = request.json
    schedule = data.get('schedule', {})
    days = data.get('days', [])
    slots = data.get('slots', [])
    lang = data.get('lang', 'ar') 
    
    # 1. تحديد المفاتيح
    # (الجزء العربي من كل مفتاح ضروري: عليه يعتمد الاستيراد من جديد)
    course_key = {"en": "مادة / Course:", "fr": "مادة / Matière:"}.get(lang, "مادة:")
    prof_key = {"en": "أستاذ / Professor:", "fr": "أستاذ / Enseignant:"}.get(lang, "أستاذ:")
    room_key = {"en": "قاعة / Room:", "fr": "قاعة / Salle:"}.get(lang, "قاعة:")
    
    # 2. قاموس ترجمة الأيام
    day_trans = {
        "الأحد": "الأحد / Sunday", "الإثنين": "الإثنين / Monday", "الاثنين": "الإثنين / Monday",
        "الثلاثاء": "الثلاثاء / Tuesday", "الأربعاء": "الأربعاء / Wednesday",
        "الخميس": "الخميس / Thursday", "الجمعة": "الجمعة / Friday", "السبت": "السبت / Saturday"
    }
    if lang == 'fr':
        day_trans = {
            "الأحد": "الأحد / Dimanche", "الإثنين": "الإثنين / Lundi", "الاثنين": "الإثنين / Lundi",
            "الثلاثاء": "الثلاثاء / Mardi", "الأربعاء": "الأربعاء / Mercredi",
            "الخميس": "الخميس / Jeudi", "الجمعة": "الجمعة / Vendredi", "السبت": "السبت / Samedi"
        }
    
    wb = openpyxl.Workbook()
    wb.remove(wb.active) 
    
    for level, grid in schedule.items():
        safe_title = level.replace("/", "-").replace("\\", "-")[:31]
        ws = wb.create_sheet(title=safe_title)
        ws.sheet_view.rightToLeft = (lang == 'ar')
        
        ws['A1'] = level
        ws['A1'].font = Font(bold=True, color="FFFFFF")
        ws['A1'].fill = PatternFill(start_color="34495e", fill_type="solid")
        
        # 3. ترجمة الترويسة والأيام
        display_days = [day_trans.get(d, d) if lang in ('en', 'fr') else d for d in days]
        time_header = {"en": "الوقت / Time", "fr": "الوقت / Heure"}.get(lang) or _("الوقت")
        headers = [time_header] + display_days 
        ws.append(headers)
        
        for cell in ws[2]: 
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="ecf0f1", fill_type="solid")
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        for slot_idx, slot_name in enumerate(slots):
            row = [slot_name]
            for day_idx, day_name in enumerate(days):
                cell_data = grid[day_idx][slot_idx] if day_idx < len(grid) and slot_idx < len(grid[day_idx]) else []
                if not cell_data:
                    row.append("-")
                else:
                    parts = []
                    for lec in cell_data:
                        # 4. النزول لسطر جديد (\n) بعد كل مفتاح لتلبية طلبك
                        parts.append(f"{course_key}\n{lec.get('name','')}\n{prof_key}\n{lec.get('teacher_name','')}\n{room_key}\n{lec.get('room','')}")
                    row.append("\n===\n".join(parts))
            ws.append(row)
            
        for row in ws.iter_rows(min_row=3):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 30
            
        last_row = ws.max_row + 2
        max_col = len(days) + 1
        ws.merge_cells(start_row=last_row, start_column=1, end_row=last_row, end_column=max_col)
        note_cell = ws.cell(row=last_row, column=1)
        
        if lang == 'en':
            note_cell.value = "⚠️ Note: Do not change the text ending with a colon (:). Only modify the data in the lines below them."
        elif lang == 'fr':
            note_cell.value = "⚠️ Remarque : ne modifiez pas les lignes qui se terminent par deux-points (:). Modifiez uniquement les données des lignes situées en dessous."
        else:
            note_cell.value = "⚠️ ملاحظة هامة: الرجاء عدم تغيير الأسطر التي تنتهي بنقطتين رأسيتين (:). قم بتعديل البيانات في الأسطر التي تحتها فقط."
            
        note_cell.font = Font(bold=True, color="C00000")
        note_cell.alignment = Alignment(horizontal='center', vertical='center')
            
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    
    return Response(
        out, 
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment;filename=schedule_export.xlsx"}
    )

@generation_bp.route('/api/import_excel', methods=['POST'])
def import_excel():
    if 'file' not in request.files:
        return jsonify({"error": _("لم يتم إرسال أي ملف")}), 400
        
    file = request.files['file']
    days = json.loads(request.form.get('days', '[]'))
    slots = json.loads(request.form.get('slots', '[]'))
    
    if not days or not slots:
        tenant_id = session.get('tenant_id')
        struct_setting = Setting.query.filter_by(key='schedule_structure', tenant_id=tenant_id).first()
        if struct_setting and struct_setting.value:
            from app.services.teaching_context import structure_days_slots
            days, slots = structure_days_slots(json.loads(struct_setting.value))
    
    if not days or not slots:
        return jsonify({"error": _("لم يتم العثور على هيكل الأيام والحصص. يرجى إعداده في المرحلة 4 أولاً.")}), 400

    try:
        wb = openpyxl.load_workbook(file)
        new_schedule = {}
        new_prof_schedules = {}
        
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            level_name = str(ws['A1'].value) if ws['A1'].value else sheet_name
            grid = [[ [] for _ in slots ] for _ in days]
            
            for slot_idx, slot_name in enumerate(slots):
                row_idx = slot_idx + 3
                for day_idx, day_name in enumerate(days):
                    col_idx = day_idx + 2 
                    cell_val = ws.cell(row=row_idx, column=col_idx).value
                    if not cell_val or str(cell_val).strip() == "-": continue
                        
                    blocks = str(cell_val).split('===')
                    for block in blocks:
                        lines = [line.strip() for line in block.strip().split('\n') if line.strip()]
                        lec = {"name": "", "teacher_name": "", "room": "", "level": level_name}
                        
                        for i, line in enumerate(lines):
                            if ':' in line:
                                key_part = line.split(':', 1)[0].strip()
                                value_part = ""
                                
                                if i + 1 < len(lines) and ':' not in lines[i+1]:
                                    value_part = lines[i+1].strip()
                                
                                if 'مادة' in key_part or 'Course' in key_part: 
                                    lec["name"] = value_part
                                elif 'أستاذ' in key_part or 'Professor' in key_part: 
                                    lec["teacher_name"] = value_part
                                elif 'قاعة' in key_part or 'Room' in key_part: 
                                    lec["room"] = value_part
                                
                        if lec["name"]: 
                            grid[day_idx][slot_idx].append(lec)
                            t_name = lec["teacher_name"]
                            if t_name and t_name != "None":
                                if t_name not in new_prof_schedules:
                                    new_prof_schedules[t_name] = [[ [] for _ in slots ] for _ in days]
                                new_prof_schedules[t_name][day_idx][slot_idx].append(lec)
                                
            # نهاية حلقة بناء مستوى معين
            new_schedule[level_name] = grid
            
        # ⬅️ تأكد من أن هذا الجزء خارج حلقة (for sheet_name in wb.sheetnames)
        # ✨ جلب جميع القاعات من قاعدة البيانات بطريقة SQLAlchemy الآمنة للسحابة
        tenant_id = session.get('tenant_id')
        # ربط المحاضرات بموادها (المعرّف، نوع القاعة...) وحفظ الجدول المستورد كنتيجة حالية
        _restore_imported_lectures(new_schedule, tenant_id)
        _save_schedule_result(tenant_id, new_schedule, _('استيراد الجداول من Excel'))
        all_rooms = [r.name for r in Room.query.filter_by(tenant_id=tenant_id).all()]

        # ✨ حساب القاعات الفارغة المحدثة للجدول الشبكي
        free_rooms = [[ [] for _ in slots ] for _ in days]
        for d_idx in range(len(days)):
            for s_idx in range(len(slots)):
                busy_rooms = set()
                for grid_level in new_schedule.values():
                    if d_idx < len(grid_level) and s_idx < len(grid_level[d_idx]):
                        for lec in grid_level[d_idx][s_idx]:
                            rm = lec.get('room')
                            if rm and rm not in ["None", "بدون قاعة", "", "-"]:
                                busy_rooms.add(rm.strip())
                
                for r_name in all_rooms:
                    if r_name.strip() not in busy_rooms:
                        free_rooms[d_idx][s_idx].append(r_name)
        
        return jsonify({
            "success": True, 
            "schedule": new_schedule, 
            "prof_schedules": new_prof_schedules,
            "free_rooms": free_rooms
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": _("فشل في قراءة ملف الإكسل. تأكد من عدم تغيير هيكل الملف. التفاصيل: {error}").format(error=public_error(e))}), 500

# ================= مهام الخلفية (Celery Tasks) =================

@celery_app.task
def background_generation_task(tenant_id, strict_hierarchy, algorithms, algo_settings, user_lang='ar'):
    # ✨ 1. استيراد المترجم الخلفي الآمن ليعمل داخل هذه المهمة فقط!
    from app.services.algorithms import _ 
    
    # ✨ 2. تفعيل المترجم المستقل قبل أي شيء آخر
    set_algorithm_language(user_lang)
    
    log_q = get_log_queue(tenant_id)
    scheduling_state = SchedulingStateProxy(tenant_id)
    from flask import current_app as app 
    
    try:
        # الآن هذه الرسالة ستُترجم وتُطبع بأمان تام دون انهيار
        log_q.put(_("🚀 بدء جلب البيانات من قاعدة البيانات السحابية المعزولة..."))
        
        # قراءة البيانات والقيود من مصدر واحد مشترك مع أداة الضغط والدومينو
        with app.app_context():
            ctx = load_teaching_context(tenant_id)

        if not ctx['structure_data']:
            # ✨ ترجمة رسالة الخطأ
            raise Exception(_("لم يتم إعداد هيكل الجدول (المرحلة 4)."))

        (teachers, rooms_data, levels, all_lectures, lectures_by_teacher_map, days, slots, day_to_idx, rules_grid,
         identifiers_by_level, teacher_constraints, special_constraints, saturday_teachers, last_slot_restrictions,
         distribution_rule_type, max_sessions_per_day, consecutive_large_hall_rule, globally_unavailable_slots,
         level_specific_large_rooms, specific_small_room_assignments, teacher_pairs, non_sharing_teacher_pairs,
         constraint_severities) = (ctx[k] for k in ['teachers', 'rooms_data', 'levels', 'all_lectures', 'lectures_by_teacher_map', 'days', 'slots', 'day_to_idx', 'rules_grid', 'identifiers_by_level', 'teacher_constraints', 'special_constraints', 'saturday_teachers', 'last_slot_restrictions', 'distribution_rule_type', 'max_sessions_per_day', 'consecutive_large_hall_rule', 'globally_unavailable_slots', 'level_specific_large_rooms', 'specific_small_room_assignments', 'teacher_pairs', 'non_sharing_teacher_pairs', 'constraint_severities'])
        conditions_data = ctx['conditions_data']
        prefer_morning_slots = constraint_severities['prefer_morning'] != 'disabled'
        
        # ✨ ترجمة السجل
        log_q.put(_("✅ تمت قراءة ومعالجة جميع البيانات والقيود بنجاح!"))
        # 🔍 فحص ما قبل التوليد: ما لا يمكن تحقيقه بالإعدادات الحالية
        try:
            from app.services.teaching_context import teaching_pre_check
            checks = teaching_pre_check(ctx, _)
        except Exception:
            checks = []
        if checks:
            log_q.put(_("🔍 فحص ما قبل التوليد (ما لا يمكن تحقيقه كله بالإعدادات الحالية):"))
            for _level, text in checks:
                log_q.put(text)
        time.sleep(0.5)

        lns_iterations = int(algo_settings.get('lns_iterations', 500))
        lns_ruin_factor = float(algo_settings.get('lns_ruin_factor', 20)) / 100.0 
        vns_iterations = int(algo_settings.get('vns_iterations', 300))
        vns_k_max = int(algo_settings.get('vns_k_max', 5))
        lns_stagnation = int(algo_settings.get('lns_stagnation_threshold', 15))
        vns_stagnation = int(algo_settings.get('vns_stagnation_threshold', 15))

        domino_teachers_ids = conditions_data.get('domino_teachers', [])
        domino_teacher_names = []
        for t_id in domino_teachers_ids:
            matched_name = next((t['name'] for t in teachers if str(t['id']) == str(t_id)), None)
            if matched_name: domino_teacher_names.append(matched_name)

        # الفترات الأساسية لحصص المدرجات: الخانات التي يسمح فيها هيكل الجدول بالمدرج (كما في LNS وVNS).
        # تفضيل الصباح لا يُفرض هنا: له قيد «تفضيل الحصص الصباحية» في الشروط
        primary_slots = []
        reserve_slots = []
        for d_idx in range(len(days)):
            for s_idx in range(len(slots)):
                if any(rule.get('rule_type') == 'SPECIFIC_LARGE_HALL' for rule in rules_grid[d_idx][s_idx]):
                    primary_slots.append((d_idx, s_idx))
                else:
                    reserve_slots.append((d_idx, s_idx))

        # ✨ ترجمة السجل
        log_q.put(_("\n🚀 جاري بناء الجدول المبدئي السريع (الطماعة)..."))
        
        current_solution, final_failures = run_greedy_search_for_best_result(
            log_q=log_q, 
            # الأصعب أولاً: أساتذة الأيام المحددة، المدرجات، الأعباء الكبيرة
            lectures_sorted=sorted(all_lectures, key=lambda lec: calculate_lecture_difficulty(
                lec, lectures_by_teacher_map.get(lec.get('teacher_name'), []), special_constraints, teacher_constraints),
                reverse=True),
            days=days, slots=slots, rules_grid=rules_grid, rooms_data=rooms_data, 
            teachers=teachers, all_levels=levels,
            teacher_constraints=teacher_constraints, globally_unavailable_slots=globally_unavailable_slots, 
            special_constraints=special_constraints,
            primary_slots=primary_slots, reserve_slots=reserve_slots, identifiers_by_level=identifiers_by_level, 
            prioritize_primary=True,
            saturday_teachers=saturday_teachers, day_to_idx=day_to_idx, level_specific_large_rooms=level_specific_large_rooms,
            specific_small_room_assignments=specific_small_room_assignments, consecutive_large_hall_rule=consecutive_large_hall_rule, 
            prefer_morning_slots=prefer_morning_slots,
            lectures_by_teacher_map=lectures_by_teacher_map, distribution_rule_type=distribution_rule_type, 
            teacher_pairs=teacher_pairs, constraint_severities=constraint_severities, 
            non_sharing_teacher_pairs=non_sharing_teacher_pairs,
            base_initial_schedule=None
        )
        
        # ✨ ترجمة مع تنسيق المتغير
        log_q.put(_("✅ تم بناء الجدول المبدئي بنجاح! (باقي {count} أخطاء مرنة)").format(count=len(final_failures)))
            
        stopped_by_user = False
        try:
            if "lns" in algorithms and not scheduling_state.get('should_stop'):
                # ✨ ترجمة السجل
                log_q.put(_("\n=== 🌪️ بدء البحث الجواري الواسع (LNS) بتكرارات: {iterations} وتخريب: {ruin_factor}% ===").format(iterations=lns_iterations, ruin_factor=lns_ruin_factor*100))
            
                current_solution, final_cost, final_failures = run_large_neighborhood_search(
                    log_q, all_lectures, days, slots, rooms_data, teachers, levels, 
                    identifiers_by_level, special_constraints, teacher_constraints, distribution_rule_type, 
                    lectures_by_teacher_map, globally_unavailable_slots, saturday_teachers, teacher_pairs, 
                    day_to_idx, rules_grid, max_iterations=lns_iterations, ruin_factor=lns_ruin_factor, prioritize_primary=True,
                    mutation_hard_intensity=algo_settings.get('mutation_hard_intensity', 4), 
                    mutation_soft_probability=algo_settings.get('mutation_soft_probability', 0.5),
                    scheduling_state=scheduling_state, last_slot_restrictions=last_slot_restrictions, 
                    level_specific_large_rooms=level_specific_large_rooms, specific_small_room_assignments=specific_small_room_assignments, 
                    constraint_severities=constraint_severities, initial_solution=current_solution, 
                    max_sessions_per_day=max_sessions_per_day, consecutive_large_hall_rule=consecutive_large_hall_rule, 
                    progress_channel=scheduling_state, prefer_morning_slots=prefer_morning_slots, 
                    use_strict_hierarchy=strict_hierarchy, non_sharing_teacher_pairs=non_sharing_teacher_pairs,
                    lns_stagnation_threshold=lns_stagnation
                )
            
            if "vns" in algorithms and not scheduling_state.get('should_stop'):
                # ✨ ترجمة السجل
                log_q.put(_("\n=== 🌊 بدء البحث الجواري المتغير (VNS) بتكرارات: {iterations} وجوار أقصى: {k_max} ===").format(iterations=vns_iterations, k_max=vns_k_max))
            
                current_solution, final_cost, final_failures = run_variable_neighborhood_search(
                    log_q, all_lectures, days, slots, rooms_data, teachers, levels,
                    identifiers_by_level, special_constraints, teacher_constraints, distribution_rule_type,
                    lectures_by_teacher_map, globally_unavailable_slots, saturday_teachers, teacher_pairs,
                    day_to_idx, rules_grid, max_iterations=vns_iterations, k_max=vns_k_max, prioritize_primary=True,
                    mutation_hard_intensity=algo_settings.get('mutation_hard_intensity', 4), 
                    mutation_soft_probability=algo_settings.get('mutation_soft_probability', 0.5),
                    scheduling_state=scheduling_state, last_slot_restrictions=last_slot_restrictions, 
                    level_specific_large_rooms=level_specific_large_rooms, specific_small_room_assignments=specific_small_room_assignments, 
                    constraint_severities=constraint_severities, algorithm_settings={'vns_local_search_iterations': 10}, 
                    initial_solution=current_solution, max_sessions_per_day=max_sessions_per_day, 
                    consecutive_large_hall_rule=consecutive_large_hall_rule, progress_channel=scheduling_state, 
                    prefer_morning_slots=prefer_morning_slots, use_strict_hierarchy=strict_hierarchy, non_sharing_teacher_pairs=non_sharing_teacher_pairs,
                    vns_stagnation_threshold=vns_stagnation
                )
        except StopByUserException:
            stopped_by_user = True

        if stopped_by_user or scheduling_state.get('should_stop'):
            # عند الإيقاف: نعرض أفضل حل وُجد حتى الآن بدل ضياع النتيجة
            if scheduling_state.best_solution is not None:
                current_solution = scheduling_state.best_solution
            _fit, final_failures = calculate_fitness(
                current_solution, all_lectures, days, slots, teachers, rooms_data, levels,
                identifiers_by_level, special_constraints, teacher_constraints, distribution_rule_type,
                lectures_by_teacher_map, globally_unavailable_slots, saturday_teachers, teacher_pairs,
                day_to_idx, rules_grid, last_slot_restrictions, level_specific_large_rooms,
                specific_small_room_assignments, constraint_severities, use_strict_hierarchy=False,
                max_sessions_per_day=max_sessions_per_day, consecutive_large_hall_rule=consecutive_large_hall_rule,
                prefer_morning_slots=prefer_morning_slots, non_sharing_teacher_pairs=non_sharing_teacher_pairs)
            log_q.put(_("\n🛑 تم إيقاف البحث بطلبك. يُعرض أفضل حل وُجد حتى لحظة الإيقاف."))
        else:
            # ✨ ترجمة السجل
            log_q.put(_("\n✅ تم الانتهاء من جميع الخوارزميات بنجاح!"))

        # المواد غير المسندة لأستاذ لا تدخل في حساب خوارزميات التحسين (LNS/VNS)،
        # فنعيد إدراجها في التقرير حتى لا تختفي من النتائج دون تنبيه
        unassigned_reason = _("المادة غير مسندة لأستاذ")
        scheduled_ids = {lec.get('id') for grid in (current_solution or {}).values()
                         for day in grid for slot in day for lec in slot}
        reported_names = {f.get('course_name') for f in final_failures}
        for lec in all_lectures:
            if (not lec.get('teacher_name') and lec.get('id') not in scheduled_ids
                    and lec.get('name') not in reported_names):
                final_failures.append({"course_name": lec.get('name'), "teacher_name": None, "reason": unassigned_reason})

        if final_failures:
            log_q.put("\n" + "="*50)
            # ✨ ترجمة السجل
            log_q.put(_("📊 تقرير الأخطاء المتبقية في الجدول النهائي:"))
            log_q.put("="*50)
            
            missing = [f for f in final_failures if f.get('penalty', 0) >= 1000 and f.get('teacher_name')] 
            hard = [f for f in final_failures if 100 <= f.get('penalty', 0) < 1000] 
            soft = [f for f in final_failures if 0 < f.get('penalty', 0) < 100] 
            unassigned = [f for f in final_failures if not f.get('teacher_name') and f.get('reason') == unassigned_reason]

            if unassigned:
                log_q.put(_("📌 مواد غير مسندة لأستاذ (لا يمكن جدولتها قبل إسنادها): {count}").format(count=len(unassigned)))
                for f in unassigned[:10]: log_q.put(f"  - {f.get('course_name')}")
                if len(unassigned) > 10: log_q.put(_("  ... والمزيد"))
            
            if missing:
                log_q.put(_("❌ المواد غير المجدولة (نقص): {count}").format(count=len(missing)))
                for f in missing[:10]: log_q.put(_("  - {course} ({teacher}): {reason}").format(course=f.get('course_name'), teacher=f.get('teacher_name'), reason=f.get('reason')))
                if len(missing) > 10: log_q.put(_("  ... والمزيد"))
            
            if hard:
                log_q.put(_("\n🚫 الأخطاء الصارمة (تعارضات قوية): {count}").format(count=len(hard)))
                for f in hard[:10]: log_q.put(_("  - {course} ({teacher}): {reason}").format(course=f.get('course_name'), teacher=f.get('teacher_name'), reason=f.get('reason')))
                if len(hard) > 10: log_q.put(_("  ... والمزيد"))
                
            if soft:
                log_q.put(_("\n⚠️ الأخطاء المرنة (تفضيلات لم تتحقق): {count}").format(count=len(soft)))
                for f in soft[:10]: log_q.put(_("  - {course} ({teacher}): {reason}").format(course=f.get('course_name'), teacher=f.get('teacher_name'), reason=f.get('reason')))
                if len(soft) > 10: log_q.put(_("  ... والمزيد"))
                
            log_q.put("="*50 + "\n")
        else:
            # ✨ ترجمة السجل
            log_q.put(_("\n🎉 الجدول مثالي! لا توجد أي أخطاء متبقية."))

        # ✨ ترجمة السجل
        log_q.put(_("جاري تجهيز ملفات التصدير (جداول الأساتذة والقاعات)..."))
        
        prof_schedules = {t['name']: [[[] for _ in slots] for _ in days] for t in teachers}
        free_rooms = [[[] for _ in slots] for _ in days]
        
        if current_solution:
            for level, grid in current_solution.items():
                for d, day in enumerate(grid):
                    for s, slot in enumerate(day):
                        for lec in slot:
                            t_name = lec.get('teacher_name')
                            if t_name and t_name in prof_schedules:
                                lec_copy = lec.copy()
                                lec_copy['level'] = level
                                prof_schedules[t_name][d][s].append(lec_copy)
            
            for d in range(len(days)):
                for s in range(len(slots)):
                    busy_rooms = set()
                    for level, grid in current_solution.items():
                        for lec in grid[d][s]:
                            if lec.get('room'): busy_rooms.add(lec['room'])
                    
                    for r in rooms_data:
                        if r['name'] not in busy_rooms:
                            free_rooms[d][s].append(r['name'])
                            
        prof_schedules = {p: g for p, g in prof_schedules.items() if any(lec for day in g for slot in day for lec in slot)}

        final_result = {
            "schedule": current_solution if current_solution else {},
            "prof_schedules": prof_schedules, 
            "free_rooms": free_rooms,         
            "days": days,
            "slots": slots,
            "final_failures": final_failures,        
            "total_lectures": len(all_lectures)      
        }
        
        # حفظ النتيجة في قاعدة البيانات للسماح بنشرها للأساتذة لاحقاً
        with app.app_context():
            _save_schedule_result(tenant_id, current_solution, _('توليد جديد'))

        log_q.put(f"DONE{json.dumps(final_result)}")

    except StopByUserException:
        # ✨ التقاط آمن لحالة الإيقاف اليدوي دون طباعة أي خطأ أو Traceback
        log_q.put(_("\n🛑 تم إيقاف عملية التوزيع بأمان بناءً على طلبك."))
    except Exception as e:
        # ✨ ترجمة رسالة الخطأ الحقيقية في التوزيع
        log_q.put(_("\n❌ حدث خطأ فادح أثناء التوزيع:\n{error}").format(error=public_error(e)))
        log_q.put(traceback.format_exc())
    finally:
        log_q.set_running(False)

@celery_app.task
def background_refinement_task(tenant_id, current_schedule, refinement_level, selected_teachers, max_victims=4, user_lang='ar', avoid_gaps=False):
    # ✨ 1. استيراد المترجم الخلفي الآمن محلياً
    from app.services.algorithms import _ 
    
    # ✨ 2. تفعيل المترجم المستقل
    set_algorithm_language(user_lang)
    
    log_q = get_log_queue(tenant_id)
    scheduling_state = SchedulingStateProxy(tenant_id)
    from flask import current_app as app

    try:
        # ستعمل بأمان وتُترجم الرسالة
        log_q.put(_("\n🚀 بدء عملية ضغط وتحسين جداول الأساتذة (سد الفجوات)..."))
        
        # قراءة البيانات والقيود من المصدر نفسه الذي يستعمله التوليد (ومنها اليوم المقيَّد)
        with app.app_context():
            ctx = load_teaching_context(tenant_id)
        (teachers, rooms_data, levels, all_lectures, lectures_by_teacher_map, days, slots, day_to_idx, rules_grid,
         identifiers_by_level, teacher_constraints, special_constraints, saturday_teachers, last_slot_restrictions,
         distribution_rule_type, max_sessions_per_day, consecutive_large_hall_rule, globally_unavailable_slots,
         level_specific_large_rooms, specific_small_room_assignments, teacher_pairs, non_sharing_teacher_pairs,
         constraint_severities) = (ctx[k] for k in ['teachers', 'rooms_data', 'levels', 'all_lectures', 'lectures_by_teacher_map', 'days', 'slots', 'day_to_idx', 'rules_grid', 'identifiers_by_level', 'teacher_constraints', 'special_constraints', 'saturday_teachers', 'last_slot_restrictions', 'distribution_rule_type', 'max_sessions_per_day', 'consecutive_large_hall_rule', 'globally_unavailable_slots', 'level_specific_large_rooms', 'specific_small_room_assignments', 'teacher_pairs', 'non_sharing_teacher_pairs', 'constraint_severities'])
        conditions_data = ctx['conditions_data']

        if constraint_severities.get('prefer_morning') == 'disabled':
            constraint_severities['prefer_morning'] = 'low'

        actual_selected_names = []
        if selected_teachers and len(selected_teachers) > 0:
            for st in selected_teachers:
                matched_name = next((t['name'] for t in teachers if str(t['id']) == str(st)), None)
                if matched_name:
                    actual_selected_names.append(matched_name)
                else:
                    actual_selected_names.append(st)
        else:
            actual_selected_names = [t['name'] for t in teachers]

        # تشغيل دالة التحسين
        refined_schedule, refinement_log = refine_and_compact_schedule(
            initial_schedule=current_schedule, log_q=log_q, 
            selected_teachers=actual_selected_names, 
            all_lectures=all_lectures, days=days, slots=slots, rooms_data=rooms_data, teachers=teachers, all_levels=levels, 
            identifiers_by_level=identifiers_by_level, special_constraints=special_constraints, teacher_constraints=teacher_constraints, distribution_rule_type=distribution_rule_type,
            lectures_by_teacher_map=lectures_by_teacher_map, globally_unavailable_slots=globally_unavailable_slots, saturday_teachers=saturday_teachers, teacher_pairs=teacher_pairs,
            day_to_idx=day_to_idx, rules_grid=rules_grid, last_slot_restrictions=last_slot_restrictions, level_specific_large_rooms=level_specific_large_rooms,
            specific_small_room_assignments=specific_small_room_assignments, constraint_severities=constraint_severities, max_sessions_per_day=max_sessions_per_day, 
            consecutive_large_hall_rule=consecutive_large_hall_rule, prefer_morning_slots=True, non_sharing_teacher_pairs=non_sharing_teacher_pairs, 
            refinement_level=refinement_level, max_victims=max_victims, avoid_gaps=avoid_gaps
        )

        prof_schedules = {t['name']: [[[] for _ in slots] for _ in days] for t in teachers}
        free_rooms = [[[] for _ in slots] for _ in days]
        
        for level_name, grid in refined_schedule.items():
            for d, day_slots in enumerate(grid):
                for s, slot_lectures in enumerate(day_slots):
                    for lec in slot_lectures:
                        t_name = lec.get('teacher_name')
                        if t_name and t_name in prof_schedules:
                            lec_copy = lec.copy()
                            lec_copy['level'] = level_name
                            prof_schedules[t_name][d][s].append(lec_copy)

        for d in range(len(days)):
            for s in range(len(slots)):
                busy_rooms = set()
                for grid in refined_schedule.values():
                    for lec in grid[d][s]:
                        if lec.get('room'): busy_rooms.add(lec['room'])
                for r in rooms_data:
                    if r['name'] not in busy_rooms:
                        free_rooms[d][s].append(r['name'])
                        
        prof_schedules = {p: g for p, g in prof_schedules.items() if any(lec for day in g for slot in day for lec in slot)}

        # تقرير الأخطاء الباقية بعد الضغط (كان يُرسل فارغاً فتبدو النتيجة مثالية دائماً)
        _fit, refined_failures = calculate_fitness(
            refined_schedule, all_lectures, days, slots, teachers, rooms_data, levels,
            identifiers_by_level, special_constraints, teacher_constraints, distribution_rule_type,
            lectures_by_teacher_map, globally_unavailable_slots, saturday_teachers, teacher_pairs,
            day_to_idx, rules_grid, last_slot_restrictions, level_specific_large_rooms,
            specific_small_room_assignments, constraint_severities, use_strict_hierarchy=False,
            max_sessions_per_day=max_sessions_per_day, consecutive_large_hall_rule=consecutive_large_hall_rule,
            prefer_morning_slots=False, non_sharing_teacher_pairs=non_sharing_teacher_pairs)

        final_result = {
            "schedule": refined_schedule,
            "prof_schedules": prof_schedules,
            "free_rooms": free_rooms,
            "days": days,
            "slots": slots,
            "final_failures": refined_failures,
            "total_lectures": len(all_lectures)
        }
        
        # حفظ النتيجة المهذبة
        with app.app_context():
            _save_schedule_result(tenant_id, refined_schedule, _('تحسين الجدول'))

        log_q.put(f"DONE{json.dumps(final_result)}")

    except Exception as e:
        # ✨ ترجمة رسالة الخطأ في التحسين
        log_q.put(_("\n❌ حدث خطأ أثناء التحسين:\n{error}").format(error=public_error(e)))
        log_q.put(traceback.format_exc())
    finally:
        log_q.set_running(False)




@generation_bp.route('/api/activate_domino', methods=['POST'])
def api_activate_domino():
    tenant_id = session.get('tenant_id')
    user_lang = session.get('lang', 'ar') # ✨ التقاط اللغة
    if not tenant_id: 
        # ✨ ترجمة
        return jsonify({"error": _("غير مصرح")}), 403
        
    # ✨ حماية المسار: التحقق من أن الميزة مفعلة مركزياً
    if not current_app.config.get('ENABLE_DOMINO_FEATURE'):
        # ✨ ترجمة
        return jsonify({"error": _("ميزة خوارزمية الدومينو غير مفعلة في هذه النسخة.")}), 403
        
    data = request.json or {}
    current_schedule = data.get('schedule')
    if not current_schedule:
        # ✨ ترجمة
        return jsonify({"error": _("الجدول غير موجود. يرجى التأكد من توليد الجدول أولاً.")}), 400

    # الدومينو يشارك التوليد سجلّه: تشغيله أثناء توليد يمسح سجل التوليد ويخلط النتيجتين
    if get_log_queue(tenant_id).is_running():
        return jsonify({"error": _("عملية التوزيع تعمل حالياً في قسمك.")}), 400

    from app.services.domino_algorithm import background_activate_domino_task
    
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=background_activate_domino_task,
        args=(app, tenant_id, current_schedule, user_lang)
    )
    thread.daemon = True
    thread.start()

    # ✨ ترجمة
    return jsonify({"message": _("تم بدء تفعيل الدومينو بنجاح")})

@generation_bp.route('/api/compress_domino', methods=['POST'])
def api_compress_domino():
    tenant_id = session.get('tenant_id')
    user_lang = session.get('lang', 'ar') # ✨ التقاط اللغة
    if not tenant_id: 
        # ✨ ترجمة
        return jsonify({"error": _("غير مصرح")}), 403
        
    # ✨ حماية المسار: التحقق من أن الميزة مفعلة مركزياً
    if not current_app.config.get('ENABLE_DOMINO_FEATURE'):
        # ✨ ترجمة
        return jsonify({"error": _("ميزة خوارزمية الدومينو غير مفعلة في هذه النسخة.")}), 403
        
    data = request.json or {}
    current_schedule = data.get('schedule')
    if not current_schedule:
        # ✨ ترجمة
        return jsonify({"error": _("الجدول غير موجود. يرجى التأكد من توليد الجدول أولاً.")}), 400

    # الدومينو يشارك التوليد سجلّه: تشغيله أثناء توليد يمسح سجل التوليد ويخلط النتيجتين
    if get_log_queue(tenant_id).is_running():
        return jsonify({"error": _("عملية التوزيع تعمل حالياً في قسمك.")}), 400

    from app.services.domino_algorithm import background_compress_domino_task
    
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=background_compress_domino_task,
        args=(app, tenant_id, current_schedule, user_lang)
    )
    thread.daemon = True
    thread.start()

    # ✨ ترجمة
    return jsonify({"message": _("تم بدء تجميع الدومينو بنجاح")})

# 3. مسار استيراد القائمة الشاملة (النسخة النهائية والدائمة للسحابة)
@generation_bp.route('/api/import_comprehensive_excel', methods=['POST'])
def import_comprehensive_excel():
    from flask_babel import _  # تأكد من استيراد دالة الترجمة
    
    # ✨ 1. التغليف الأمني
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({"error": _("غير مصرح بالدخول أو انتهت الجلسة")}), 403

    if 'file' not in request.files:
        return jsonify({"error": _("لم يتم إرسال أي ملف")}), 400
        
    file = request.files['file']
    
    # محاولة قراءة الأيام والفترات من الواجهة
    days = json.loads(request.form.get('days', '[]'))
    slots = json.loads(request.form.get('slots', '[]'))
    
    # ✨ الاتصال بالقاعدة باستخدام SQLAlchemy
    if not days or not slots:
        struct_setting = Setting.query.filter_by(key='schedule_structure', tenant_id=tenant_id).first()
        if struct_setting and struct_setting.value:
            from app.services.teaching_context import structure_days_slots
            days, slots = structure_days_slots(json.loads(struct_setting.value))
    
    if not days or not slots:
        return jsonify({"error": _("لم يتم العثور على هيكل الأيام والحصص. يرجى إعداده في المرحلة 4 أولاً.")}), 400

    all_rooms = [r.name for r in Room.query.filter_by(tenant_id=tenant_id).all()]

    # ✨ 2. قاموس الترجمة العكسية (لتحويل الإنجليزي/الفرنسي إلى عربي لقاعدة البيانات)
    reverse_days_map = {
        'Sunday': 'الأحد', 'Dimanche': 'الأحد',
        'Monday': 'الإثنين', 'Lundi': 'الإثنين', 'الاثنين': 'الإثنين',
        'Tuesday': 'الثلاثاء', 'Mardi': 'الثلاثاء',
        'Wednesday': 'الأربعاء', 'Mercredi': 'الأربعاء',
        'Thursday': 'الخميس', 'Jeudi': 'الخميس',
        'Friday': 'الجمعة', 'Vendredi': 'الجمعة',
        'Saturday': 'السبت', 'Samedi': 'السبت'
    }
    ignore_texts = ["None", "بدون أستاذ", "بدون قاعة", "-", "", "No Teacher", "Sans Professeur", "No Room", "Sans Salle"]

    # ✨ 3. تغليف الأخطاء (Try-Except)
    try:
        import openpyxl
        wb = openpyxl.load_workbook(file)
        new_schedule = {}
        new_prof_schedules = {}
        
        # اسم الورقة قد يكون مقتطعاً (31 حرفاً) أو معدّلاً: نعيده إلى اسم المستوى الحقيقي
        db_levels = [l.name for l in Level.query.filter_by(tenant_id=tenant_id).all()]
        for sheet_name in wb.sheetnames:
            if sheet_name in ["فارغ", "Empty", "Vide"]: continue
            ws = wb[sheet_name]
            level_name = sheet_name
            level_col = ws.cell(row=2, column=7).value   # عمود «المستوى» في الملفات المصدَّرة حديثاً
            if level_col and str(level_col).strip() not in ignore_texts:
                level_name = str(level_col).strip()
            elif sheet_name not in db_levels:
                level_name = next((l for l in db_levels if _sheet_safe(l) == sheet_name), sheet_name)
            
            grid = [[ [] for _ in slots ] for _ in days]
            
            for row_idx in range(2, ws.max_row + 1):
                raw_day = str(ws.cell(row=row_idx, column=1).value).strip()      
                slot_name = str(ws.cell(row=row_idx, column=2).value).strip()     
                teacher_name = str(ws.cell(row=row_idx, column=3).value).strip()  
                course_name = str(ws.cell(row=row_idx, column=4).value).strip()   
                course_type = str(ws.cell(row=row_idx, column=5).value).strip()   
                room_name = str(ws.cell(row=row_idx, column=6).value).strip()     
                
                if raw_day in ignore_texts: continue
                
                # إرجاع اليوم إلى أصله العربي للمطابقة
                day_name = reverse_days_map.get(raw_day, raw_day)
                    
                if day_name in days and slot_name in slots:
                    day_idx = days.index(day_name)
                    slot_idx = slots.index(slot_name)
                    
                    # استرجاع نوع المادة من جميع اللغات
                    nature_tag = "[أم]"
                    if course_type in ["محاضرة", "Lecture", "Cours"]: nature_tag = "[مح]"
                    elif course_type in ["أعمال تطبيقية", "TP"]: nature_tag = "[أت]"
                    
                    full_course_name = f"{course_name} {nature_tag}"
                    
                    if teacher_name in ignore_texts: teacher_name = ""
                    if room_name in ignore_texts: room_name = ""
                    
                    lec = {
                        "name": full_course_name,
                        "teacher_name": teacher_name,
                        "room": room_name,
                        "level": level_name,
                        "type": course_type
                    }
                    
                    grid[day_idx][slot_idx].append(lec)
                    
                    if teacher_name:
                        if teacher_name not in new_prof_schedules:
                            new_prof_schedules[teacher_name] = [[ [] for _ in slots ] for _ in days]
                        new_prof_schedules[teacher_name][day_idx][slot_idx].append(lec)
            
            new_schedule[level_name] = grid

        _restore_imported_lectures(new_schedule, tenant_id)
        _save_schedule_result(tenant_id, new_schedule, _('استيراد القائمة الشاملة من Excel'))
            
        # حساب القاعات الفارغة المحدثة
        free_rooms = [[ [] for _ in slots ] for _ in days]
        for d_idx in range(len(days)):
            for s_idx in range(len(slots)):
                busy_rooms = set()
                for grid_level in new_schedule.values():
                    if d_idx < len(grid_level) and s_idx < len(grid_level[d_idx]):
                        for lec in grid_level[d_idx][s_idx]:
                            rm = lec.get('room')
                            if rm and rm not in ignore_texts:
                                busy_rooms.add(rm.strip())
                
                for r_name in all_rooms:
                    if r_name.strip() not in busy_rooms:
                        free_rooms[d_idx][s_idx].append(r_name)
        
        return jsonify({
            "success": True, 
            "schedule": new_schedule, 
            "prof_schedules": new_prof_schedules,
            "free_rooms": free_rooms
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": _("فشل في قراءة ملف الإكسل الشامل. التفاصيل: {error}").format(error=public_error(e))}), 500