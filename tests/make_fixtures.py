# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
توليد بيانات الاختبار من قاعدة بيانات حقيقية مع إخفاء الأسماء
==============================================================
يقرأ بيانات قسم واحد (التدريس + الامتحانات السداسية + الاستدراكي)
ويستبدل أسماء الأساتذة برموز مثل «أستاذ 01» قبل حفظها في tests/fixtures/.
لا تُحفظ كلمات المرور ولا الجداول المنشورة ولا النتائج السابقة.

الاستعمال (من مجلد المشروع):
    python tests/make_fixtures.py               # القسم رقم 1 من instance/saas_database.db
    python tests/make_fixtures.py 2             # قسم آخر
"""
import os
import sys
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault('APP_MODE', 'desktop')

FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')

# إعدادات لا تحتاجها الاختبارات (نتائج سابقة، جداول منشورة، ملفات تعريف محفوظة)
DROP_TEACHING_SETTINGS = {'schedule_result', 'published_schedule', 'is_published', 'saved_profiles'}
DROP_EXAM_SETTINGS = {'published_exam_schedule', 'is_exam_published',
                      'published_resit_schedule', 'is_resit_published'}
DROP_RESIT_KEYS = {'final_schedule', 'final_violations'}


def _deep_replace(obj, mapping, ordered):
    """يستبدل الأسماء في كل النصوص والمفاتيح، وداخل النصوص المخزنة بصيغة JSON."""
    if isinstance(obj, dict):
        return {_deep_replace(k, mapping, ordered): _deep_replace(v, mapping, ordered) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_deep_replace(v, mapping, ordered) for v in obj]
    if isinstance(obj, str):
        if obj in mapping:
            return mapping[obj]
        stripped = obj.strip()
        if stripped[:1] in '{[' and len(stripped) > 1:
            try:
                return json.dumps(_deep_replace(json.loads(obj), mapping, ordered), ensure_ascii=False)
            except ValueError:
                pass
        for name in ordered:  # الأطول أولاً حتى لا يُستبدل جزء من اسم أطول
            if name in obj:
                obj = obj.replace(name, mapping[name])
        return obj
    return obj


def main(tenant_id=1):
    from app import create_app
    from app.database import db, User, ResitExamData, ExamTeacher, Teacher

    app = create_app()
    os.makedirs(FIXTURES, exist_ok=True)

    with app.app_context():
        admin = User.query.filter_by(tenant_id=tenant_id, role='tenant_admin').first()
        if admin is None:
            sys.exit(f"لا يوجد رئيس قسم للقسم رقم {tenant_id}")

        client = app.test_client()
        with client.session_transaction() as s:
            s.update({'user_id': admin.id, 'username': admin.username, 'role': 'tenant_admin',
                      'tenant_id': tenant_id, 'lang': 'ar'})

        teaching = json.loads(client.get('/api/backup/export').data)
        exams = json.loads(client.get('/exams/api/backup').data)
        state = ResitExamData.query.filter_by(tenant_id=tenant_id).first()
        resit = dict(state.db_dict) if state else {}

        names = set(t.name for t in Teacher.query.filter_by(tenant_id=tenant_id))
        names |= set(t.name for t in ExamTeacher.query.filter_by(tenant_id=tenant_id))
        names |= set(resit.get('teachers', []))

    # ما لا تحتاجه الاختبارات (ولا يجوز نشره)
    teaching['users'] = []
    teaching['settings'] = [s for s in teaching['settings'] if s['key'] not in DROP_TEACHING_SETTINGS]
    exams['settings'] = [s for s in exams['settings'] if s['key'] not in DROP_EXAM_SETTINGS]
    resit = {k: v for k, v in resit.items() if k not in DROP_RESIT_KEYS}

    mapping = {n: f"أستاذ {i:02d}" for i, n in enumerate(sorted(n for n in names if n), start=1)}
    ordered = sorted(mapping, key=len, reverse=True)

    out = {'teaching.json': teaching, 'exams.json': exams, 'resit.json': resit}
    for fname, data in out.items():
        clean = _deep_replace(data, mapping, ordered)
        text = json.dumps(clean, ensure_ascii=False, indent=1)
        leaked = [n for n in ordered if n in text]
        if leaked:
            sys.exit(f"توقف: بقيت أسماء غير مخفية في {fname}: {leaked[:5]}")
        with open(os.path.join(FIXTURES, fname), 'w', encoding='utf-8') as f:
            f.write(text)
        print(f"✅ {fname}: {len(text) // 1024} KB")
    print(f"تم إخفاء {len(mapping)} اسماً.")


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
