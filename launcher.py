# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.

import sys
import os

# ✨ الإصلاح السحري لمشكلة noconsole: إنشاء منافذ وهمية للطباعة
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

# استيراد ملف التشغيل الرئيسي
import run

def start_flask():
    # 🌐 فتح البرنامج في نافذة خاصة به بعد ثانية ونصف (حتى يقلع الخادم)،
    # وهي النافذة التي تُغلق تلقائياً عند الضغط على «إيقاف النظام»
    from app.browser_launcher import open_app_window_later
    open_app_window_later('http://127.0.0.1:5000',
                          os.path.join(run.app.config['DATA_DIR'], 'browser_profile'))
    # 🔒 127.0.0.1: البرنامج متاح لهذا الحاسوب فقط، وليس لبقية أجهزة الشبكة
    run.app.run(host='127.0.0.1', port=5000, debug=False)

if __name__ == '__main__':
    # 🚀 بفضل المحول الذكي، لم نعد بحاجة لتشغيل عملية Celery فرعية هنا!
    # فقط نشغل خادم Flask وهو سيتكفل بكل شيء عبر الذاكرة الحية (RAM)
    try:
        start_flask()
    except KeyboardInterrupt:
        pass