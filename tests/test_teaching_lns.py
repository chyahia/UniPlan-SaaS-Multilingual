# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""خوارزمية LNS في الجداول الدراسية: النسخ السريع للجدول."""


def test_copy_grid_copies_lists_and_shares_lectures():
    from app.services.algorithms import _copy_grid
    lec = {'id': 1, 'name': 'م', 'teacher_name': 'أ', 'room': 'ق'}
    sol = {'L1': [[[lec], []], [[], []]]}
    cp = _copy_grid(sol)
    cp['L1'][0][0].clear()
    cp['L1'][1][1].append({'id': 2})
    assert sol == {'L1': [[[lec], []], [[], []]]}      # الأصل لم يتغير
    assert _copy_grid(sol)['L1'][0][0][0] is lec        # العنصر نفسه مشترك (لا يُعدَّل في مكانه)
