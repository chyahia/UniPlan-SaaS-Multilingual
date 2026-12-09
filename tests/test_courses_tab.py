"""إضافة المواد في الجداول الدراسية: عدم التكرار، وقائمة المستويات في الواجهة."""


def _add(c, tok, courses):
    return c.post('/api/students/bulk', json=courses, headers={'X-CSRFToken': tok}).json


def test_bulk_add_skips_existing_same_name_and_levels(hod):
    c, tok, _ = hod
    c.post('/api/levels', json={'levels': ['L1', 'L2']}, headers={'X-CSRFToken': tok})
    first = [{'name': 'Math [مح]', 'room_type': 'مدرج', 'levels': ['L1', 'L2'], 'course_nature': 'محاضرة'},
             {'name': 'Algo [أم]', 'room_type': 'عادية', 'levels': ['L1'], 'course_nature': 'أعمال موجهة'}]
    assert _add(c, tok, first)['added'] == 2
    again = _add(c, tok, first + [{'name': 'Algo [أم]', 'room_type': 'عادية', 'levels': ['L2']}])
    assert again['added'] == 1 and sorted(again['skipped']) == ['Algo [أم]', 'Math [مح]']
    courses = c.get('/api/courses').json
    assert len(courses) == 3
    shared = next(x for x in courses if x['name'] == 'Math [مح]')
    assert sorted(shared['level_list']) == ['L1', 'L2']


def test_teaching_page_has_grouped_course_styles(hod):
    c, _, _ = hod
    html = c.get('/teaching').get_data(as_text=True)
    assert 'level-group-title' in html and 'level-group-row' in html


def test_exams_page_has_grouped_subjects_style(hod):
    c, _, _ = hod
    html = c.get('/exams/').get_data(as_text=True)
    assert 'exam-level-group-row' in html


def test_resit_subjects_grouped_by_level(hod):
    c, tok, _ = hod
    h = {'X-CSRFToken': tok}
    c.post('/resit_exams/manage_data', data={'action': 'add_level', 'levels_input': 'م1\nم2'}, headers=h)
    c.post('/resit_exams/manage_data', data={'action': 'add_subject', 'level_names': 'م2', 'subject_names': 'بلاغة\nعروض'}, headers=h)
    c.post('/resit_exams/manage_data', data={'action': 'add_subject', 'level_names': 'م1', 'subject_names': 'نحو'}, headers=h)
    html = c.get('/resit_exams/manage_data').get_data(as_text=True)
    i1, i2 = html.index('🎓 م1'), html.index('🎓 م2')
    assert i1 < html.index('نحو') < i2 < html.index('بلاغة') < html.index('عروض')
