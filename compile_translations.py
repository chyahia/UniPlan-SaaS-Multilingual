# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""
تجميع ملفات الترجمة (.po → .mo) دون لمس ما لم يتغيّر
====================================================
يفعل ما يفعله «pybabel compile -d translations»، لكنه لا يكتب ملف .mo
إلا إذا اختلف ناتجه عن الملف الموجود. فلا يظهر الملفان معدّلين في git
بعد كل بناء إذا لم تتغيّر الترجمات.

التشغيل من مجلد المشروع:
    python compile_translations.py
"""
import io
import os
import sys

from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po

ROOT = os.path.dirname(os.path.abspath(__file__))
TRANSLATIONS = os.path.join(ROOT, 'translations')


def compile_one(po_path, mo_path, locale):
    """يعيد True إن كُتب ملف .mo جديد، وFalse إن كان مطابقاً."""
    with open(po_path, 'rb') as f:
        catalog = read_po(f, locale=locale)
    for message, errors in catalog.check():
        for error in errors:
            print(f'  ! {locale}: {message.id!r}: {error}')
    buf = io.BytesIO()
    write_mo(buf, catalog, use_fuzzy=False)
    data = buf.getvalue()
    if os.path.exists(mo_path):
        with open(mo_path, 'rb') as f:
            if f.read() == data:
                return False
    with open(mo_path, 'wb') as f:
        f.write(data)
    return True


def main():
    if not os.path.isdir(TRANSLATIONS):
        print('translations folder not found')
        return 1
    for locale in sorted(os.listdir(TRANSLATIONS)):
        folder = os.path.join(TRANSLATIONS, locale, 'LC_MESSAGES')
        po_path = os.path.join(folder, 'messages.po')
        if not os.path.isfile(po_path):
            continue
        mo_path = os.path.join(folder, 'messages.mo')
        try:
            changed = compile_one(po_path, mo_path, locale)
        except Exception as e:  # ملف .po تالف: يتوقف البناء
            print(f'  *** {locale}: {e}')
            return 1
        print(f'  {locale}: {"compiled" if changed else "unchanged"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
