"""预算管理接口测试"""
import random
import string

import pytest

API = '/api'


def _new_user_headers(client):
    username = 'b_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = client.post(f'{API}/auth/register', json={
        'username': username, 'password': 'Test1234', 'name': username,
    })
    assert response.status_code == 201, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


def _add_record(client, headers, *, amount, date, category='餐饮', record_type='expense'):
    payload = {
        'category': category, 'amount': amount, 'date': date,
        'type': record_type,
    }
    response = client.post(f'{API}/expenses', headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()['id']


@pytest.mark.p0
class TestBudgetsCrud:
    def test_summary_progress_and_crud(self, auth, client):
        month = '2026-09'
        expense_ids = []
        budget_ids = []
        try:
            # 该月份支出 600 餐饮 + 100 交通，收入不计入支出
            expense_ids.append(_add_record(client, auth, amount=600, date='2026-09-05',
                                           category='餐饮'))
            expense_ids.append(_add_record(client, auth, amount=100, date='2026-09-20',
                                           category='交通'))
            expense_ids.append(_add_record(client, auth, amount=5000, date='2026-09-10',
                                           category='工资', record_type='income'))
            # 其他月份支出不应计入
            expense_ids.append(_add_record(client, auth, amount=999, date='2026-10-01',
                                           category='餐饮'))

            overall = client.post(f'{API}/budgets', headers=auth, json={
                'month': month, 'amount': 2000,
            })
            assert overall.status_code == 201, overall.text
            overall_id = overall.json()['id']
            budget_ids.append(overall_id)

            food = client.post(f'{API}/budgets', headers=auth, json={
                'month': month, 'category': '餐饮', 'amount': 500,
            })
            assert food.status_code == 201, food.text
            food_id = food.json()['id']
            budget_ids.append(food_id)

            transport = client.post(f'{API}/budgets', headers=auth, json={
                'month': month, 'category': '交通', 'amount': 200,
            })
            assert transport.status_code == 201, transport.text
            budget_ids.append(transport.json()['id'])

            summary_resp = client.get(f'{API}/budgets', headers=auth,
                                      params={'month': month})
            assert summary_resp.status_code == 200, summary_resp.text
            summary = summary_resp.json()
            assert summary['month'] == month
            assert summary['income'] == 5000.0
            assert summary['expense'] == 700.0
            assert summary['balance'] == 4300.0

            overall_data = summary['overall']
            assert overall_data['configured'] is True
            assert overall_data['id'] == overall_id
            assert overall_data['amount'] == 2000.0
            assert overall_data['spent'] == 700.0
            assert overall_data['remaining'] == 1300.0
            assert overall_data['percentage'] == 35.0
            assert overall_data['over_budget'] is False

            items = {item['category']: item for item in summary['items']}
            assert set(items) == {'餐饮', '交通'}
            assert items['餐饮']['spent'] == 600.0
            assert items['餐饮']['remaining'] == -100.0
            assert items['餐饮']['percentage'] == 120.0
            assert items['餐饮']['over_budget'] is True
            assert items['交通']['spent'] == 100.0
            assert items['交通']['remaining'] == 100.0
            assert items['交通']['percentage'] == 50.0
            assert items['交通']['over_budget'] is False
            assert summary['category_budget_total'] == 700.0

            # 同月同分类重复提交 -> 更新金额
            updated = client.post(f'{API}/budgets', headers=auth, json={
                'month': month, 'category': '餐饮', 'amount': 750,
            })
            assert updated.status_code == 200, updated.text
            assert updated.json()['updated'] is True
            assert updated.json()['id'] == food_id

            # PUT 更新金额
            put_resp = client.put(f'{API}/budgets/{food_id}', headers=auth,
                                  json={'amount': 800})
            assert put_resp.status_code == 200, put_resp.text
            summary = client.get(f'{API}/budgets', headers=auth,
                                 params={'month': month}).json()
            items = {item['category']: item for item in summary['items']}
            assert items['餐饮']['amount'] == 800.0
            assert items['餐饮']['over_budget'] is False

            # PUT 修改分类冲突
            conflict = client.put(f'{API}/budgets/{food_id}', headers=auth,
                                  json={'category': '交通'})
            assert conflict.status_code == 400

            # 删除
            deleted = client.delete(f'{API}/budgets/{food_id}', headers=auth)
            assert deleted.status_code == 200
            budget_ids.remove(food_id)
            assert client.delete(f'{API}/budgets/{food_id}', headers=auth).status_code == 404
            summary = client.get(f'{API}/budgets', headers=auth,
                                 params={'month': month}).json()
            assert all(item['category'] != '餐饮' for item in summary['items'])

            # 未设置预算的月份返回默认空汇总
            empty = client.get(f'{API}/budgets', headers=auth,
                               params={'month': '2025-01'}).json()
            assert empty['income'] == 0
            assert empty['expense'] == 0
            assert empty['balance'] == 0
            assert empty['overall']['configured'] is False
            assert empty['items'] == []
        finally:
            for bid in budget_ids:
                client.delete(f'{API}/budgets/{bid}', headers=auth)
            for eid in expense_ids:
                client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_default_month_and_zero_spend(self, auth, client):
        response = client.get(f'{API}/budgets', headers=auth)
        assert response.status_code == 200
        data = response.json()
        assert len(data['month']) == 7
        assert data['overall']['configured'] is False
        # 无任何预算记录时也应正常返回
        created = client.post(f'{API}/budgets', headers=auth, json={
            'month': data['month'], 'amount': 100,
        })
        assert created.status_code == 201, created.text
        bid = created.json()['id']
        try:
            summary = client.get(f'{API}/budgets', headers=auth,
                                 params={'month': data['month']}).json()
            assert summary['overall']['configured'] is True
            assert summary['overall']['percentage'] == 0
            assert summary['overall']['remaining'] == 100.0
        finally:
            client.delete(f'{API}/budgets/{bid}', headers=auth)


@pytest.mark.fault_tolerance
class TestBudgetValidation:
    @pytest.mark.parametrize('payload', [
        {'month': '2026-13', 'amount': 100},
        {'month': '2026-1', 'amount': 100},
        {'month': 202601, 'amount': 100},
        {'amount': 100},
        {'month': '2026-08', 'amount': 0},
        {'month': '2026-08', 'amount': -1},
        {'month': '2026-08', 'amount': 'abc'},
        {'month': '2026-08', 'amount': True},
        {'month': '2026-08', 'amount': None},
        {'month': '2026-08', 'amount': 100, 'category': '不存在'},
        {'month': '2026-08', 'amount': 100, 'category': 123},
        {'month': '2026-08', 'amount': 100, 'category': '工资'},
    ])
    def test_invalid_payload_rejected(self, auth, client, payload):
        r = client.post(f'{API}/budgets', headers=auth, json=payload)
        assert r.status_code == 400, (payload, r.status_code, r.text)

    def test_invalid_list_month_and_json(self, auth, client):
        for month in ('2026-13', '2026-1', 'abc', '2026-00'):
            r = client.get(f'{API}/budgets', headers=auth, params={'month': month})
            assert r.status_code == 400, (month, r.status_code, r.text)
        r = client.post(f'{API}/budgets', headers={**auth, 'Content-Type': 'application/json'},
                        data='not-json')
        assert r.status_code == 400


@pytest.mark.security
class TestBudgetsSecurity:
    def test_auth_required(self, client):
        assert client.get(f'{API}/budgets').status_code == 401
        assert client.post(f'{API}/budgets', json={'month': '2026-08', 'amount': 1}).status_code == 401
        assert client.put(f'{API}/budgets/1', json={'amount': 1}).status_code == 401
        assert client.delete(f'{API}/budgets/1').status_code == 401

    def test_cross_user_isolation(self, auth, client):
        month = '2026-07'
        expense_id = _add_record(client, auth, amount=300, date='2026-07-10', category='餐饮')
        created = client.post(f'{API}/budgets', headers=auth, json={
            'month': month, 'category': '餐饮', 'amount': 400,
        })
        assert created.status_code == 201, created.text
        bid = created.json()['id']
        other = _new_user_headers(client)
        try:
            other_summary = client.get(f'{API}/budgets', headers=other,
                                       params={'month': month}).json()
            assert other_summary['items'] == []
            assert other_summary['expense'] == 0
            assert other_summary['overall']['configured'] is False

            assert client.put(f'{API}/budgets/{bid}', headers=other,
                              json={'amount': 1}).status_code == 404
            assert client.delete(f'{API}/budgets/{bid}', headers=other).status_code == 404

            # 其他用户可创建相同月份/分类预算，互不影响
            other_created = client.post(f'{API}/budgets', headers=other, json={
                'month': month, 'category': '餐饮', 'amount': 100,
            })
            assert other_created.status_code == 201, other_created.text
            other_bid = other_created.json()['id']
            try:
                own_summary = client.get(f'{API}/budgets', headers=auth,
                                         params={'month': month}).json()
                assert own_summary['items'][0]['amount'] == 400.0
                assert own_summary['items'][0]['spent'] == 300.0
                assert own_summary['items'][0]['remaining'] == 100.0
            finally:
                client.delete(f'{API}/budgets/{other_bid}', headers=other)
        finally:
            client.delete(f'{API}/budgets/{bid}', headers=auth)
            client.delete(f'{API}/expenses/{expense_id}', headers=auth)
