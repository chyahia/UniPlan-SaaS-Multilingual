"""أزرار الشريط العلوي: حفظ إعدادات التوزيع في الاستدراكي فعلياً."""
def test_resit_save_solver_settings(app, hod):
    client, token, _ = hod
    r = client.post('/resit_exams/save_solver_settings', headers={'X-CSRFToken': token},
                    json={'strategy': 'student', 'duration': '45', 'destruction_rate': '30'})
    assert r.status_code == 200 and r.json['success']
    page = client.get('/resit_exams/generate_schedule').get_data(as_text=True)
    assert 'value="45"' in page and 'value="30"' in page
    assert 'id="strat_student" value="student" checked' in page


def test_resit_save_solver_settings_rejects_bad_values(hod):
    client, token, _ = hod
    r = client.post('/resit_exams/save_solver_settings', headers={'X-CSRFToken': token},
                    json={'duration': 'abc'})
    assert r.status_code == 400 and not r.json['success']


def test_resit_save_clamps_values(hod):
    client, token, _ = hod
    client.post('/resit_exams/save_solver_settings', headers={'X-CSRFToken': token},
                json={'strategy': 'x', 'duration': 9999, 'destruction_rate': 0})
    page = client.get('/resit_exams/generate_schedule').get_data(as_text=True)
    assert 'value="300"' in page and 'value="1"' in page


def test_about_window_unified(hod):
    """نافذة «عن البرنامج» موحّدة في البرامج الثلاثة."""
    client, _, _ = hod
    for path in ['/teaching', '/exams/', '/resit_exams/']:
        html = client.get(path).get_data(as_text=True)
        assert 'الإصدار 4.0' in html and 'أ. د. يحيى شعيب' in html, path
        assert 'الدكتور شعيب يحيى' not in html and 'النسخة السحابية' not in html, path
