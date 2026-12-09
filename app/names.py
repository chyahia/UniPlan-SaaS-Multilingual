# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""مطابقة أسماء الأساتذة بين البرامج.

حساب الأستاذ مربوط بأستاذ التدريس، أما الحراسة والاستدراكي فتحفظان الأساتذة بأسمائهم.
تُطابَق الأسماء بعد توحيد ما لا يغيّر الشخص: المسافات، الهمزات، الألف المقصورة،
التاء المربوطة، التشكيل والتطويل، وحالة الأحرف اللاتينية.
"""
import re

_TASHKEEL = re.compile('[ؐ-ًؚ-ٰٟۖ-ۭـ]')
_SPACES = re.compile(r'\s+')
_DIGITS = re.compile(r'[0-9٠-٩۰-۹]+')
_MAP = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ؤ': 'و', 'ئ': 'ي'})


def name_key(name):
    """مفتاح مقارنة لاسم أستاذ (لا يُعرض ولا يُحفظ)."""
    if not name:
        return ''
    s = _TASHKEEL.sub('', str(name)).translate(_MAP)
    s = s.replace('.', ' ').replace('-', ' ')
    return _SPACES.sub(' ', s).strip().lower()


def same_person(a, b):
    return bool(a) and name_key(a) == name_key(b)


def unlinked_names(tenant_id, names):
    """الأسماء التي لا يقابلها حساب أستاذ في القسم، فلن يرى أصحابها جداولهم في البوابة.

    يعيد قائمة من {name, suggestion}: الاقتراح اسم حساب قريب جداً إن وُجد.
    """
    from difflib import get_close_matches
    from app.database import Teacher, User

    accounts = (Teacher.query.join(User, User.teacher_id == Teacher.id)
                .filter(Teacher.tenant_id == tenant_id, User.role == 'teacher').all())
    keys = {name_key(t.name): t.name for t in accounts}
    # لا يُقترح حساب مرتبط أصلاً باسم آخر في القائمة (مثلاً «أستاذ 01» لمن اسمه «أستاذ 02»)
    linked = {name_key(n) for n in names} & set(keys)
    free_keys = [k for k in keys if k not in linked]
    result, seen = [], set()
    for n in names:
        k = name_key(n)
        if not k or k in keys or k in seen:
            continue
        seen.add(k)
        # الأرقام تميّز أشخاصاً مختلفين («أستاذ 43» ليس «أستاذ 48»): لا يُقترح إلا اسم بالأرقام نفسها
        same_digits = [f for f in free_keys if _DIGITS.findall(f) == _DIGITS.findall(k)]
        close = get_close_matches(k, same_digits, n=1, cutoff=0.8)
        result.append({'name': n, 'suggestion': keys[close[0]] if close else None})
    return result
