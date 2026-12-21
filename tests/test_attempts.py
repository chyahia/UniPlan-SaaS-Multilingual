# Copyright (c) 2026 Chaib Yahia. All rights reserved.
# This software is licensed under the CC BY-NC 4.0 License. Commercial use is strictly prohibited.
"""المحاولات المتعددة في توليد حراسة الامتحانات السداسية."""
import re

from test_engines import exams_tenant  # noqa: F401 (fixture)
from test_exams_algorithm import _run


def test_several_attempts_keep_the_best(app, hod, exams_tenant):
    tid, _data = exams_tenant
    res, logs = _run(app, tid, ['lns'], {'lnsIter': '3', 'lnsDestroy': '20', 'attempts': '3'})
    assert res['success'], res
    starts = [l for l in logs if 'المحاولة' in l and ' من 3' in l and '🎲' in l]
    results = [l for l in logs if l.startswith('🎲 نتيجة المحاولة')]
    chosen = [l for l in logs if l.startswith('🏆 اختيرت المحاولة')]
    assert len(starts) == 3 and len(results) == 3 and len(chosen) == 1


def test_one_attempt_by_default_and_bad_values(app, hod, exams_tenant):
    tid, _data = exams_tenant
    res, logs = _run(app, tid, ['lns'], {'lnsIter': '3', 'lnsDestroy': '20'})
    assert res['success'] and not any('🎲' in l for l in logs)
    res, logs = _run(app, tid, ['lns'], {'lnsIter': '3', 'lnsDestroy': '20', 'attempts': 'x'})
    assert res['success'] and not any('🏆' in l for l in logs)
