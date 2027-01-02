"""收支管理（收入/支出）接口测试"""
import csv
import io
import random
import string
import sqlite3

import pytest

API = '/api'


def _new_user_headers(client):
    username = 'f_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = client.post(f'{API}/auth/register', json={
        'username': username, 'password': 'Test1234', 'name': username,
    })
    assert response.status_code == 201, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


def _post(client, headers, **overrides):
    payload = {
        'category': '餐饮', 'amount': 10.0, 'date': '2026-08-10',
        'remark': 'test', 'type': 'expense',
    }
    payload.update(overrides)
    return client.post(f'{API}/expenses', headers=headers, json=payload)


def _list(client, headers, **params):
    r = client.get(f'{API}/expenses', headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.p0
class TestFinanceCrud:
    def test_income_expense_crud_and_type_filters(self, auth, client):
        created = []
        try:
            expense = _post(client, auth, category='交通', amount=12.5,
                            date='2026-08-01', remark='地铁')
            assert expense.status_code == 201, expense.text
            expense_id = expense.json()['id']
            created.append(expense_id)
            assert expense.json()['type'] == 'expense'

            income = _post(client, auth, category='工资', amount=8000,
                           date='2026-08-05', remark='八月工资', type='income')
            assert income.status_code == 201, income.text
            income_id = income.json()['id']
            created.append(income_id)
            assert income.json()['type'] == 'income'

            # 默认查询保持只返回支出
            default = _list(client, auth, month='2026-08', page_size=15)
            assert default['total'] == 1
            assert default['records'][0]['id'] == expense_id
            assert default['records'][0]['type'] == 'expense'

            income_list = _list(client, auth, type='income', month='2026-08', page_size=15)
            assert income_list['total'] == 1
            assert income_list['records'][0]['id'] == income_id
            assert income_list['records'][0]['type'] == 'income'

            all_list = _list(client, auth, type='all', month='2026-08', page_size=15)
            assert all_list['total'] == 2
            assert {rec['type'] for rec in all_list['records']} == {'expense', 'income'}

            # 更新收入记录（不传 type 时保留原类型）
            updated = client.put(f'{API}/expenses/{income_id}', headers=auth, json={
                'category': '奖金', 'amount': 9000, 'date': '2026-08-06',
                'remark': '八月奖金',
            })
            assert updated.status_code == 200, updated.text
            assert updated.json()['type'] == 'income'
            detail = _list(client, auth, type='income', month='2026-08', page_size=15)
            rec = detail['records'][0]
            assert rec['category'] == '奖金'
            assert rec['amount'] == 9000.0
            assert rec['type'] == 'income'

            # 更新类型：支出改为收入
            updated = client.put(f'{API}/expenses/{expense_id}', headers=auth, json={
                'category': '退款', 'amount': 12.5, 'date': '2026-08-01',
                'type': 'income',
            })
            assert updated.status_code == 200, updated.text
            assert updated.json()['type'] == 'income'
            assert _list(client, auth, type='expense', month='2026-08')['total'] == 0

            # 今日汇总支持类型
            today_expense = client.get(f'{API}/expenses/today', headers=auth,
                                       params={'date': '2026-08-01'}).json()
            assert today_expense['count'] == 0
            today_income = client.get(f'{API}/expenses/today', headers=auth,
                                      params={'date': '2026-08-01', 'type': 'income'}).json()
            assert today_income['count'] == 1
            assert today_income['total'] == 12.5
            today_all = client.get(f'{API}/expenses/today', headers=auth,
                                   params={'date': '2026-08-01', 'type': 'all'}).json()
            assert today_all['count'] == 1

            # 删除
            assert client.delete(f'{API}/expenses/{expense_id}', headers=auth).status_code == 200
            created.remove(expense_id)
        finally:
            for eid in created:
                client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_overview_monthly(self, auth, client):
        created = []
        try:
            for payload in (
                {'category': '餐饮', 'amount': 100, 'date': '2026-06-02'},
                {'category': '餐饮', 'amount': 50, 'date': '2026-06-03'},
                {'category': '交通', 'amount': 30, 'date': '2026-06-04'},
                {'category': '工资', 'amount': 1000, 'date': '2026-06-05', 'type': 'income'},
                {'category': '退款', 'amount': 20, 'date': '2026-06-06', 'type': 'income'},
                {'category': '餐饮', 'amount': 999, 'date': '2026-07-01'},
            ):
                r = _post(client, auth, **payload)
                assert r.status_code == 201, r.text
                created.append(r.json()['id'])

            r = client.get(f'{API}/expenses/overview', headers=auth,
                           params={'month': '2026-06'})
            assert r.status_code == 200, r.text
            data = r.json()
            assert data['month'] == '2026-06'
            assert data['income'] == {'total': 1020.0, 'count': 2}
            assert data['expense'] == {'total': 180.0, 'count': 3}
            assert data['balance'] == 840.0

            expense_cats = {item['category']: item for item in data['expense_categories']}
            assert expense_cats['餐饮']['amount'] == 150.0
            assert expense_cats['餐饮']['count'] == 2
            assert expense_cats['交通']['amount'] == 30.0
            income_cats = {item['category']: item for item in data['income_categories']}
            assert income_cats['工资']['amount'] == 1000.0
            assert income_cats['退款']['amount'] == 20.0
            assert expense_cats['餐饮']['percentage'] == round(150 / 1200 * 100, 1)

            empty = client.get(f'{API}/expenses/overview', headers=auth,
                               params={'month': '2024-01'}).json()
            assert empty['income'] == {'total': 0.0, 'count': 0}
            assert empty['expense'] == {'total': 0.0, 'count': 0}
            assert empty['balance'] == 0.0
            assert empty['income_categories'] == []
            assert empty['expense_categories'] == []
        finally:
            for eid in created:
                client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_stats_respect_type_filter(self, auth, client):
        created = []
        try:
            for payload in (
                {'category': '餐饮', 'amount': 100, 'date': '2026-05-01'},
                {'category': '交通', 'amount': 50, 'date': '2026-05-02'},
                {'category': '工资', 'amount': 1000, 'date': '2026-05-03', 'type': 'income'},
            ):
                r = _post(client, auth, **payload)
                assert r.status_code == 201, r.text
                created.append(r.json()['id'])

            params = {'year': '2026', 'type': 'expense'}
            default_stats = client.get(f'{API}/expenses/stats', headers=auth,
                                       params={'year': '2026'}).json()
            assert default_stats['grand_total'] == 150.0
            assert default_stats['total_count'] == 2

            income_stats = client.get(f'{API}/expenses/stats', headers=auth,
                                      params={**params, 'type': 'income'}).json()
            assert income_stats['grand_total'] == 1000.0
            assert income_stats['total_count'] == 1

            all_stats = client.get(f'{API}/expenses/stats', headers=auth,
                                   params={**params, 'type': 'all'}).json()
            assert all_stats['grand_total'] == 1150.0
            assert all_stats['total_count'] == 3

            # 其他统计接口同样遵守 type 过滤
            monthly = client.get(f'{API}/expenses/stats/monthly', headers=auth,
                                 params={'year': '2026', 'type': 'income'}).json()
            assert monthly['months'][0]['total'] == 1000.0
            daily = client.get(f'{API}/expenses/stats/daily', headers=auth,
                               params={'year': '2026', 'type': 'all'}).json()
            assert len(daily['daily']) == 3
        finally:
            for eid in created:
                client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_export_import_with_type_column(self, auth, client):
        created = []
        try:
            for payload in (
                {'category': '餐饮', 'amount': 25, 'date': '2026-04-10', 'remark': '午饭'},
                {'category': '工资', 'amount': 5000, 'date': '2026-04-11',
                 'remark': '工资, 到账', 'type': 'income'},
            ):
                r = _post(client, auth, **payload)
                assert r.status_code == 201, r.text
                created.append(r.json()['id'])

            exported = client.get(f'{API}/expenses/export', headers=auth, params={
                'month': '2026-04', 'type': 'all', 'include_type': '1',
            })
            assert exported.status_code == 200, exported.text
            text = exported.content.decode('gbk')
            assert text.splitlines()[0] == 'ID,类型,分类,金额,日期,备注'
            assert '收入' in text and '支出' in text
            raw = exported.content

            for eid in created:
                client.delete(f'{API}/expenses/{eid}', headers=auth)
            created.clear()

            import_r = client.post(f'{API}/expenses/import', headers={
                'Authorization': auth['Authorization'], 'Content-Type': None,
            }, files={'file': ('finance.csv', raw, 'text/csv')})
            assert import_r.status_code == 200, import_r.text
            assert import_r.json()['inserted'] == 2
            assert import_r.json()['skipped'] == 0

            records = _list(client, auth, month='2026-04', type='all',
                            page_size=15)['records']
            for rec in records:
                created.append(rec['id'])
            got = sorted((r['type'], r['category'], round(r['amount'], 2), r['remark'])
                         for r in records)
            assert got == [
                ('expense', '餐饮', 25.0, '午饭'),
                ('income', '工资', 5000.0, '工资, 到账'),
            ]

            # 旧格式（无类型列）导出保持原表头
            legacy = client.get(f'{API}/expenses/export', headers=auth,
                                params={'month': '2026-04'})
            assert legacy.status_code == 200
            assert legacy.content.decode('gbk').splitlines()[0] == 'ID,分类,金额,日期,备注'
        finally:
            for eid in created:
                client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_import_skips_invalid_type_rows(self, auth, client):
        out = io.StringIO()
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(['分类', '金额', '日期', '备注', '类型'])
        writer.writerow(['工资', '100', '2026-03-01', 'ok', '收入'])
        writer.writerow(['工资', '100', '2026-03-01', 'bad cat', '支出'])
        writer.writerow(['餐饮', '10', '2026-03-01', 'bad type', '转账'])
        content = out.getvalue().encode('gbk')
        r = client.post(f'{API}/expenses/import', headers={
            'Authorization': auth['Authorization'], 'Content-Type': None,
        }, files={'file': ('mixed_type.csv', content, 'text/csv')})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data['inserted'] == 1
        assert data['skipped'] == 2
        assert len(data['details']) == 2
        try:
            listed = _list(client, auth, type='income', month='2026-03', page_size=15)
            assert listed['total'] == 1
            assert listed['records'][0]['category'] == '工资'
        finally:
            for rec in _list(client, auth, type='all', month='2026-03', page_size=15)['records']:
                client.delete(f'{API}/expenses/{rec["id"]}', headers=auth)


@pytest.mark.fault_tolerance
class TestFinanceValidation:
    @pytest.mark.parametrize('overrides', [
        {'type': 'transfer'},
        {'type': 123},
        {'category': '工资'},
        {'category': ''},
        {'category': 123},
        {'amount': 0},
        {'amount': -5},
        {'amount': True},
        {'amount': 'abc'},
        {'date': '2026-02-30'},
    ])
    def test_invalid_create_expense(self, auth, client, overrides):
        r = _post(client, auth, **overrides)
        assert r.status_code == 400, (overrides, r.status_code, r.text)

    def test_income_category_mismatch(self, auth, client):
        # 收入分类使用支出分类名 -> 拒绝；支出使用收入分类名 -> 拒绝
        r = _post(client, auth, category='工资', type='income')
        assert r.status_code == 201, r.text
        eid = r.json()['id']
        try:
            bad = _post(client, auth, category='餐饮', type='income')
            assert bad.status_code == 400
            bad = _post(client, auth, category='工资', type='expense')
            assert bad.status_code == 400
            # 更新时类型与分类不匹配
            upd = client.put(f'{API}/expenses/{eid}', headers=auth, json={
                'category': '餐饮', 'amount': 100, 'date': '2026-08-01',
                'type': 'income',
            })
            assert upd.status_code == 400
        finally:
            client.delete(f'{API}/expenses/{eid}', headers=auth)

    def test_invalid_filters(self, auth, client):
        for params in ({'type': 'transfer'}, {'month': '2026-13'}, {'month': 'bad'}):
            r = client.get(f'{API}/expenses', headers=auth, params=params)
            assert r.status_code == 400, (params, r.status_code, r.text)
        assert client.get(f'{API}/expenses/today?type=bad', headers=auth).status_code == 400
        assert client.get(f'{API}/expenses/stats?type=bad', headers=auth).status_code == 400
        assert client.get(f'{API}/expenses/overview?month=bad', headers=auth).status_code == 400


@pytest.mark.security
class TestFinanceSecurity:
    def test_cross_user_isolation(self, auth, client):
        created_id = _post(client, auth, category='工资', amount=1000,
                           date='2026-08-10', type='income').json()['id']
        other = _new_user_headers(client)
        try:
            assert _list(client, other, type='all', month='2026-08', page_size=15)['total'] == 0
            assert client.put(f'{API}/expenses/{created_id}', headers=other, json={
                'category': '餐饮', 'amount': 1, 'date': '2026-08-10',
            }).status_code == 404
            assert client.delete(f'{API}/expenses/{created_id}', headers=other).status_code == 404
            assert client.get(f'{API}/expenses/overview', headers=other,
                              params={'month': '2026-08'}).json()['income']['total'] == 0
        finally:
            client.delete(f'{API}/expenses/{created_id}', headers=auth)

    def test_auth_required(self, client):
        assert client.get(f'{API}/expenses/overview').status_code == 401
        assert client.get(f'{API}/expenses?type=all').status_code == 401


@pytest.mark.regression
class TestSchemaMigration:
    def test_init_db_migrates_legacy_expenses_and_creates_new_tables(self, tmp_path):
        import db

        db_path = tmp_path / 'legacy.db'
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute('''
                CREATE TABLE expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    amount REAL NOT NULL,
                    remark TEXT DEFAULT '',
                    date TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    user_id INTEGER
                )
            ''')
            conn.execute(
                "INSERT INTO expenses (category, amount, remark, date, user_id) "
                "VALUES ('交通', 12.5, '旧记录', '2026-01-01', 1)")
            conn.commit()
        finally:
            conn.close()

        original = db.DATABASE
        try:
            db.DATABASE = str(db_path)
            db.close_db_keeper()
            db.init_db()
            # 幂等：再次执行不报错、不丢数据
            db.init_db()

            conn = sqlite3.connect(str(db_path))
            try:
                cols = [row[1] for row in conn.execute('PRAGMA table_info(expenses)')]
                assert 'type' in cols
                row = conn.execute(
                    'SELECT category, amount, remark, date, type FROM expenses WHERE id = 1'
                ).fetchone()
                assert row == ('交通', 12.5, '旧记录', '2026-01-01', 'expense')
                tables = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")}
                assert {'todos', 'budgets', 'notifications', 'deposits'} <= tables
                indexes = {row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'")}
                assert 'idx_expenses_user_type_date' in indexes
                assert 'idx_todos_user_status_due' in indexes
                assert 'idx_budgets_user_month_category' in indexes
            finally:
                conn.close()
        finally:
            db.close_db_keeper()
            db.DATABASE = original
