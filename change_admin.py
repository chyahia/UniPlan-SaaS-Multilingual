# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""استعادة حساب المدير العام عند نسيان كلمة المرور (لمن يدير خادم المنصة أو حاسوبها).

التشغيل من مجلد المشروع:
    python change_admin.py

يعمل على قاعدة البيانات التي يستعملها البرنامج نفسه (SQLite على الحاسوب، أو DATABASE_URL في السحابة).
يسأل عن اسم المستخدم (اختياري) وكلمة المرور الجديدة مرتين؛ لا تُكتب كلمة المرور في الملف.
"""
import getpass
import sys

from app import create_app
from app.cli import reset_super_admin


def main():
    app = create_app()
    with app.app_context():
        username = input('اسم المستخدم الجديد (اتركه فارغاً لإبقاء الحالي): ').strip() or None
        pw1 = getpass.getpass('كلمة المرور الجديدة: ')
        pw2 = getpass.getpass('أعد كتابتها: ')
        if pw1 != pw2:
            sys.exit('❌ كلمتا المرور غير متطابقتين.')
        try:
            name = reset_super_admin(username, pw1)
        except ValueError as e:
            sys.exit(f'❌ {e}')
        print(f'✅ يمكن للمدير العام «{name}» الدخول الآن بكلمة المرور الجديدة.')


if __name__ == '__main__':
    main()
