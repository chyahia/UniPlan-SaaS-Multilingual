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



def test_repair_penalty_mirrors_the_cost_constraints():
    from app.services.algorithms import _make_repair_penalty
    ts = {'أ': {(0, 0), (1, 1)}, 'ب': {(2, 0)}, 'ج': {(0, 2)}}
    sev = {'last_slot': 'medium', 'max_sessions': 'low', 'distribution': 'high', 'non_sharing_days': 'hard',
           'teacher_pairs': 'low', 'saturday_work': 'disabled'}
    pen = _make_repair_penalty({'أ': {'distribution_rule': 'يومان متتاليان'}}, {}, 'allowed', [('أ', 'ب')], [('أ', 'ج')],
                               {'أ': 'last_2'}, 2, 5, sev, set(), {}, ts)
    assert pen('أ', 1, 2) == 0                    # يوم يعمل فيه، حصة عادية
    assert pen('أ', 1, 4) == 10                   # آخر حصتين ممنوعتان عليه (متوسطة)
    assert pen('أ', 0, 1) == 0 and pen('أ', 1, 0) == 0
    assert pen('أ', 3, 1) == 20 + 20 + 1          # يوم ثالث (قاعدة يومين) + غير متتالٍ + شريكه لا يعمل فيه
    assert pen('أ', 2, 1) >= 20 + 1 - 1           # يوم ثالث، وشريكه ب يعمل فيه فلا عقوبة شراكة
    ts['أ'].add((1, 3))
    assert pen('أ', 1, 2) == 1                    # الحصة الثالثة في اليوم تتجاوز الحد اليومي (2)
    ts['ج'] = {(4, 0)}
    assert pen('ج', 0, 1) == 100                  # أ يعمل يوم 0 وهو ممنوع من مشاركته
