"""待办事项接口测试"""
import random
import string
from datetime import date, timedelta

import pytest

API = '/api'


def _new_user_headers(client):
    username = 't_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = client.post(f'{API}/auth/register', json={
        'username': username, 'password': 'Test1234', 'name': username,
    })
    assert response.status_code == 201, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


def _create(client, headers, **overrides):
    payload = {'title': '测试待办', 'description': '说明', 'priority': 'medium'}
    payload.update(overrides)
    return client.post(f'{API}/todos', headers=headers, json=payload)


def _date(offset=0):
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.mark.p0
class TestTodosCrud:
    def test_overdue_todo_notification_dedupes_and_cleans_up(self, auth, client):
        created = _create(client, auth, title='逾期待办', due_date=_date(-2))
        assert created.status_code == 201, created.text
        todo_id = created.json()['id']

        try:
            response = client.get(f'{API}/notifications', headers=auth)
            assert response.status_code == 200, response.text
            items = [item for item in response.json()['items']
                     if item['type'] == 'todo_overdue' and item['ref_id'] == todo_id]
            assert len(items) == 1
            notification = items[0]
            assert notification['masked'] is False
            assert notification['level'] == 'urgent'
            assert notification['due_date'] == _date(-2)
            assert '逾期' in notification['content']

            marked = client.post(
                f'{API}/notifications/{notification["id"]}/read', headers=auth)
            assert marked.status_code == 200

            repeated = client.get(f'{API}/notifications', headers=auth).json()
            matching = [item for item in repeated['items']
                        if item['type'] == 'todo_overdue' and item['ref_id'] == todo_id]
            assert len(matching) == 1
            assert matching[0]['is_read'] == 1

            completed = client.put(f'{API}/todos/{todo_id}', headers=auth,
                                   json={'status': 'completed'})
            assert completed.status_code == 200, completed.text
            after_completion = client.get(f'{API}/notifications', headers=auth).json()
            assert not any(item['type'] == 'todo_overdue' and item['ref_id'] == todo_id
                           for item in after_completion['items'])
        finally:
            client.delete(f'{API}/todos/{todo_id}', headers=auth)

    def test_lifecycle_and_defaults(self, auth, client):
        created_ids = []
        try:
            r = client.post(f'{API}/todos', headers=auth, json={'title': '  买牛奶  '})
            assert r.status_code == 201, r.text
            todo_id = r.json()['id']
            created_ids.append(todo_id)

            detail = client.get(f'{API}/todos/{todo_id}', headers=auth)
            assert detail.status_code == 200
            item = detail.json()
            assert item['title'] == '买牛奶'
            assert item['description'] == ''
            assert item['priority'] == 'medium'
            assert item['status'] == 'pending'
            assert item['due_date'] is None
            assert item['completed_at'] is None
            assert item['is_overdue'] is False
            assert 'user_id' not in item

            r = _create(client, auth, title='高优先级任务', description='详细说明',
                        priority='high', due_date=_date(3))
            assert r.status_code == 201, r.text
            full_id = r.json()['id']
            created_ids.append(full_id)

            listed = client.get(f'{API}/todos', headers=auth, params={'page_size': 15})
            assert listed.status_code == 200
            data = listed.json()
            ids = [item['id'] for item in data['items']]
            assert full_id in ids and todo_id in ids
            # 高优先级排在前面
            assert ids.index(full_id) < ids.index(todo_id)
            assert data['stats']['total'] >= 2
            assert data['stats']['pending'] >= 2

            # 更新字段
            updated = client.put(f'{API}/todos/{todo_id}', headers=auth, json={
                'title': '买酸奶', 'description': '两瓶', 'priority': 'low',
                'due_date': _date(1),
            })
            assert updated.status_code == 200, updated.text
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['title'] == '买酸奶'
            assert detail['description'] == '两瓶'
            assert detail['priority'] == 'low'
            assert detail['due_date'] == _date(1)

            # 完成 / 恢复
            toggled = client.post(f'{API}/todos/{todo_id}/toggle', headers=auth)
            assert toggled.status_code == 200, toggled.text
            assert toggled.json()['status'] == 'completed'
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['status'] == 'completed'
            assert detail['completed_at']

            toggled = client.post(f'{API}/todos/{todo_id}/toggle', headers=auth)
            assert toggled.status_code == 200
            assert toggled.json()['status'] == 'pending'
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['completed_at'] is None

            # 通过 PUT 完成
            updated = client.put(f'{API}/todos/{todo_id}', headers=auth,
                                 json={'status': 'completed'})
            assert updated.status_code == 200
            assert updated.json()['status'] == 'completed'
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['completed_at']

            deleted = client.delete(f'{API}/todos/{todo_id}', headers=auth)
            assert deleted.status_code == 200
            assert client.get(f'{API}/todos/{todo_id}', headers=auth).status_code == 404
            created_ids.remove(todo_id)
        finally:
            for tid in created_ids:
                client.delete(f'{API}/todos/{tid}', headers=auth)

    def test_filters_search_stats_and_pagination(self, auth, client):
        created = []
        try:
            specs = [
                {'title': '逾期任务', 'priority': 'high', 'due_date': _date(-2)},
                {'title': '今日任务', 'priority': 'medium', 'due_date': _date(0)},
                {'title': '未来任务', 'priority': 'low', 'due_date': _date(5)},
                {'title': '已完成任务', 'priority': 'high', 'status': 'completed'},
                {'title': '百分号%任务', 'priority': 'low'},
            ]
            for spec in specs:
                r = _create(client, auth, **spec)
                assert r.status_code == 201, r.text
                created.append(r.json()['id'])

            all_data = client.get(f'{API}/todos', headers=auth,
                                  params={'page_size': 15}).json()
            assert all_data['total'] == 5
            stats = all_data['stats']
            assert stats['total'] == 5
            assert stats['pending'] == 4
            assert stats['completed'] == 1
            assert stats['overdue'] == 1
            assert stats['due_today'] == 1

            pending = client.get(f'{API}/todos', headers=auth,
                                 params={'status': 'pending'}).json()
            assert pending['total'] == 4
            assert all(item['status'] == 'pending' for item in pending['items'])

            completed = client.get(f'{API}/todos', headers=auth,
                                   params={'status': 'completed'}).json()
            assert completed['total'] == 1
            assert completed['items'][0]['title'] == '已完成任务'

            high = client.get(f'{API}/todos', headers=auth,
                              params={'priority': 'high', 'status': 'pending'}).json()
            assert high['total'] == 1
            assert high['items'][0]['title'] == '逾期任务'
            assert high['items'][0]['is_overdue'] is True

            # 通配符按字面匹配
            searched = client.get(f'{API}/todos', headers=auth,
                                  params={'q': '%'}).json()
            assert searched['total'] == 1
            assert searched['items'][0]['title'] == '百分号%任务'

            page = client.get(f'{API}/todos', headers=auth,
                              params={'page': 1, 'page_size': 5}).json()
            assert page['page_size'] == 5
            assert len(page['items']) == 5
            page2 = client.get(f'{API}/todos', headers=auth,
                               params={'page': 2, 'page_size': 5}).json()
            assert page2['items'] == []
            assert page2['total'] == 5
        finally:
            for tid in created:
                client.delete(f'{API}/todos/{tid}', headers=auth)


@pytest.mark.fault_tolerance
class TestTodoValidation:
    @pytest.mark.parametrize('overrides', [
        {'title': ''},
        {'title': '   '},
        {'title': 'x' * 201},
        {'title': 123},
        {'description': ['x']},
        {'description': 'x' * 1001},
        {'priority': 'urgent'},
        {'priority': 1},
        {'status': 'done'},
        {'status': 1},
        {'due_date': '2026-02-30'},
        {'due_date': 20260101},
    ])
    def test_invalid_create_payload(self, auth, client, overrides):
        r = _create(client, auth, **overrides)
        assert r.status_code == 400, (overrides, r.status_code, r.text)

    def test_invalid_list_params_and_json(self, auth, client):
        assert client.get(f'{API}/todos', headers=auth,
                          params={'status': 'done'}).status_code == 400
        assert client.get(f'{API}/todos', headers=auth,
                          params={'priority': 'urgent'}).status_code == 400
        r = client.post(f'{API}/todos', headers={**auth, 'Content-Type': 'application/json'},
                        data='not-json')
        assert r.status_code == 400

        created = _create(client, auth, title='校验待办')
        assert created.status_code == 201
        tid = created.json()['id']
        try:
            assert client.put(f'{API}/todos/{tid}', headers=auth,
                              json={'title': ''}).status_code == 400
            assert client.put(f'{API}/todos/{tid}', headers=auth,
                              json={'due_date': 'bad'}).status_code == 400
            assert client.put(f'{API}/todos/{tid}', headers=auth,
                              json={'priority': 'bad'}).status_code == 400
            assert client.put(f'{API}/todos/{tid}', headers=auth,
                              json={'status': 'bad'}).status_code == 400
        finally:
            client.delete(f'{API}/todos/{tid}', headers=auth)


class TestTodoProjectLinks:
    def test_project_and_stage_associations_are_scoped_and_editable(self, auth, client):
        project_response = client.post(f'{API}/projects', headers=auth, json={
            'name': '性能测试项目', 'description': '关联待办测试',
        })
        assert project_response.status_code == 201, project_response.text
        project_id = project_response.json()['id']
        other = _new_user_headers(client)
        todo_id = None
        try:
            options = client.get(f'{API}/projects/options', headers=auth).json()
            project_option = next(item for item in options['items'] if item['id'] == project_id)
            assert any(stage['stage_key'] == 'test_execution'
                       for stage in project_option['stages'])
            assert client.get(
                f'{API}/projects/options', headers=other).json()['items'] == []

            created = client.post(f'{API}/todos', headers=auth, json={
                'title': '执行性能测试', 'project_id': project_id,
                'project_stage_key': 'test_execution',
            })
            assert created.status_code == 201, created.text
            todo_id = created.json()['id']
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['project_id'] == project_id
            assert detail['project_stage_key'] == 'test_execution'
            assert detail['project_name'] == '性能测试项目'
            assert detail['project_stage_name'] == '测试执行'

            listed = client.get(
                f'{API}/todos', headers=auth, params={'page_size': 100}).json()
            listed_todo = next(item for item in listed['items'] if item['id'] == todo_id)
            assert listed_todo['project_stage_name'] == '测试执行'

            detached = client.put(
                f'{API}/todos/{todo_id}', headers=auth, json={'project_id': None})
            assert detached.status_code == 200, detached.text
            detail = client.get(f'{API}/todos/{todo_id}', headers=auth).json()
            assert detail['project_id'] is None
            assert detail['project_stage_key'] is None

            assert client.post(f'{API}/todos', headers=auth, json={
                'title': '越权关联', 'project_id': project_id,
                'project_stage_key': 'not_a_stage',
            }).status_code == 400
            assert client.post(f'{API}/todos', headers=other, json={
                'title': '越权关联', 'project_id': project_id,
                'project_stage_key': 'test_execution',
            }).status_code == 400
            assert client.post(f'{API}/todos', headers=auth, json={
                'title': '缺少项目', 'project_stage_key': 'test_execution',
            }).status_code == 400
        finally:
            if todo_id is not None:
                client.delete(f'{API}/todos/{todo_id}', headers=auth)
            client.delete(f'{API}/projects/{project_id}', headers=auth)


@pytest.mark.security
class TestTodosSecurity:
    def test_auth_required(self, client):
        assert client.get(f'{API}/todos').status_code == 401
        assert client.post(f'{API}/todos', json={'title': 'x'}).status_code == 401
        assert client.get(f'{API}/todos/1').status_code == 401
        assert client.put(f'{API}/todos/1', json={'title': 'x'}).status_code == 401
        assert client.post(f'{API}/todos/1/toggle').status_code == 401
        assert client.delete(f'{API}/todos/1').status_code == 401

    def test_cross_user_isolation(self, auth, client):
        created = _create(client, auth, title='私有待办')
        assert created.status_code == 201
        tid = created.json()['id']
        other = _new_user_headers(client)
        try:
            listed = client.get(f'{API}/todos', headers=other).json()
            assert listed['total'] == 0
            assert listed['items'] == []
            assert listed['stats']['total'] == 0

            assert client.get(f'{API}/todos/{tid}', headers=other).status_code == 404
            assert client.put(f'{API}/todos/{tid}', headers=other,
                              json={'title': '篡改'}).status_code == 404
            assert client.post(f'{API}/todos/{tid}/toggle', headers=other).status_code == 404
            assert client.delete(f'{API}/todos/{tid}', headers=other).status_code == 404

            own = client.get(f'{API}/todos/{tid}', headers=auth).json()
            assert own['title'] == '私有待办'
            assert own['status'] == 'pending'
        finally:
            client.delete(f'{API}/todos/{tid}', headers=auth)
