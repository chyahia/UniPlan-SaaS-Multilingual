# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
from flask import Blueprint, request, jsonify, Response, session
from app.errors import public_error  # تسجيل الخطأ ورسالة آمنة للمستخدم
import json
import uuid
import random
from collections import defaultdict, Counter
from flask_babel import _

# استدعاء نماذج قاعدة البيانات السحابية الخاصة بالامتحانات
from app.database import db, ExamSetting, ExamTeacher, ExamSubject, ExamLevel, ExamRoom, ExamDay

# 🌟 استدعاء خوارزميات الامتحانات
from app.services.exams_algorithms import (
    _run_initial_subject_placement, run_subject_optimization_phase, clean_string_for_matching,
    complete_schedule_with_guards, run_unified_lns_optimizer,
    run_large_neighborhood_search, run_variable_neighborhood_search,
    desperation_repair_pass, calculate_cost, format_cost_tuple, generate_violation_report,
    build_date_map, named_targets, professor_reductions, reduce_pattern, reduced_targets,
    target_adjustment_note, improve_owner_guarding, soft_weights, improve_soft_notes, pre_generation_check
)

# 🌟 استدعاء أدوات السحابة (Celery و Redis)
# 🌟 استدعاء أدوات السحابة (Celery)
from app.celery_setup import celery_app
import threading

exams_generation_bp = Blueprint('exams_generation', __name__)

# ✨ الدالة الذكية (المحوّل) لاختيار مسار الذاكرة أو مسار السحابة
def get_log_queue(tenant_id):
    from flask import current_app
    if current_app.config.get('APP_MODE') == 'desktop':
        from app.memory_logger import MemoryLogQueue
        return MemoryLogQueue(tenant_id)
    else:
        from app.redis_logger import RedisLogQueue
        return RedisLogQueue(tenant_id)

# ==============================================================
# 🛠️ دوال مساعدة لحساب التوازن (تبقى كما هي لأنها دوال رياضية)
# ==============================================================
def calculate_balanced_distribution(total_large, total_other, num_profs, w_large, w_other):
    if num_profs == 0: return []
    total_workload = (total_large * w_large) + (total_other * w_other)
    target_workload = total_workload / num_profs
    
    distribution = []
    base_large = total_large // num_profs
    remainder_large = total_large % num_profs
    
    for i in range(num_profs):
        large_count = base_large + 1 if i < remainder_large else base_large
        rem_workload = target_workload - (large_count * w_large)
        other_count = max(0, round(rem_workload / w_other))
        distribution.append({
            'large': large_count, 
            'other': other_count, 
            'total_workload': (large_count * w_large) + (other_count * w_other)
        })
    return distribution

def generate_balance_report(prof_stats, prof_targets):
    patterns = defaultdict(int)
    for stats in prof_stats.values():
        patterns[(stats['large'], stats['other'])] += 1
        
    target_patterns = defaultdict(int)
    if prof_targets:
        for target in prof_targets.values():
            target_patterns[(target['large'], target['other'])] += 1

    report_details = []
    all_keys = sorted(list(set(patterns.keys()) | set(target_patterns.keys())))
    total_deviation = 0
    
    for key in all_keys:
        actual = patterns.get(key, 0)
        target = target_patterns.get(key, 0)
        deviation = actual - target
        total_deviation += abs(deviation)
        report_details.append({
            'large_count': key[0], 
            'other_count': key[1], 
            'target_count': target, 
            'actual_count': actual, 
            'deviation': deviation
        })

    balance_score = max(0, 100 - (total_deviation * 2))
    return {'details': report_details, 'balance_score': round(balance_score)}

# ==============================================================
# 🌟 كائن ذكي يحاكي (stop_event) للخوارزميات لتقرأ الإيقاف من السحابة
# ==============================================================
class StopEventProxy:
    def __init__(self, tenant_id):
        self.log_q = get_log_queue(tenant_id)
    def is_set(self):
        return self.log_q.should_stop()
    def set(self):
        self.log_q.set_stop_flag(True)
    def clear(self):
        self.log_q.set_stop_flag(False)

# ==============================================================
# 🌐 مسارات الواجهة الأمامية (API) الخاصة بتوليد الامتحانات
# ==============================================================

from flask import Response, stream_with_context

@exams_generation_bp.route('/exams/api/stream-logs')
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
                    yield f"data: {msg}\n\n"
                last_idx += len(logs)
            else:
                # 🚀 نبضة الحياة (Heartbeat): 
                # إرسال تعليق فارغ لا يظهر في الواجهة لكنه يمنع المتصفح من قطع الاتصال (Timeout)
                yield ": heartbeat\n\n"
            
            # 🛡️ التعديل الدقيق: التحقق من انتهاء الخوارزمية وانتهاء الرسائل للخروج من الحلقة
            if not log_q.is_running() and not logs:
                break
                
            time.sleep(0.5)
            
    # 🛡️ التعديل الدقيق: إضافة stream_with_context لحماية الاتصال
    return Response(stream_with_context(generate()), mimetype='text/event-stream', headers={
        'X-Accel-Buffering': 'no', 
        'Cache-Control': 'no-cache',
        'Connection': 'keep-alive' 
    })

@exams_generation_bp.route('/exams/api/stop-generation', methods=['POST'])
def stop_algorithm():
    tenant_id = session.get('tenant_id')
    log_q = get_log_queue(tenant_id)
    log_q.set_stop_flag(True)
    log_q.put(_("... تم إرسال إشارة إيقاف الخوارزمية، جاري إنهاء العمليات ..."))
    return jsonify({'success': True})

def align_pinned_times(pinned, exam_schedule, log_queue=None):
    """المخطط اليدوي المثبَّت يحفظ أوقات الفترات كما كانت عند إعداده. إذا غُيّرت الأوقات في المرحلة 4
    (09:00-10:30 ← 08:30-10:00 مثلاً) كانت الجداول المصدرة تحمل الأوقات القديمة.
    هنا تُنقل كل فترة إلى الوقت الحالي لفترة اليوم نفسه التي في الترتيب نفسه."""
    aligned = {}
    for date, slots in (pinned or {}).items():
        current = sorted(s.get('time') for s in exam_schedule.get(date, []) if s.get('time'))
        old_times = sorted(slots.keys())
        if date not in exam_schedule and log_queue:
            log_queue.put(_("⚠️ المخطط اليدوي فيه يوم {date} غير موجود في أيام الامتحانات (المرحلة 4).").format(date=date))
        mapping = {}
        if old_times == current or not current:
            mapping = {t: t for t in old_times}
        elif len(old_times) == len(current):
            mapping = dict(zip(old_times, current))
        else:
            # عدد الفترات تغيّر: ما بقي وقته كما هو يبقى، والباقي يُنقل بترتيبه ما أمكن
            free = [t for t in current if t not in old_times]
            for t in old_times:
                mapping[t] = t if t in current else (free.pop(0) if free else t)
            if log_queue:
                log_queue.put(_("⚠️ عدد فترات يوم {date} في المخطط اليدوي ({n_old}) يختلف عن المرحلة 4 ({n_new}). راجع المخطط.")
                              .format(date=date, n_old=len(old_times), n_new=len(current)))
        day = aligned.setdefault(date, {})
        for old_t, exams in slots.items():
            new_t = mapping.get(old_t, old_t)
            for exam in exams:
                if isinstance(exam, dict) and exam.get('time') == old_t:
                    exam['time'] = new_t
            day.setdefault(new_t, []).extend(exams)
    return aligned


@exams_generation_bp.route('/exams/api/generate-schedule', methods=['POST'])
def generate_schedule():
    tenant_id = session.get('tenant_id')
    lang_code = session.get('lang', 'ar')  # 👈 1. قراءة لغة المستخدم من الجلسة
    
    if not tenant_id: return jsonify({'error': _('غير مصرح')}), 403

    log_q = get_log_queue(tenant_id)
    if log_q.is_running():
        # running: الواجهة تتصل بالتوليد الجاري بدل بدء آخر (مثلاً بعد تحديث الصفحة)
        return jsonify({"success": False, "running": True, "error": _("عملية التوزيع تعمل حالياً في قسمك.")}), 400

    data = request.json
    algorithm_choices = data.get('algorithms', ['lns']) 
    algo_params = data.get('params', {})
    
    log_q.clear_logs()
    log_q.set_running(True)
    log_q.set_stop_flag(False)
        
    from flask import current_app
    mode = current_app.config.get('APP_MODE')
    if mode == 'desktop':
        app_obj = current_app._get_current_object()
        def run_thread():
            with app_obj.app_context():
                # 👈 2. إرسال اللغة إلى المهمة الخلفية
                background_exam_generation_task(tenant_id, algorithm_choices, algo_params, lang_code)
        threading.Thread(target=run_thread).start()
    else:
        # 👈 3. إرسال اللغة إلى مهمة السحابة (Celery)
        background_exam_generation_task.delay(tenant_id, algorithm_choices, algo_params, lang_code)
    
    return jsonify({'success': True, 'message': _('بدأت عملية التوليد في الخلفية.')})

# ==============================================================
# 📢 مسار نشر جدول الحراسة لحسابات الأساتذة
# ==============================================================
@exams_generation_bp.route('/exams/api/publish', methods=['POST'])
def publish_exam_schedule():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify({'error': _('غير مصرح')}), 403

    schedule_data = request.json
    if not schedule_data: return jsonify({'error': _('لا توجد بيانات لجدول الامتحانات')}), 400

    try:
        # حفظ الجدول النهائي كجدول معتمد
        setting_sched = ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tenant_id).first()
        value_str = json.dumps(schedule_data)
        if setting_sched:
            setting_sched.value = value_str
        else:
            db.session.add(ExamSetting(key='published_exam_schedule', value=value_str, tenant_id=tenant_id))

        # رفع راية "تم النشر"
        setting_pub = ExamSetting.query.filter_by(key='is_exam_published', tenant_id=tenant_id).first()
        if setting_pub:
            setting_pub.value = '1'
        else:
            db.session.add(ExamSetting(key='is_exam_published', value='1', tenant_id=tenant_id))

        db.session.commit()
        return jsonify({'success': True, 'message': _('📢 تم نشر جدول الامتحانات في حسابات الأساتذة بنجاح!')})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': public_error(e)})

# ==============================================================
# 🚫 مسار سحب / إلغاء نشر جدول الحراسة من حسابات الأساتذة
# ==============================================================
@exams_generation_bp.route('/exams/api/unpublish', methods=['POST'])
def unpublish_exam_schedule():
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify({'error': _('غير مصرح')}), 403

    try:
        # إطفاء راية "تم النشر" بجعل قيمتها 0
        setting_pub = ExamSetting.query.filter_by(key='is_exam_published', tenant_id=tenant_id).first()
        if setting_pub:
            setting_pub.value = '0'
        else:
            db.session.add(ExamSetting(key='is_exam_published', value='0', tenant_id=tenant_id))

        db.session.commit()
        return jsonify({'success': True, 'message': _('🚫 تم سحب الجداول، ولن تظهر في حسابات الأساتذة بعد الآن.')})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'error': public_error(e)})

# ==============================================================
# ⚙️ مهمة الخلفية الثقيلة (Celery Task)
# ==============================================================

# 👈 4. استقبال المتغير الجديد (lang_code)
LAST_GENERATION_KEY = 'last_exam_generation'


def save_last_generation(tenant_id, result_json, saved_at=None):
    """يحفظ نتيجة التوليد كاملة (الجدول، الإحصائيات، تقرير الأخطاء) مع تاريخ الحفظ."""
    from datetime import datetime
    try:
        data = json.loads(result_json) if isinstance(result_json, str) else dict(result_json)
        data['saved_at'] = saved_at or datetime.now().strftime('%Y-%m-%d %H:%M')
        value = json.dumps(data)
        row = ExamSetting.query.filter_by(key=LAST_GENERATION_KEY, tenant_id=tenant_id).first()
        if row:
            row.value = value
        else:
            db.session.add(ExamSetting(key=LAST_GENERATION_KEY, value=value, tenant_id=tenant_id))
        db.session.commit()
    except Exception:
        db.session.rollback()


HISTORY_KEY = 'last_exam_generation_history'
HISTORY_LIMIT = 5


def push_generation_history(tenant_id, label):
    """يحفظ نسخة من آخر جدول مولَّد قبل تغييره (توليد جديد، تحسين، استبدال، استيراد)، ليمكن التراجع عنه.
    تُحفظ آخر HISTORY_LIMIT نسخ."""
    from datetime import datetime
    try:
        row = ExamSetting.query.filter_by(key=LAST_GENERATION_KEY, tenant_id=tenant_id).first()
        if not row or not row.value:
            return
        hrow = ExamSetting.query.filter_by(key=HISTORY_KEY, tenant_id=tenant_id).first()
        try:
            hist = json.loads(hrow.value) if hrow and hrow.value else []
        except ValueError:
            hist = []
        hist.append({'label': label, 'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'value': row.value})
        value = json.dumps(hist[-HISTORY_LIMIT:])
        if hrow:
            hrow.value = value
        else:
            db.session.add(ExamSetting(key=HISTORY_KEY, value=value, tenant_id=tenant_id))
        db.session.commit()
    except Exception:
        db.session.rollback()


def _history(tenant_id):
    hrow = ExamSetting.query.filter_by(key=HISTORY_KEY, tenant_id=tenant_id).first()
    try:
        hist = json.loads(hrow.value) if hrow and hrow.value else []
    except ValueError:
        hist = []
    return hrow, (hist if isinstance(hist, list) else [])


def undo_info(tenant_id):
    """{'undo_count': عدد النسخ، 'undo_label': آخر تغيير يمكن التراجع عنه، 'undo_at': وقته}"""
    _row, hist = _history(tenant_id)
    last = hist[-1] if hist else {}
    return {'undo_count': len(hist), 'undo_label': last.get('label', ''), 'undo_at': last.get('at', '')}


@exams_generation_bp.route('/exams/api/pre-check', methods=['GET'])
def pre_check_route():
    """زر «🔍 فحص الإعدادات»: ما لا يمكن تحقيقه بالإعدادات الحالية، قبل التوليد."""
    from app.services import exams_algorithms
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    exams_algorithms.set_exam_algorithm_language(session.get('lang', 'ar'))
    main_settings, all_professors, _subjects = _replacement_context(tenant_id)

    def load(key):
        row = ExamSetting.query.filter_by(key=key, tenant_id=tenant_id).first()
        try:
            return json.loads(row.value) if row and row.value else None
        except ValueError:
            return None
    exam_schedule = load('exam_schedule') or {}
    pinned = load('pinned_subject_schedule')
    items = pre_generation_check(main_settings, exam_schedule, all_professors, pinned)
    return jsonify({'success': True, 'items': [{'level': lv, 'text': t} for lv, t in items],
                    'pinned': bool(pinned), 'has_days': bool(exam_schedule)})


@exams_generation_bp.route('/exams/api/undo-info', methods=['GET'])
def undo_info_route():
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    return jsonify(dict(success=True, **undo_info(tenant_id)))


@exams_generation_bp.route('/exams/api/undo-last-change', methods=['POST'])
def undo_last_change():
    """يعيد آخر جدول مولَّد إلى ما كان عليه قبل آخر تغيير. والجدول المنشور يُعاد معه إن كان هو الجدول نفسه."""
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    if get_log_queue(tenant_id).is_running():
        return jsonify({'success': False, 'error': _('عملية التوزيع تعمل حالياً في قسمك.')}), 400
    hrow, hist = _history(tenant_id)
    if not hist:
        return jsonify({'success': False, 'error': _('لا يوجد تغيير يمكن التراجع عنه.')}), 404
    snap = hist.pop()
    try:
        restored = json.loads(snap['value'])
    except (ValueError, KeyError, TypeError):
        return jsonify({'success': False, 'error': _('تعذّرت قراءة النسخة المحفوظة.')}), 500
    row = ExamSetting.query.filter_by(key=LAST_GENERATION_KEY, tenant_id=tenant_id).first()
    try:
        current = json.loads(row.value) if row and row.value else {}
    except ValueError:
        current = {}
    published_updated = False
    pub_row = ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tenant_id).first()
    if pub_row and pub_row.value and current.get('schedule') is not None and restored.get('schedule') is not None:
        try:
            same = json.loads(pub_row.value) == current.get('schedule')
        except ValueError:
            same = False
        if same:
            pub_row.value = json.dumps(restored['schedule'])
            flag = ExamSetting.query.filter_by(key='is_exam_published', tenant_id=tenant_id).first()
            published_updated = bool(flag and flag.value == '1')
    if row:
        row.value = snap['value']
    else:
        db.session.add(ExamSetting(key=LAST_GENERATION_KEY, value=snap['value'], tenant_id=tenant_id))
    hrow.value = json.dumps(hist)
    db.session.commit()
    restored.update(undo_info(tenant_id))
    restored.update({'undone_label': snap.get('label', ''), 'published_updated': published_updated})
    return jsonify(restored)


@exams_generation_bp.route('/exams/api/last-generation', methods=['GET'])
def last_generation():
    """آخر جدول مولَّد (قد يكون غير منشور)، لعرضه عند فتح الصفحة."""
    tenant_id = session.get('tenant_id')
    if not tenant_id: return jsonify({'error': _('غير مصرح')}), 403
    row = ExamSetting.query.filter_by(key=LAST_GENERATION_KEY, tenant_id=tenant_id).first()
    if not row or not row.value:
        return jsonify({'success': False})
    try:
        data = json.loads(row.value)
    except ValueError:
        return jsonify({'success': False})
    if isinstance(data, dict) and 'hall_guards' not in data:
        # نتائج محفوظة قبل إضافة هذا الحقل: عدد حراس كل قاعة من الإعدادات الحالية
        row_main = ExamSetting.query.filter_by(key='main_settings', tenant_id=tenant_id).first()
        try:
            data['hall_guards'] = hall_guards_counts(json.loads(row_main.value) if row_main and row_main.value else {})
        except ValueError:
            pass
    return jsonify(data)


def build_generation_results(schedule, main_settings, all_professors, all_subjects_list, _):
    """إحصائيات لوحة المعلومات وتقرير الأخطاء لجدول حراسة.
    تُستعمل بعد التوليد، وبعد استبدال حارس يدوياً. _ دالة الترجمة (المعامل باسم _ ليبقى النص قابلاً للاستخراج)."""
    # --- حساب الإحصائيات للوحة المعلومات ---
    all_exams_flat = [exam for day in schedule.values() for slot in day.values() for exam in slot]
    prof_stats = {p: {'large': 0, 'other': 0} for p in all_professors}
    shortage_reports = []
    duties_per_day = defaultdict(int)
    
    guards_large_hall = int(main_settings.get('guardsLargeHall', 4))
    for exam in all_exams_flat:
        for guard in exam.get('guards', []):
            if guard == '**نقص**':
                shortage_reports.append(f"{exam['subject']} ({exam['level']})")
            else:
                duties_per_day[exam['date']] += 1
        
        guards_copy = [g for g in exam.get('guards', []) if g != '**نقص**']
        large_guards_needed = sum(guards_large_hall for h in exam.get('halls', []) if h.get('type') == 'كبيرة')
        
        for guard in guards_copy[:large_guards_needed]:
            if guard in prof_stats: prof_stats[guard]['large'] += 1
        for guard in guards_copy[large_guards_needed:]:
            if guard in prof_stats: prof_stats[guard]['other'] += 1

    total_large = sum(s['large'] for s in prof_stats.values())
    total_other = sum(s['other'] for s in prof_stats.values())
    total_duties = total_large + total_other
    num_profs = len(all_professors)
    
    large_weight = float(main_settings.get('largeHallWeight', 3.0))
    other_weight = float(main_settings.get('otherHallWeight', 1.0))
    prof_workload = {p: (s['large'] * large_weight) + (s['other'] * other_weight) for p, s in prof_stats.items() if (s['large']+s['other']) > 0}
    sorted_profs = sorted(prof_workload.items(), key=lambda item: item[1])

    busiest_day_date = max(duties_per_day, key=duties_per_day.get) if duties_per_day else 'N/A'
    busiest_day_duties = duties_per_day[busiest_day_date] if duties_per_day else 0

    enable_custom_targets = main_settings.get('enableCustomTargets', False)
    custom_target_patterns = main_settings.get('customTargetPatterns', [])
    prof_targets_map = {}
    
    if num_profs > 0:
        if enable_custom_targets and custom_target_patterns:
            # المعيَّنون بالاسم يأخذون أنماطهم أولاً، ثم توزَّع بقية الأنماط على الباقين
            named = {p: t for p, t in named_targets(main_settings).items() if p in all_professors}
            # المخفَّف عنهم: نمط أخف، ويأخذون أماكن من النمط الأساسي (كالمعيَّنين بالاسم)
            reduced, base = reduced_targets(main_settings)
            reduced = {p: t for p, t in reduced.items() if p in all_professors}
            named_left = Counter(named.values())
            if base and reduced:
                named_left[base] += len(reduced)
            prof_targets_list = []
            for pattern in custom_target_patterns:
                key = (int(pattern.get('large', 0)), int(pattern.get('other', 0)))
                count = int(pattern.get('count', 0))
                used = min(named_left.get(key, 0), count)
                named_left[key] -= used
                for _dummy in range(count - used):
                    prof_targets_list.append({'large': key[0], 'other': key[1]})
            
            fixed = list(named.values()) + list(reduced.values())
            num_to_fill = num_profs - len(fixed) - len(prof_targets_list)
            if num_to_fill > 0:
                rem_large = total_large - sum(p['large'] for p in prof_targets_list) - sum(t[0] for t in fixed)
                rem_other = total_other - sum(p['other'] for p in prof_targets_list) - sum(t[1] for t in fixed)
                if rem_large >= 0 and rem_other >= 0:
                    prof_targets_list.extend(calculate_balanced_distribution(rem_large, rem_other, num_to_fill, large_weight, other_weight))
            
            shuffled_profs = [p for p in all_professors if p not in named and p not in reduced]
            random.shuffle(shuffled_profs)
            prof_targets_map = {prof: prof_targets_list[i] for i, prof in enumerate(shuffled_profs) if i < len(prof_targets_list)}
            prof_targets_map.update({p: {'large': t[0], 'other': t[1]} for p, t in list(named.items()) + list(reduced.items())})
        else:
            prof_targets_list = calculate_balanced_distribution(total_large, total_other, num_profs, large_weight, other_weight)
            reductions = {p: r for p, r in professor_reductions(main_settings).items() if p in all_professors}
            if prof_targets_list and reductions and len(reductions) < num_profs:
                # المخفَّف عنه: حصة الأستاذ العادية منقوصاً منها (الكبيرة أولاً)، ويُوزَّع الفرق على الباقين
                share = {'large': round(total_large / num_profs), 'other': round(total_other / num_profs)}   # كما في دالة التكلفة
                red_map = {}
                for p, r in reductions.items():
                    l, o = reduce_pattern(share['large'], share['other'], r)
                    red_map[p] = {'large': l, 'other': o}
                others = sorted(p for p in all_professors if p not in red_map)
                rest = calculate_balanced_distribution(total_large - sum(t['large'] for t in red_map.values()),
                                                       total_other - sum(t['other'] for t in red_map.values()),
                                                       len(others), large_weight, other_weight)
                prof_targets_map = {prof: rest[i % len(rest)] for i, prof in enumerate(others)} if rest else {}
                prof_targets_map.update(red_map)
            elif prof_targets_list:
                prof_targets_map = {prof: prof_targets_list[i % len(prof_targets_list)] for i, prof in enumerate(sorted(all_professors))}

    balance_report_data = generate_balance_report(prof_stats, prof_targets_map)

    # ✨ التعديل 4: فحص المواد غير المبرمجة بالاعتماد على الاسم المدمج
    scheduled_subject_keys = {(exam['subject'], exam['level']) for day in schedule.values() for slot in day.values() for exam in slot}
    unscheduled_subjects = []
    for subj in all_subjects_list:
        if (subj['subj_name'], subj['level_name']) not in scheduled_subject_keys:
            unscheduled_subjects.append(f"{subj['subj_name']} ({subj['level_name']})")

    chart_data = {
        'labels': [],
        'datasets': [
            {'label': _('حصص القاعات الأخرى'), 'data': [], 'backgroundColor': 'rgba(54, 162, 235, 0.7)'},
            {'label': _('حصص القاعة الكبيرة'), 'data': [], 'backgroundColor': 'rgba(255, 99, 132, 0.7)'}
        ]
    }
    for prof_name in sorted(prof_stats.keys()):
        chart_data['labels'].append(prof_name)
        chart_data['datasets'][0]['data'].append(prof_stats[prof_name]['other'])
        chart_data['datasets'][1]['data'].append(prof_stats[prof_name]['large'])

    stats_dashboard = {
        'total_large_duties': total_large,
        'total_other_duties': total_other,
        'total_duties': total_duties,
        'avg_duties_per_prof': total_duties / num_profs if num_profs > 0 else 0,
        'busiest_day': {'date': busiest_day_date, 'duties': busiest_day_duties},
        'least_burdened_profs': [{'name': p[0], 'workload': round(p[1], 2)} for p in sorted_profs[:3]],
        'most_burdened_profs': [{'name': p[0], 'workload': round(p[1], 2)} for p in sorted_profs[-3:]][::-1],
        'shortage_reports': shortage_reports,
        'unscheduled_subjects_report': unscheduled_subjects,
        'chart_data': chart_data,
        'balance_report_data': balance_report_data 
    }

    violations_report = generate_violation_report(schedule, main_settings, all_professors)
    return stats_dashboard, violations_report


def hall_guards_counts(settings):
    """عدد حراس كل نوع قاعة كما في الإعدادات (لعرض الحراس حسب قاعاتهم)."""
    return {'كبيرة': int(settings.get('guardsLargeHall', 4)),
            'متوسطة': int(settings.get('guardsMediumHall', 2)),
            'صغيرة': int(settings.get('guardsSmallHall', 1))}


@celery_app.task
def background_exam_generation_task(tenant_id, algorithm_choices, algo_params, lang_code='ar'):
    
    # 👈 5. استيراد أداة الترجمة المستقلة وتفعيل اللغة قبل بدء أي شيء!
    from app.services.exams_algorithms import set_exam_algorithm_language, _
    set_exam_algorithm_language(lang_code)

    log_queue = get_log_queue(tenant_id)
    stop_event = StopEventProxy(tenant_id)
    from flask import current_app as app 
    
    try:
        log_queue.put(_("جاري جلب البيانات من قاعدة البيانات السحابية المعزولة..."))
        
        with app.app_context():
            # 1. جلب الإعدادات
            row_main = ExamSetting.query.filter_by(key='main_settings', tenant_id=tenant_id).first()
            main_settings = json.loads(row_main.value) if row_main and row_main.value else {}

            if algo_params:
                main_settings['lnsUnifiedIterations'] = int(algo_params.get('unifiedIter', 300))
                main_settings['lnsUnifiedDestroyFraction'] = float(algo_params.get('unifiedDestroy', 0.2))
                main_settings['lnsIterations'] = int(algo_params.get('lnsIter', 100))
                main_settings['lnsDestroyFraction'] = float(algo_params.get('lnsDestroy', 0.2))
                main_settings['vnsIterations'] = int(algo_params.get('vnsIter', 100))
                main_settings['vnsMaxK'] = int(algo_params.get('vnsK', 25))
                
            
            row_sched = ExamSetting.query.filter_by(key='exam_schedule', tenant_id=tenant_id).first()
            exam_schedule = json.loads(row_sched.value) if row_sched and row_sched.value else {}
            
            if not exam_schedule:
                log_queue.put("DONE:{\"success\": false, \"message\": \"" + _("الرجاء إعداد جدول الامتحانات في المرحلة 4 أولاً.") + "\"}")
                return

            all_professors = [p.name for p in ExamTeacher.query.filter_by(tenant_id=tenant_id).all()]
            all_levels_list = [l.name for l in ExamLevel.query.filter_by(tenant_id=tenant_id).all()]
            all_halls_list = [{'id': h.id, 'name': h.name, 'type': h.type} for h in ExamRoom.query.filter_by(tenant_id=tenant_id).all()]
            
            # ✨ التعديل 1: جلب المواد ومستوياتها كقائمة وتنسيق الاسم المدمج
            all_subjects_list = []
            assignments = defaultdict(list)
            for p in ExamTeacher.query.filter_by(tenant_id=tenant_id).all():
                for s in p.subjects:
                    levels_list = sorted([l.name for l in s.levels]) if hasattr(s, 'levels') and s.levels else []
                    combined_level = " + ".join(levels_list) if levels_list else 'غير محدد'
                    assignments[p.name].append({'subj_name': s.name, 'levels': levels_list, 'level_name': combined_level})
            
            for s in ExamSubject.query.filter_by(tenant_id=tenant_id).all():
                levels_list = sorted([l.name for l in s.levels]) if hasattr(s, 'levels') and s.levels else []
                combined_level = " + ".join(levels_list) if levels_list else 'غير محدد'
                all_subjects_list.append({'subj_id': s.id, 'subj_name': s.name, 'levels': levels_list, 'level_name': combined_level})
                
            level_halls = []
            for l in ExamLevel.query.filter_by(tenant_id=tenant_id).all():
                for r in l.rooms:
                    level_halls.append({'level_name': l.name, 'hall_id': r.id})

            pinned_row = ExamSetting.query.filter_by(key='pinned_subject_schedule', tenant_id=tenant_id).first()
            pinned_value = pinned_row.value if pinned_row else None

        # 🔍 فحص ما قبل التوليد: ما لا يمكن تحقيقه بالإعدادات الحالية
        try:
            checks = pre_generation_check(main_settings, exam_schedule, all_professors,
                                          json.loads(pinned_value) if pinned_value else None)
        except Exception:
            checks = []
        if checks:
            log_queue.put(_("🔍 فحص ما قبل التوليد (ما لا يمكن تحقيقه كله بالإعدادات الحالية):"))
            for _level, text in checks:
                log_queue.put(text)

# ==============================================================
        # 🛠️ تنسيق البيانات لتطابق الخوارزميات الأصلية
        # ==============================================================
        
        # مخطط المواد اليدوي المثبَّت: لا يبدّل المحرك الشامل مواده
        # إلا إذا سمح المستخدم بذلك صراحة (خانة في المرحلة 6)
        allow_swap = str((algo_params or {}).get('allowPinnedSwap', main_settings.get('allowPinnedSwap', False))).lower() in ('true', '1', 'on')
        main_settings['pinnedSubjects'] = bool(pinned_value) and not allow_swap
        settings_for_placement = dict(main_settings)
        settings_for_placement['examSchedule'] = exam_schedule
        
        halls_map = {h['id']: h['name'] for h in all_halls_list}
        level_hall_assignments = defaultdict(list)
        for lh in level_halls:
            if lh['hall_id'] in halls_map:
                level_hall_assignments[lh['level_name']].append(halls_map[lh['hall_id']])
        settings_for_placement['levelHallAssignments'] = dict(level_hall_assignments)
        
        # ✨ التعديل 2: إرسال مصفوفة المستويات للخوارزمية
        formatted_subjects = [{'name': s['subj_name'], 'levels': s['levels']} for s in all_subjects_list]
        
        subject_owners = {}
        for prof, subjs in assignments.items():
            for subj in subjs:
                # ✨ التعديل 3: بناء مفتاح المادة باستخدام (Tuple) للمستويات ليطابق الخوارزمية تماماً
                levels_tuple = tuple(sorted([clean_string_for_matching(l) for l in subj['levels']]))
                subject_owners[(clean_string_for_matching(subj['subj_name']), levels_tuple)] = prof
                
        formatted_halls = [{'name': h['name'], 'type': h['type']} for h in all_halls_list]

        # ==============================================================
        # 🚀 تشغيل مرحلة التوزيع الأولي للمواد 
        # ==============================================================

        # 🎲 المحاولات المتعددة: تُعاد السلسلة كلها (من توزيع المواد) ويُختار أفضل حل بترتيب التكلفة
        try:
            attempts = max(1, min(10, int((algo_params or {}).get('attempts', 1) or 1)))
        except (TypeError, ValueError):
            attempts = 1
        best_overall = None   # (التكلفة، الجدول، رقم المحاولة)
        for attempt in range(1, attempts + 1):
            if attempt > 1 and stop_event.is_set():
                break
            if attempts > 1:
                log_queue.put("\n##########################################")
                log_queue.put(_("🎲 المحاولة {k} من {n}").format(k=attempt, n=attempts))
                log_queue.put("##########################################")
            if pinned_value:
                log_queue.put(_("--- 📌 تم العثور على مخطط مواد يدوي (مُثبت)، سيتم اعتماده كلياً وتخطي التوزيع التلقائي للمواد ---"))
                subject_schedule = align_pinned_times(json.loads(pinned_value), exam_schedule, log_queue)
                group_mappings = {} 
            else:
                log_queue.put(_(">>> بناء جدول المواد المبدئي وتوزيع القاعات (تلقائياً)..."))
                subject_schedule, group_mappings = _run_initial_subject_placement(
                    settings_for_placement, formatted_subjects, all_levels_list, subject_owners, formatted_halls
                )
            
                if main_settings.get('groupSubjects', False):
                    subject_schedule = run_subject_optimization_phase(
                        subject_schedule, assignments, all_levels_list, subject_owners, 
                        settings_for_placement, log_queue, group_mappings, stop_event=stop_event
                    )

            locked_guards = set()
            sorted_dates = sorted(exam_schedule.keys())
            date_map = build_date_map(sorted_dates, main_settings)
            duty_patterns = main_settings.get('dutyPatterns', {})

            for day in subject_schedule.values():
                for slot in day.values():
                    for exam in slot:
                        if 'uuid' not in exam:
                            exam['uuid'] = str(uuid.uuid4())

            if main_settings.get('assignOwnerAsGuard', False):
                prof_last_exam = {}
                for day in subject_schedule.values():
                    for slot in day.values():
                        for exam in slot:
                            owner = exam.get('professor')
                            if owner and owner != 'غير محدد':
                                exam_date_time_str = f"{exam['date']} {exam['time'].split('-')[0]}"
                                if owner not in prof_last_exam or exam_date_time_str > prof_last_exam[owner]['datetime_str']:
                                    prof_last_exam[owner] = {'exam': exam, 'datetime_str': exam_date_time_str}
            
                unavailable_days = main_settings.get('unavailableDays', {})
                for owner, data in prof_last_exam.items():
                    exam_to_lock = data['exam']
                    if exam_to_lock['date'] not in unavailable_days.get(owner, []):
                        locked_guards.add((exam_to_lock['uuid'], owner))

            # ==============================================================
            # ⚙️ تشغيل سلسلة الخوارزميات (Pipeline)
            # ==============================================================
        
            # البناء المبدئي للحراسة يكتمل دائماً (سريع)، ليكون عند الإيقاف حلٌّ كامل يُعرض
            current_schedule = complete_schedule_with_guards(
                subject_schedule, main_settings, all_professors, assignments, 
                all_levels_list, duty_patterns, date_map, all_subjects_list, locked_guards, None, log_queue
            )
            note = target_adjustment_note(main_settings, current_schedule, all_professors)
            if note:
                log_queue.put(note)

            best_schedule = current_schedule
        
            for algo in algorithm_choices:
                if stop_event.is_set(): break
            
                log_queue.put(f"\n==========================================")
                log_queue.put(_("🚀 بدء تشغيل مرحلة: {algo}").format(algo=algo.upper()))
                log_queue.put(f"==========================================")
            
                if algo == 'unified':
                    # المحرك الشامل قد ينقل امتحاناً إلى فترة أخرى: يحتاج هيكل أيام الامتحان
                    best_schedule, _dummy = run_unified_lns_optimizer(best_schedule, dict(main_settings, examSchedule=exam_schedule), all_professors, assignments, duty_patterns, date_map, all_subjects_list, log_queue, all_levels_list, locked_guards, stop_event)
                elif algo == 'lns':
                    best_schedule, _d1, _d2, _d3 = run_large_neighborhood_search(best_schedule, main_settings, all_professors, duty_patterns, date_map, log_q=log_queue, locked_guards=locked_guards, stop_event=stop_event)
                elif algo == 'vns':
                    best_schedule, _d1, _d2, _d3 = run_variable_neighborhood_search(best_schedule, main_settings, all_professors, duty_patterns, date_map, log_q=log_queue, locked_guards=locked_guards, stop_event=stop_event)
            

            if not best_schedule:
                continue
            if stop_event.is_set():
                # عند الإيقاف: نعرض أفضل حل وُجد حتى لحظته بدل ضياع النتيجة
                log_queue.put(_("\n🛑 تم إيقاف البحث بطلبك. يُعرض أفضل حل وُجد حتى لحظة الإيقاف."))
            else:
                log_queue.put(_("\n✓ انتهت سلسلة الخوارزميات بالكامل. جاري حساب الإحصائيات النهائية..."))

            log_queue.put(_(">>> جاري تفعيل فريق الطوارئ (جبر النقص الأخير)..."))
            best_schedule = desperation_repair_pass(best_schedule, main_settings, all_professors, duty_patterns, date_map)
            # تحسين ختامي: الأستاذ يحرس امتحان مادته بدل امتحان آخر في الفترة نفسها
            owner_fixed = owner_left = 0
            if soft_weights(main_settings)['own_exam']:   # «غير مهم» في أهمية القيود: لا تحسين
                best_schedule, owner_fixed, owner_left = improve_owner_guarding(
                    best_schedule, main_settings, all_professors, duty_patterns, date_map, locked_guards)
            if owner_fixed or owner_left:
                log_queue.put(_("ℹ️ حراسة المادة (الأستاذ يحرس امتحان مادته بدل امتحان آخر في الفترة نفسها): عدد الحالات المُصلحة {fixed}، والباقية {left}.").format(fixed=owner_fixed, left=owner_left))
            final_cost = calculate_cost(best_schedule, main_settings, all_professors, duty_patterns, date_map)
            log_queue.put(_("✓ اكتمل جبر النقص. النتيجة النهائية: {cost}").format(cost=format_cost_tuple(final_cost)))
            if attempts > 1:
                log_queue.put(_("🎲 نتيجة المحاولة {k}: {cost}").format(k=attempt, cost=format_cost_tuple(final_cost)))
            if best_overall is None or final_cost < best_overall[0]:
                best_overall = (final_cost, best_schedule, attempt)

        best_schedule = best_overall[1] if best_overall else None
        if best_overall and attempts > 1:
            log_queue.put(_("🏆 اختيرت المحاولة {k} من {n}، وتكلفتها: {cost}").format(
                k=best_overall[2], n=attempts, cost=format_cost_tuple(best_overall[0])))

        if best_schedule:
            
            stats_dashboard, violations_report = build_generation_results(best_schedule, main_settings, all_professors, all_subjects_list, _)

            result_json = json.dumps({
                "success": True, 
                "schedule": best_schedule, 
                "stats": stats_dashboard,
                "violations": violations_report,
                "hall_guards": hall_guards_counts(main_settings)
            })
            # 💾 حفظ آخر نتيجة توليد في قاعدة البيانات، حتى لا تضيع بإغلاق الصفحة قبل النشر
            push_generation_history(tenant_id, _('توليد جديد'))   # يمكن التراجع إلى الجدول السابق
            save_last_generation(tenant_id, result_json)
            log_queue.put(f"DONE:{result_json}")
        else:
            log_queue.put("DONE:{\"success\": false, \"message\": \"" + _("فشل إيجاد حل أو تم الإيقاف بواسطة المستخدم.") + "\"}")

    except Exception as e:
        import traceback
        log_queue.put(_("خطأ فادح: {error}").format(error=public_error(e)))
        log_queue.put(traceback.format_exc())
        log_queue.put("DONE:{\"success\": false, \"message\": \"" + _("حدث خطأ داخلي في الخادم السحابي.") + "\"}")
    finally:
        log_queue.set_running(False)


# ==============================================================
# 🔁 استبدال حارس بعد التوليد (غياب يوم الامتحان مثلاً) دون إعادة التوليد
# ==============================================================
def _replacement_context(tenant_id):
    """الإعدادات وأسماء الأساتذة والمواد كما يستعملها التوليد."""
    row_main = ExamSetting.query.filter_by(key='main_settings', tenant_id=tenant_id).first()
    main_settings = json.loads(row_main.value) if row_main and row_main.value else {}
    all_professors = [p.name for p in ExamTeacher.query.filter_by(tenant_id=tenant_id).all()]
    all_subjects_list = []
    for s in ExamSubject.query.filter_by(tenant_id=tenant_id).all():
        levels_list = sorted([l.name for l in s.levels]) if s.levels else []
        all_subjects_list.append({'subj_id': s.id, 'subj_name': s.name, 'levels': levels_list,
                                  'level_name': " + ".join(levels_list) if levels_list else 'غير محدد'})
    return main_settings, all_professors, all_subjects_list


def _load_last_generation(tenant_id):
    row = ExamSetting.query.filter_by(key=LAST_GENERATION_KEY, tenant_id=tenant_id).first()
    try:
        data = json.loads(row.value) if row and row.value else None
    except ValueError:
        data = None
    return row, (data if data and data.get('success') and data.get('schedule') else None)


def _replace_request(tenant_id):
    """يتحقق من الطلب: يعيد (البيانات، خطأ JSON أو None)."""
    if not tenant_id:
        return None, (jsonify({'success': False, 'error': _('غير مصرح')}), 403)
    if get_log_queue(tenant_id).is_running():
        return None, (jsonify({'success': False, 'error': _('عملية التوزيع تعمل حالياً في قسمك.')}), 400)
    body = request.get_json(silent=True) or {}
    try:
        index = int(body.get('index'))
    except (TypeError, ValueError):
        return None, (jsonify({'success': False, 'error': _('طلب غير صالح')}), 400)
    if not body.get('uuid'):
        return None, (jsonify({'success': False, 'error': _('طلب غير صالح')}), 400)
    body['index'] = index
    return body, None


@exams_generation_bp.route('/exams/api/improve-owner-guarding', methods=['POST'])
def improve_owner_guarding_route():
    """زر «تحسين الملاحظات المرنة» على آخر جدول مولَّد (ولو عُدّل يدوياً): حراسة المادة، وبداية العمل
    ونهايته، وكفاءة الحضور، بترتيب أهميتها؛ ويُقبل فيه كسر الأنماط. يعيد ما أُصلح وأثره في الانحراف والأنماط."""
    from app.services import exams_algorithms
    tenant_id = session.get('tenant_id')
    if not tenant_id:
        return jsonify({'success': False, 'error': _('غير مصرح')}), 403
    if get_log_queue(tenant_id).is_running():
        return jsonify({'success': False, 'error': _('عملية التوزيع تعمل حالياً في قسمك.')}), 400
    row, data = _load_last_generation(tenant_id)
    if not data:
        return jsonify({'success': False, 'error': _('لا يوجد جدول مولَّد.')}), 404
    exams_algorithms.set_exam_algorithm_language(session.get('lang', 'ar'))
    main_settings, all_professors, all_subjects_list = _replacement_context(tenant_id)
    old_schedule = data['schedule']
    date_map = build_date_map(sorted(old_schedule.keys()), main_settings)
    new_schedule, summary, dev_before, dev_after = improve_soft_notes(
        old_schedule, main_settings, all_professors, main_settings.get('dutyPatterns', {}), date_map)
    labels = {'own_exam': _('حراسة المادة'), 'boundary': _('بداية العمل ونهايته (الحراسة)'),
              'attendance': _('كفاءة الحضور')}
    improve_summary = [{'key': k, 'label': labels[k], 'before': b, 'after': a} for k, (b, a) in summary.items()]
    fixed = sum(max(b - a, 0) for b, a in summary.values())
    left = sum(a for _b, a in summary.values())
    if new_schedule == old_schedule:
        fixed = 0
    from app.services.exams_algorithms import guard_pattern_counts
    before, after = guard_pattern_counts(old_schedule, main_settings), guard_pattern_counts(new_schedule, main_settings)
    pattern_changes = [{'large': k[0], 'other': k[1], 'before': before.get(k, 0), 'after': after.get(k, 0)}
                       for k in sorted(set(before) | set(after), key=lambda k: (-k[0], -k[1]))
                       if before.get(k, 0) != after.get(k, 0)]
    published_updated = False
    if fixed:
        push_generation_history(tenant_id, _('تحسين الملاحظات المرنة'))
        # الجدول المنشور: يُستبدل إن كان هو الجدول نفسه قبل التحسين
        pub_row = ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tenant_id).first()
        if pub_row and pub_row.value:
            try:
                same = json.loads(pub_row.value) == old_schedule
            except ValueError:
                same = False
            if same:
                pub_row.value = json.dumps(new_schedule)
                flag = ExamSetting.query.filter_by(key='is_exam_published', tenant_id=tenant_id).first()
                published_updated = bool(flag and flag.value == '1')
        data['schedule'] = new_schedule
        data['stats'], data['violations'] = build_generation_results(
            new_schedule, main_settings, all_professors, all_subjects_list, exams_algorithms._)
        data['hall_guards'] = hall_guards_counts(main_settings)
        saved_at = data.get('saved_at')
        data.pop('saved_at', None)
        save_last_generation(tenant_id, data, saved_at=saved_at)
        data['saved_at'] = saved_at
    data.update({'owner_fixed': fixed, 'owner_left': left, 'published_updated': published_updated,
                 'pattern_changes': pattern_changes if fixed else [], 'improve_summary': improve_summary,
                 'dev_before': round(dev_before, 2), 'dev_after': round(dev_after if fixed else dev_before, 2)})
    data.update(undo_info(tenant_id))
    return jsonify(data)


@exams_generation_bp.route('/exams/api/replace-guard/candidates', methods=['POST'])
def replace_guard_candidates():
    from app.services.exams_algorithms import set_exam_algorithm_language
    from app.services.guard_replacement import replacement_candidates
    tenant_id = session.get('tenant_id')
    body, err = _replace_request(tenant_id)
    if err: return err
    _row, data = _load_last_generation(tenant_id)
    if not data:
        return jsonify({'success': False, 'error': _('لا يوجد جدول مولَّد.')}), 404
    set_exam_algorithm_language(session.get('lang', 'ar'))
    main_settings, all_professors, _subjects = _replacement_context(tenant_id)
    result = replacement_candidates(data['schedule'], main_settings, all_professors, body['uuid'], body['index'])
    if result is None:
        return jsonify({'success': False, 'error': _('تغيّر الجدول، أعد فتح الصفحة.')}), 409
    result['success'] = True
    return jsonify(result)


@exams_generation_bp.route('/exams/api/replace-guard', methods=['POST'])
def replace_guard():
    from datetime import datetime
    from app.services import exams_algorithms
    from app.services.guard_replacement import apply_replacement, find_exam, SHORTAGE
    tenant_id = session.get('tenant_id')
    body, err = _replace_request(tenant_id)
    if err: return err
    new_guard = str(body.get('new_guard') or '').strip()
    expected_old = body.get('old')
    row, data = _load_last_generation(tenant_id)
    if not data:
        return jsonify({'success': False, 'error': _('لا يوجد جدول مولَّد.')}), 404

    main_settings, all_professors, all_subjects_list = _replacement_context(tenant_id)
    if new_guard not in all_professors:
        return jsonify({'success': False, 'error': _('الأستاذ غير موجود في قائمة الأساتذة.')}), 400
    date, time, exam = find_exam(data['schedule'], body['uuid'])
    if exam and any(g.strip() == new_guard for e in data['schedule'][date][time] for g in e.get('guards', []) if g != SHORTAGE):
        return jsonify({'success': False, 'error': _('هذا الأستاذ يحرس في الفترة نفسها.')}), 400
    applied = apply_replacement(data['schedule'], body['uuid'], body['index'], new_guard, expected_old)
    if not applied:
        return jsonify({'success': False, 'error': _('تغيّر الجدول، أعد فتح الصفحة.')}), 409
    push_generation_history(tenant_id, _('استبدال حارس'))
    exam, date, time = applied

    exams_algorithms.set_exam_algorithm_language(session.get('lang', 'ar'))
    data['stats'], data['violations'] = build_generation_results(
        data['schedule'], main_settings, all_professors, all_subjects_list, exams_algorithms._)
    data['hall_guards'] = hall_guards_counts(main_settings)
    data.setdefault('replacements', []).append({
        'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'date': date, 'time': time,
        'subject': exam.get('subject'), 'level': exam.get('level'),
        'old': '' if expected_old == SHORTAGE else expected_old, 'new': new_guard})

    # الجدول المنشور: يُعدَّل الامتحان نفسه فيه إن كان هو الجدول نفسه (الحارس القديم في موضعه)
    published_updated = False
    pub_row = ExamSetting.query.filter_by(key='published_exam_schedule', tenant_id=tenant_id).first()
    if pub_row and pub_row.value:
        try:
            published = json.loads(pub_row.value)
        except ValueError:
            published = None
        if published and apply_replacement(published, body['uuid'], body['index'], new_guard, expected_old):
            pub_row.value = json.dumps(published)
            flag = ExamSetting.query.filter_by(key='is_exam_published', tenant_id=tenant_id).first()
            published_updated = bool(flag and flag.value == '1')

    saved_at = data.get('saved_at')
    data.pop('saved_at', None)
    save_last_generation(tenant_id, data, saved_at=saved_at)
    data['saved_at'] = saved_at
    data['published_updated'] = published_updated
    data.update(undo_info(tenant_id))
    return jsonify(data)
