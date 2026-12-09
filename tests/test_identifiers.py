"""قيد المعرّفات: «ف1» لا يطابق «ف10»، والمعرّف الأطول يُفضَّل."""
from app.services.algorithms import get_contained_identifier as gid


def test_group_numbers_do_not_overlap():
    ids = ['ف1', 'ف2', 'ف10', 'ف11']
    assert gid('نحو [أم] ف1', ids) == 'ف1'
    assert gid('نحو [أم] ف10', ids) == 'ف10'
    assert gid('نحو [أم] ف11', ids) == 'ف11'
    assert gid('نحو [أم] ف12', ids) is None          # لا معرّف لهذا الفوج
    assert gid('نحو [أم] ف1', ['ف10']) is None


def test_arabic_digits_and_text_identifiers():
    assert gid('صرف [أم] ف١٠', ['ف١', 'ف١٠']) == 'ف١٠'
    assert gid('أدب (نقد قديم) [أم]', ['(نقد قديم)', '(نقد حديث)']) == '(نقد قديم)'
    assert gid('أدب [مح]', ['ف1']) is None
    assert gid('', ['ف1']) is None and gid('x', []) is None
