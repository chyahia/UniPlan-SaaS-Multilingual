# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.

import sys
import os
import socket
import urllib.request

# ✨ الإصلاح السحري لمشكلة noconsole: إنشاء منافذ وهمية للطباعة
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w')

# استيراد ملف التشغيل الرئيسي
import run

FIRST_PORT = 5000


def _is_uniplan(port):
    """هل على هذا المنفذ نسخة من البرنامج تعمل مسبقاً؟"""
    try:
        # دون وسيط (proxy): إعدادات الوسيط في ويندوز قد تحوّل حتى طلبات الحاسوب نفسه
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'http://127.0.0.1:{port}/__uniplan__', timeout=1.5) as r:
            return r.read(20) == b'UniPlan'
    except Exception:
        return False


def _is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def _choose_port():
    """(المنفذ، هل البرنامج يعمل عليه مسبقاً).
    النقر مرتين على البرنامج كان يفشل بصمت في تشغيل نسخة ثانية، ولو شغل برنامج آخر
    المنفذ 5000 لفُتحت النافذة على صفحته ولم يقلع البرنامج أصلاً."""
    for port in range(FIRST_PORT, FIRST_PORT + 10):
        if _is_uniplan(port):
            return port, True
        if _is_free(port):
            return port, False
    return FIRST_PORT, False


def start_flask():
    from app import browser_launcher
    from app.browser_launcher import open_app_window, open_app_window_later
    profile = os.path.join(run.app.config['DATA_DIR'], 'browser_profile')
    port, running = _choose_port()
    url = f'http://127.0.0.1:{port}'
    if running:
        # نسخة تعمل مسبقاً (مثلاً أُغلقت نافذتها دون «إيقاف النظام»): نفتح نافذتها فقط.
        # لا نترك المتصفح مسجلاً هنا، وإلا أغلقه atexit فور خروج هذا المشغّل
        open_app_window(url, profile)
        proc = browser_launcher._browser_process
        browser_launcher._browser_process = None
        # إن بقيت النافذة الجديدة مفتوحة (لم تسلّم الرابط لنافذة قديمة مفتوحة)،
        # نبلّغ الخادم برقمها ليراقبها، فيتوقف بعد ثوانٍ من إغلاقها لا بعد دقائق
        if proc is not None:
            import time
            time.sleep(6)
            if proc.poll() is None:
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    opener.open(f'{url}/__uniplan__/window?pid={proc.pid}', timeout=3).close()
                except Exception:
                    pass
        return
    # 🌐 فتح البرنامج في نافذة خاصة به بعد ثانية ونصف (حتى يقلع الخادم)،
    # وهي النافذة التي تُغلق تلقائياً عند الضغط على «إيقاف النظام»
    open_app_window_later(url, profile)
    # 🚪 إغلاق النافذة يُغلق البرنامج (إلا أثناء توليد يعمل)
    from app import desktop_lifecycle
    desktop_lifecycle.enable()
    # 🔒 127.0.0.1: البرنامج متاح لهذا الحاسوب فقط، وليس لبقية أجهزة الشبكة
    run.app.run(host='127.0.0.1', port=port, debug=False)

if __name__ == '__main__':
    # 🚀 بفضل المحول الذكي، لم نعد بحاجة لتشغيل عملية Celery فرعية هنا!
    # فقط نشغل خادم Flask وهو سيتكفل بكل شيء عبر الذاكرة الحية (RAM)
    try:
        start_flask()
    except KeyboardInterrupt:
        pass
