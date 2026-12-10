# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.

from app import create_app
import os

app = create_app()

if __name__ == '__main__':
    # أخذ المنفذ من متغيرات البيئة الخاصة بالسحابة، أو استخدام 5050 محلياً
    port = int(os.environ.get("PORT", 5050))
    
    # host='0.0.0.0' ضرورية في السحابة لكي يقبل الخادم الاتصالات من الإنترنت،
    # أما على الحاسوب فنكتفي بـ 127.0.0.1 حتى لا يصل إلى البرنامج أي جهاز آخر في الشبكة
    host = '127.0.0.1' if app.config.get('APP_MODE') == 'desktop' else '0.0.0.0'
    host = os.environ.get('HOST', host)

    # 🌐 على الحاسوب: فتح البرنامج تلقائياً في نافذة خاصة به بعد إقلاع الخادم
    # (لتعطيل ذلك ضع NO_BROWSER=1 في ملف .env)
    if app.config.get('APP_MODE') == 'desktop' and os.environ.get('NO_BROWSER') != '1':
        from app.browser_launcher import open_app_window_later
        open_app_window_later(f'http://127.0.0.1:{port}',
                              os.path.join(app.config['DATA_DIR'], 'browser_profile'))
        # إغلاق النافذة يُغلق البرنامج (إلا أثناء توليد يعمل)
        from app import desktop_lifecycle
        desktop_lifecycle.enable()

    app.run(host=host, port=port, debug=False)