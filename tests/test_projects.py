"""项目管理接口测试"""
import codecs
import csv
import io
import random
import string

import pytest

API = '/api'


def _new_user_headers(client):
    username = 'p_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = client.post(f'{API}/auth/register', json={
        'username': username, 'password': 'Test1234', 'name': username,
    })
    assert response.status_code == 201, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


def _create_project(client, headers, name='测试项目'):
    response = client.post(f'{API}/projects', headers=headers, json={
        'name': name, 'code': 'P-001', 'description': '项目测试',
    })
    assert response.status_code == 201, response.text
    return response.json()['id']


def _set_stage(client, headers, project_id, stage, **payload):
    return client.put(
        f'{API}/projects/{project_id}/stages/{stage}',
        headers=headers, json=payload)


@pytest.mark.p0
class TestProjects:
    def test_stage_tracking_and_archive_reports(self, auth, client):
        project_id = _create_project(client, auth)
        try:
            detail = client.get(f'{API}/projects/{project_id}', headers=auth)
            assert detail.status_code == 200
            project = detail.json()
            assert len(project['stages']) == 10
            assert project['stages'][3]['stage_name'] == '测试案例编写'
            assert project['stages'][8]['stage_name'] == '测试报告评审'
            assert project['progress'] == 0

            research = _set_stage(
                client, auth, project_id, 'requirements_research',
                actual_start_at='2026-10-01',
                actual_end_at='2026-10-02')
            assert research.status_code == 200, research.text
            case_stage = _set_stage(
                client, auth, project_id, 'test_case_writing',
                actual_start_at='2026-10-03',
                actual_end_at='2026-10-04',
                case_count=36)
            assert case_stage.status_code == 200, case_stage.text
            script_stage = _set_stage(
                client, auth, project_id, 'script_development',
                actual_start_at='2026-10-05',
                actual_end_at='2026-10-08',
                script_count=12)
            assert script_stage.status_code == 200, script_stage.text
            bug_stage = _set_stage(
                client, auth, project_id, 'test_results_collection',
                bug_count=7)
            assert bug_stage.status_code == 200, bug_stage.text
            assert bug_stage.json()['project']['bug_count'] == 7
            archive = _set_stage(
                client, auth, project_id, 'svn_archive',
                actual_start_at='2026-10-15',
                actual_end_at='2026-10-15')
            assert archive.status_code == 200, archive.text
            assert archive.json()['project']['status'] == '已归档'
            assert archive.json()['project']['progress'] == 100
            assert archive.json()['project']['script_count'] == 12
            assert archive.json()['project']['bug_count'] == 7

            monthly = client.get(
                f'{API}/projects/reports', headers=auth,
                params={'period': 'month', 'value': '2026-10'})
            assert monthly.status_code == 200, monthly.text
            report = monthly.json()
            assert report['summary']['project_count'] == 1
            assert report['summary']['case_count'] == 36
            assert report['summary']['script_count'] == 12
            assert report['summary']['bug_count'] == 7
            assert report['summary']['start_at'] == '2026-10-01'
            assert report['summary']['end_at'] == '2026-10-15'
            assert report['items'][0]['name'] == '测试项目'
            assert report['items'][0]['script_count'] == 12
            assert report['items'][0]['bug_count'] == 7

            yearly = client.get(
                f'{API}/projects/reports', headers=auth,
                params={'period': 'year', 'value': '2026'})
            assert yearly.status_code == 200
            assert yearly.json()['summary']['case_count'] == 36
            assert yearly.json()['summary']['script_count'] == 12
            assert yearly.json()['summary']['bug_count'] == 7

            invalid = _set_stage(
                client, auth, project_id, 'review', case_count=1)
            assert invalid.status_code == 400
            invalid_script_count = _set_stage(
                client, auth, project_id, 'review', script_count=1)
            assert invalid_script_count.status_code == 400
            negative_script_count = _set_stage(
                client, auth, project_id, 'script_development', script_count=-1)
            assert negative_script_count.status_code == 400
            wrong_bug_stage = _set_stage(
                client, auth, project_id, 'script_development', bug_count=1)
            assert wrong_bug_stage.status_code == 400
            negative_bug_count = _set_stage(
                client, auth, project_id, 'test_results_collection', bug_count=-1)
            assert negative_bug_count.status_code == 400
            invalid_time = _set_stage(
                client, auth, project_id, 'review', actual_start_at='2026-10-20T99:00')
            assert invalid_time.status_code == 400
            invalid_range = _set_stage(
                client, auth, project_id, 'review',
                actual_start_at='2026-10-20',
                actual_end_at='2026-10-19')
            assert invalid_range.status_code == 400
        finally:
            client.delete(f'{API}/projects/{project_id}', headers=auth)

    def test_archive_date_controls_month_and_user_scope(self, auth, client):
        project_id = _create_project(client, auth, name='十一月归档项目')
        other = _new_user_headers(client)
        try:
            started = _set_stage(
                client, auth, project_id, 'requirements_research',
                actual_start_at='2026-10-30')
            assert started.status_code == 200
            archived = _set_stage(
                client, auth, project_id, 'svn_archive',
                actual_start_at='2026-11-02',
                actual_end_at='2026-11-02')
            assert archived.status_code == 200
            assert archived.json()['project']['progress'] == 100

            october = client.get(
                f'{API}/projects/reports', headers=auth,
                params={'period': 'month', 'value': '2026-10'}).json()
            november = client.get(
                f'{API}/projects/reports', headers=auth,
                params={'period': 'month', 'value': '2026-11'}).json()
            assert october['summary']['project_count'] == 0
            assert november['summary']['project_count'] == 1

            assert client.get(f'{API}/projects', headers=other).json()['items'] == []
            assert client.get(
                f'{API}/projects/{project_id}', headers=other).status_code == 404
            assert client.put(
                f'{API}/projects/{project_id}/stages/review',
                headers=other, json={'remark': '越权'}).status_code == 404
        finally:
            client.delete(f'{API}/projects/{project_id}', headers=auth)

    def test_date_only_archive_on_first_day_is_included(self, auth, client):
        project_id = _create_project(client, auth, name='月初归档项目')
        try:
            archived = _set_stage(
                client, auth, project_id, 'svn_archive',
                actual_start_at='2026-10-01',
                actual_end_at='2026-10-01')
            assert archived.status_code == 200, archived.text
            assert archived.json()['project']['stages'][-1]['actual_end_at'] == '2026-10-01'

            report = client.get(
                f'{API}/projects/reports', headers=auth,
                params={'period': 'month', 'value': '2026-10'}).json()
            assert report['summary']['project_count'] == 1
            assert report['items'][0]['end_at'] == '2026-10-01'
        finally:
            client.delete(f'{API}/projects/{project_id}', headers=auth)

    def test_project_detail_shows_linked_todos_and_delete_unlinks_them(self, auth, client):
        project_id = _create_project(client, auth, name='待办关联项目')
        created = client.post(f'{API}/todos', headers=auth, json={
            'title': '执行项目测试', 'project_id': project_id,
            'project_stage_key': 'test_execution',
        })
        assert created.status_code == 201, created.text
        todo_id = created.json()['id']
        try:
            detail = client.get(
                f'{API}/projects/{project_id}', headers=auth).json()
            assert len(detail['todos']) == 1
            assert detail['todos'][0]['id'] == todo_id
            assert detail['todos'][0]['project_stage_key'] == 'test_execution'

            deleted = client.delete(f'{API}/projects/{project_id}', headers=auth)
            assert deleted.status_code == 200, deleted.text
            todo = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert todo['project_id'] is None
            assert todo['project_stage_key'] is None
            assert todo['project_name'] is None
        finally:
            client.delete(f'{API}/todos/{todo_id}', headers=auth)
            client.delete(f'{API}/projects/{project_id}', headers=auth)

    def test_export_annual_report_csv(self, auth, client):
        project_id = _create_project(client, auth, name='性能测试项目')
        try:
            assert _set_stage(
                client, auth, project_id, 'requirements_research',
                actual_start_at='2026-03-02').status_code == 200
            assert _set_stage(
                client, auth, project_id, 'test_case_writing',
                case_count=18).status_code == 200
            assert _set_stage(
                client, auth, project_id, 'script_development',
                script_count=4).status_code == 200
            assert _set_stage(
                client, auth, project_id, 'test_results_collection',
                bug_count=2).status_code == 200
            assert _set_stage(
                client, auth, project_id, 'svn_archive',
                actual_start_at='2026-09-20',
                actual_end_at='2026-09-20').status_code == 200

            response = client.get(
                f'{API}/projects/reports/export', headers=auth,
                params={'period': 'year', 'value': '2026'})
            assert response.status_code == 200, response.text
            assert response.headers['Content-Type'] == 'text/csv; charset=gbk'
            assert response.content.startswith(codecs.BOM_UTF8)
            rows = list(csv.reader(io.StringIO(
                response.content[len(codecs.BOM_UTF8):].decode('gbk'))))
            assert rows[0] == [
                '年度项目测试统计', '归档系统数', '案例总数', '脚本总数',
                'Bug总数', '周期开始', '周期结束',
            ]
            assert rows[1] == [
                '2026', '1', '18', '4', '2', '2026-03-02', '2026-09-20',
            ]
            assert rows[2] == []
            assert rows[3] == ['项目明细']
            assert rows[4] == [
                '系统 / 项目', '案例条数', '脚本数量', 'Bug数量',
                '需求调研开始', 'SVN归档完成',
            ]
            assert rows[5] == [
                '性能测试项目', '18', '4', '2', '2026-03-02', '2026-09-20',
            ]

            assert client.get(
                f'{API}/projects/reports/export',
                params={'period': 'year', 'value': '2026'}).status_code == 401
            assert client.get(
                f'{API}/projects/reports/export', headers=auth,
                params={'period': 'month', 'value': '2026-09'}).status_code == 400
        finally:
            client.delete(f'{API}/projects/{project_id}', headers=auth)

    def test_auth_and_report_validation(self, client, auth):
        assert client.get(f'{API}/projects').status_code == 401
        assert client.post(f'{API}/projects', json={'name': '未授权'}).status_code == 401
        for params in (
            {'period': 'month', 'value': '2026-13'},
            {'period': 'month', 'value': '9999-12'},
            {'period': 'year', 'value': '26'},
            {'period': 'week', 'value': '2026'},
        ):
            response = client.get(
                f'{API}/projects/reports', headers=auth, params=params)
            assert response.status_code == 400
