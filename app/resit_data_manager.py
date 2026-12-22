# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
import json
from flask import session
from sqlalchemy.orm.attributes import flag_modified
from app.database import db, ResitExamData  # تأكد من مسار الاستيراد الصحيح
from flask_babel import _

# ==========================================
# دوال استدعاء وحفظ الحالة الشاملة للقسم (SaaS)
# ==========================================
def get_tenant_state(tenant_id_override=None):
    """جلب أو إنشاء صندوق البيانات الخاص بالقسم الحالي"""
    # نستخدم الرقم الممرر من السيليري، أو نأخذه من الجلسة للمستخدم العادي
    tenant_id = tenant_id_override or session.get('tenant_id')
    if not tenant_id:
        raise Exception(_("حدث خطأ: لا يوجد قسم مسجل في الجلسة الحالية."))
    
    state = ResitExamData.query.filter_by(tenant_id=tenant_id).first()
    if not state:
        defaults = {"teachers": [], "rooms": {}, "levels": [], "subjects": [], "teacher_subjects": {}, "level_rooms": {}, "schedule": {}, "constraints": {"invigilators_per_room": {_("قاعة كبيرة"): 3, _("قاعة متوسطة"): 2, _("قاعة صغيرة"): 1},"max_shifts_per_day": 0,"max_large_hall_shifts": 0,"teacher_patterns": {},"incompatible_levels": [],"prioritized_teachers": [],"carpool_pairs": [],"conflict_pairs": [],"no_first_slot_teachers": []}}
        state = ResitExamData(tenant_id=tenant_id, db_dict=defaults)
        db.session.add(state)
        db.session.commit()
    return state

def load_full_db(tenant_id_override=None):
    return get_tenant_state(tenant_id_override).db_dict

def save_full_db(db_dict, tenant_id_override=None):
    state = get_tenant_state(tenant_id_override)
    state.db_dict = db_dict
    flag_modified(state, "db_dict")
    db.session.commit()



# ==========================================
# دوال التعديل المباشر (تستخدمها الواجهات)
# ==========================================

# --- إدارة الأساتذة ---
def add_teacher(name):
    db_dict = load_full_db()
    if name not in db_dict['teachers']:
        db_dict['teachers'].append(name)
        save_full_db(db_dict)

def remove_teacher(name):
    db_dict = load_full_db()
    if name in db_dict['teachers']:
        db_dict['teachers'].remove(name)
        save_full_db(db_dict)

def edit_teacher_name(old_name, new_name):
    db_dict = load_full_db()
    if old_name in db_dict['teachers']:
        idx = db_dict['teachers'].index(old_name)
        db_dict['teachers'][idx] = new_name
        save_full_db(db_dict)

# --- إدارة القاعات ---
def add_room(name, r_type):
    db_dict = load_full_db()
    db_dict['rooms'][name] = r_type
    save_full_db(db_dict)

def remove_room(name):
    db_dict = load_full_db()
    if name in db_dict['rooms']:
        del db_dict['rooms'][name]
        save_full_db(db_dict)

def edit_room_name(old_name, new_name):
    db_dict = load_full_db()
    if old_name in db_dict['rooms']:
        r_type = db_dict['rooms'].pop(old_name)
        db_dict['rooms'][new_name] = r_type
        save_full_db(db_dict)

# --- إدارة المستويات ---
def add_level(name):
    db_dict = load_full_db()
    if name not in db_dict['levels']:
        db_dict['levels'].append(name)
        save_full_db(db_dict)

def remove_level(name):
    db_dict = load_full_db()
    if name in db_dict['levels']:
        db_dict['levels'].remove(name)
        save_full_db(db_dict)

def edit_level_name(old_name, new_name):
    db_dict = load_full_db()
    if old_name in db_dict['levels']:
        idx = db_dict['levels'].index(old_name)
        db_dict['levels'][idx] = new_name
        # تحديث أسماء المستويات داخل المواد المرتبطة بها
        for s in db_dict['subjects']:
            if s['level'] == old_name:
                s['level'] = new_name
        save_full_db(db_dict)

# --- إدارة المواد ---
def add_subject(name, level):
    db_dict = load_full_db()
    exists = any(s['name'] == name and s['level'] == level for s in db_dict['subjects'])
    if not exists:
        db_dict['subjects'].append({"name": name, "level": level})
        save_full_db(db_dict)

def remove_subject(name, level):
    db_dict = load_full_db()
    db_dict['subjects'] = [s for s in db_dict['subjects'] if not (s['name'] == name and s['level'] == level)]
    save_full_db(db_dict)

def edit_subject_name(old_name, level_name, new_name):
    db_dict = load_full_db()
    for s in db_dict['subjects']:
        if s['name'] == old_name and s['level'] == level_name:
            s['name'] = new_name
    save_full_db(db_dict)

# --- مراجع الأسماء في القيود وجدول الأيام ---
def _swap(items, old, new):
    """new=None تعني الحذف."""
    return [new if x == old else x for x in items if not (new is None and x == old)]


def sync_teacher_refs(old, new=None):
    """قيود الأساتذة تحفظ الأسماء: تُنقل عند التعديل وتُزال عند الحذف
    (زوج مرافقة يبقى فيه أستاذ محذوف يصير خطأً صارماً لا يُحل)."""
    db_dict = load_full_db()
    c = db_dict.get('constraints') or {}
    for key in ('carpool_pairs', 'conflict_pairs'):
        if isinstance(c.get(key), list):
            if new is None:
                c[key] = [p for p in c[key] if not (isinstance(p, list) and old in p)]
            else:
                c[key] = [sorted(_swap(p, old, new)) if isinstance(p, list) else p for p in c[key]]
    if isinstance(c.get('no_first_slot_teachers'), list):
        c['no_first_slot_teachers'] = _swap(c['no_first_slot_teachers'], old, new)
    for key in ('prioritized_teachers', 'teacher_patterns', 'teacher_absences'):
        d = c.get(key)
        if isinstance(d, dict) and old in d:
            v = d.pop(old)
            if new is not None:
                d[new] = v
        elif isinstance(d, list):
            c[key] = _swap(d, old, new)
    db_dict['constraints'] = c
    save_full_db(db_dict)


def sync_level_refs(old, new=None):
    """المستوى في جدول الأيام (أساسي/احتياطي) وفي التعارض والعزل وقاعات المستوى."""
    db_dict = load_full_db()
    for slots in (db_dict.get('schedule') or {}).values():
        for slot in slots if isinstance(slots, list) else []:
            for key in ('primary_levels', 'reserve_levels'):
                if isinstance(slot, dict) and isinstance(slot.get(key), list):
                    slot[key] = _swap(slot[key], old, new)
    c = db_dict.get('constraints') or {}
    if isinstance(c.get('incompatible_levels'), list):
        if new is None:
            c['incompatible_levels'] = [p for p in c['incompatible_levels'] if not (isinstance(p, list) and old in p)]
        else:
            c['incompatible_levels'] = [sorted(_swap(p, old, new)) if isinstance(p, list) else p
                                        for p in c['incompatible_levels']]
    if isinstance(c.get('isolation_groups'), dict):
        c['isolation_groups'] = {g: _swap(lv, old, new) if isinstance(lv, list) else lv
                                 for g, lv in c['isolation_groups'].items()}
    db_dict['constraints'] = c
    lr = db_dict.get('level_rooms')
    if isinstance(lr, dict) and old in lr:
        v = lr.pop(old)
        if new is not None:
            lr[new] = v
    save_full_db(db_dict)


# --- إدارة البيانات المعقدة ---
def update_complex_state(key, data_dict, tenant_id_override=None):
    db_dict = load_full_db(tenant_id_override)
    db_dict[key] = data_dict
    save_full_db(db_dict, tenant_id_override)

# --- التراجع عن آخر تغيير في الجدول النهائي (توزيع جديد، استبدال حارس، استيراد من Excel) ---
HISTORY_KEY = 'final_history'
HISTORY_LIMIT = 5
_FINAL_KEYS = ('final_schedule', 'final_violations', 'final_replacements')


def push_resit_history(label, tenant_id_override=None):
    """يحفظ نسخة من الجدول النهائي قبل تغييره (آخر HISTORY_LIMIT نسخ)."""
    from datetime import datetime
    db_dict = load_full_db(tenant_id_override)
    if not db_dict.get('final_schedule'):
        return
    hist = db_dict.get(HISTORY_KEY)
    hist = list(hist) if isinstance(hist, list) else []
    snap = {k: db_dict.get(k) for k in _FINAL_KEYS}
    snap.update({'label': label, 'at': datetime.now().strftime('%Y-%m-%d %H:%M')})
    hist.append(snap)
    db_dict[HISTORY_KEY] = hist[-HISTORY_LIMIT:]
    save_full_db(db_dict, tenant_id_override)


def resit_undo_info(db_dict):
    hist = db_dict.get(HISTORY_KEY)
    hist = hist if isinstance(hist, list) else []
    last = hist[-1] if hist else {}
    return {'count': len(hist), 'label': last.get('label', ''), 'at': last.get('at', '')}


def undo_resit_change(tenant_id_override=None):
    """يعيد الجدول النهائي إلى ما كان عليه قبل آخر تغيير. يعيد (النسخة المستعادة، الجدول قبل التراجع) أو (None, None)."""
    db_dict = load_full_db(tenant_id_override)
    hist = db_dict.get(HISTORY_KEY)
    if not isinstance(hist, list) or not hist:
        return None, None
    snap = hist.pop()
    current = db_dict.get('final_schedule')
    for k in _FINAL_KEYS:
        db_dict[k] = snap.get(k) if snap.get(k) is not None else ([] if k != 'final_schedule' else {})
    db_dict[HISTORY_KEY] = hist
    save_full_db(db_dict, tenant_id_override)
    return snap, current
