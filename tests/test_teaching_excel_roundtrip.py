"""الجداول الدراسية: التصدير إلى Excel ثم الاستيراد يعيد الجدول نفسه، بمعرّفات المواد."""
import io
import json

import pytest

from test_engines import teaching_tenant  # noqa: F401 (fixture)


def _generate(app, tid):
    from app.routes.generation import background_generation_task, get_log_queue
    with app.app_context():
        q = get_log_queue(tid)
        q.clear_logs()
        q.set_running(True)
        q.set_stop_flag(False)
        background_generation_task(tid, False, ['lns'], {'lns_iterations': '10'}, 'ar')
        logs = [l for l in q.get_logs(0) if isinstance(l, str)]
    return json.loads([l for l in logs if l.startswith('DONE')][-1][4:])


def _cells(schedule, with_id=False):
    return {(lvl, d, s, lec['name'], lec.get('teacher_name') or '', lec.get('room') or '') + ((lec.get('id'),) if with_id else ())
            for lvl, grid in schedule.items() for d, day in enumerate(grid) for s, slot in enumerate(day) for lec in slot}


@pytest.fixture
def generated(app, hod, teaching_tenant):
    client, token, tid = hod
    return client, token, tid, _generate(app, tid)


def _roundtrip(client, token, res, export_url, import_url, lang):
    r = client.post(export_url, json={'schedule': res['schedule'], 'days': res['days'], 'slots': res['slots'], 'lang': lang},
                    headers={'X-CSRFToken': token})
    assert r.status_code == 200
    r2 = client.post(import_url, headers={'X-CSRFToken': token}, content_type='multipart/form-data',
                     data={'file': (io.BytesIO(r.data), 'x.xlsx'), 'days': json.dumps(res['days']), 'slots': json.dumps(res['slots'])})
    assert r2.status_code == 200 and r2.json['success'], r2.get_data(as_text=True)[:300]
    return r2.json


@pytest.mark.parametrize('lang', ['ar', 'en', 'fr'])
@pytest.mark.parametrize('kind', ['grid', 'comprehensive'])
def test_export_then_import_gives_back_the_same_schedule(app, generated, lang, kind):
    client, token, tid, res = generated
    urls = {'grid': ('/api/export_excel', '/api/import_excel'),
            'comprehensive': ('/api/export/comprehensive-list', '/api/import_comprehensive_excel')}[kind]
    imp = _roundtrip(client, token, res, *urls, lang)
    assert _cells(imp['schedule'], with_id=True) == _cells(res['schedule'], with_id=True)
    # الجدول المستورد محفوظ نتيجةً حالية
    from app.database import Setting
    with app.app_context():
        saved = json.loads(Setting.query.filter_by(key='schedule_result', tenant_id=tid).first().value)
    assert _cells(saved) == _cells(res['schedule'])


def test_compaction_works_on_an_imported_schedule(app, generated):
    client, token, tid, res = generated
    imp = _roundtrip(client, token, res, '/api/export_excel', '/api/import_excel', 'ar')
    from app.routes.generation import background_refinement_task, get_log_queue
    costs = []
    for sched in (res['schedule'], imp['schedule']):
        with app.app_context():
            q = get_log_queue(tid)
            q.clear_logs()
            q.set_running(True)
            q.set_stop_flag(False)
            background_refinement_task(tid, sched, 'balanced', [], 4, 'ar')
            logs = [l for l in q.get_logs(0) if isinstance(l, str)]
        start = next(l for l in logs if 'تكلفة القيود' in l)
        costs.append(start.split('تكلفة القيود:')[1].split('|')[0].strip())
    assert costs[0] == costs[1]     # الأداة ترى الجدول المستورد كما ترى الأصلي


def test_comprehensive_list_keeps_levels_with_a_long_common_prefix(app, hod):
    import openpyxl
    client, token, _tid = hod
    long_a = 'ماستر1 (أدب عربي حديث ومعاصر) - الفوج الأول'
    long_b = 'ماستر1 (أدب عربي حديث ومعاصر) - الفوج الثاني'
    lec = lambda n: [[[{'name': n, 'teacher_name': 'أ', 'room': 'ق1'}]]]
    r = client.post('/api/export/comprehensive-list', headers={'X-CSRFToken': token},
                    json={'schedule': {long_a: lec('م1'), long_b: lec('م2')}, 'days': ['الأحد'], 'slots': ['08:00-09:30'], 'lang': 'ar'})
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    assert len(wb.sheetnames) == 2
    assert {wb[s].cell(row=2, column=7).value for s in wb.sheetnames} == {long_a, long_b}
