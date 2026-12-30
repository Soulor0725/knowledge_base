"""
P0 Smoke Test — 全模块核心冒烟
运行：pytest tests/test_smoke.py -q
覆盖：注册 → 文章/分类/标签/统计/消费/销售 → 鉴权

本文件同时作为新测试架构的示范：
- 使用 conftest.py 的 auth/client fixtures（无需自行注册）
- 使用 temp_* fixtures 自动清理测试数据
- 标记 @pytest.mark.p0 以便选择性执行
"""
import pytest

from config import APP_VERSION

BASE = 'http://localhost:5001/api'


@pytest.mark.p0
@pytest.mark.smoke
class TestAuthSmoke:
    """认证模块冒烟（前置：已在 conftest.py 的 auth fixture 中完成注册+登录）"""

    def test_auth_header_present(self, auth):
        """auth fixture 返回有效 headers"""
        assert 'Authorization' in auth
        assert auth['Authorization'].startswith('Bearer ')

    def test_health_includes_version(self, client):
        """健康检查返回后端统一版本号，供页面版本徽标展示"""
        r = client.get(f'{BASE}/health')
        assert r.status_code == 200
        data = r.json()
        assert data['status'] == 'ok'
        assert data['version'] == APP_VERSION


@pytest.mark.p0
@pytest.mark.smoke
class TestArticlesSmoke:
    """知识库模块冒烟"""

    def test_list_articles(self, auth, client):
        r = client.get(f'{BASE}/articles', headers=auth)
        assert r.status_code == 200

    def test_create_article(self, auth, client):
        r = client.post(f'{BASE}/articles', headers=auth, json={
            'title': 'Smoke', 'content': 'Smoke content', 'category': '技术'
        })
        assert r.status_code == 201
        assert 'id' in r.json()

    def test_get_article_detail(self, auth, client, temp_article):
        r = client.get(f'{BASE}/articles/{temp_article}', headers=auth)
        assert r.status_code == 200

    def test_update_article(self, auth, client, temp_article):
        r = client.put(f'{BASE}/articles/{temp_article}', headers=auth, json={
            'title': 'Updated', 'content': 'Updated content'
        })
        assert r.status_code == 200

    def test_delete_article(self, auth, client, temp_article):
        r = client.delete(f'{BASE}/articles/{temp_article}', headers=auth)
        assert r.status_code == 200

    def test_list_categories(self, auth, client):
        r = client.get(f'{BASE}/categories', headers=auth)
        assert r.status_code == 200 and isinstance(r.json(), list)
        names = [category['name'] for category in r.json()]
        assert names.count('技术') == 1

    def test_list_tags(self, auth, client):
        r = client.get(f'{BASE}/tags', headers=auth)
        assert r.status_code == 200

    def test_stats(self, auth, client):
        r = client.get(f'{BASE}/stats', headers=auth)
        assert r.status_code == 200


@pytest.mark.p0
@pytest.mark.smoke
class TestExpensesSmoke:
    """消费记账模块冒烟"""

    def test_create_expense(self, auth, client):
        r = client.post(f'{BASE}/expenses', headers=auth, json={
            'category': '交通', 'amount': 99.9, 'remark': 'smoke', 'date': '2026-07-08'
        })
        assert r.status_code == 201

    def test_list_expenses(self, auth, client):
        r = client.get(f'{BASE}/expenses', headers=auth)
        assert r.status_code == 200

    def test_expense_stats(self, auth, client):
        r = client.get(f'{BASE}/expenses/stats?year=2026', headers=auth)
        assert r.status_code == 200

    def test_list_expenses_by_year_2027(self, auth, client):
        r = client.get(f'{BASE}/expenses?year=2027', headers=auth)
        assert r.status_code == 200

    def test_expense_stats_year_2027(self, auth, client):
        r = client.get(f'{BASE}/expenses/stats?year=2027', headers=auth)
        assert r.status_code == 200

    def test_expense_today_summary(self, auth, client):
        date = '2026-12-30'
        for amount in (12.34, 5.0):
            created = client.post(f'{BASE}/expenses', headers=auth, json={
                'category': '交通', 'amount': amount, 'date': date
            })
            assert created.status_code == 201, created.text

        response = client.get(f'{BASE}/expenses/today?date={date}', headers=auth)
        assert response.status_code == 200
        assert response.json()['date'] == date
        assert response.json()['count'] == 2
        assert response.json()['total'] == 17.34

    def test_expense_month_summary(self, auth, client):
        records = [
            ('2026-12-01', 12.34),
            ('2026-12-30', 5.0),
            ('2026-11-30', 100.0),
        ]
        for date, amount in records:
            response = client.post(f'{BASE}/expenses', headers=auth, json={
                'category': '交通', 'amount': amount, 'date': date
            })
            assert response.status_code == 201, response.text

        response = client.get(
            f'{BASE}/expenses/stats', headers=auth, params={'month': '2026-12'}
        )
        assert response.status_code == 200
        assert response.json()['grand_total'] == 17.34
        assert response.json()['total_count'] == 2

    def test_expense_stats_across_year_boundary(self, auth, client):
        records = [
            ('2026-11-30', 100.0),
            ('2026-12-20', 13.25),
            ('2027-01-03', 26.75),
        ]
        for date, amount in records:
            response = client.post(f'{BASE}/expenses', headers=auth, json={
                'category': '交通', 'amount': amount, 'date': date
            })
            assert response.status_code == 201, response.text

        params = {
            'start_year': '2026', 'start_month': '12',
            'end_year': '2027', 'end_month': '1',
        }
        summary = client.get(f'{BASE}/expenses/stats', headers=auth, params=params)
        monthly = client.get(f'{BASE}/expenses/stats/monthly', headers=auth, params=params)
        assert summary.status_code == 200
        assert summary.json()['total_count'] == 2
        assert summary.json()['grand_total'] == 40.0
        assert monthly.status_code == 200
        assert [item['period'] for item in monthly.json()['months']] == ['2026-12', '2027-01']

    def test_delete_expense(self, auth, client, temp_expense):
        r = client.delete(f'{BASE}/expenses/{temp_expense}', headers=auth)
        assert r.status_code == 200


@pytest.mark.p0
@pytest.mark.smoke
class TestKiwiSalesSmoke:
    """猕猴桃销售模块冒烟"""

    def test_create_kiwi(self, auth, client):
        r = client.post(f'{BASE}/kiwi-sales', headers=auth, json={
            'customer_name': 'SmokeCust', 'phone': '13800138000',
            'address': 'SmokeAddr', 'order_date': '2026-07-08',
            'quantity': 10, 'payment_amount': 500, 'status': '未发货'
        })
        assert r.status_code == 201

    def test_list_kiwi(self, auth, client):
        r = client.get(f'{BASE}/kiwi-sales', headers=auth)
        assert r.status_code == 200

    def test_kiwi_report(self, auth, client):
        r = client.get(f'{BASE}/kiwi-sales-report', headers=auth)
        assert r.status_code == 200

    def test_delete_kiwi(self, auth, client, temp_kiwi):
        r = client.delete(f'{BASE}/kiwi-sales/{temp_kiwi}', headers=auth)
        assert r.status_code == 200




@pytest.mark.p0
@pytest.mark.smoke
class TestMonthlySummarySmoke:
    """工作日报「本月事项统计」冒烟（依赖 root 的「工作日报」分类）"""

    def test_monthly_summary(self, admin_auth, client):
        # 用固定日期创建一篇带编号事项的日报，避免与已有数据冲突
        r = client.post(f'{BASE}/articles', headers=admin_auth, json={
            'title': '2026-12-31 工作日报',
            'content': '1 需求评审\n2 写代码\n3 测试',
            'category': '工作日报'
        })
        assert r.status_code == 201, r.text
        aid = r.json()['id']
        try:
            r = client.get(f'{BASE}/articles/monthly-summary?year=2026&month=12', headers=admin_auth)
            assert r.status_code == 200, r.text
            data = r.json()
            dates = [d['date'] for d in data['daily']]
            assert '2026-12-31' in dates
            day = next(d for d in data['daily'] if d['date'] == '2026-12-31')
            texts = [it['text'] for it in day['items']]
            assert '需求评审' in texts and '写代码' in texts and '测试' in texts
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=admin_auth)

    def test_monthly_summary_no_auth_401(self, client):
        r = client.get(f'{BASE}/articles/monthly-summary?year=2026&month=12')
        assert r.status_code == 401

    def test_monthly_summary_bad_param_400(self, auth, client):
        r = client.get(f'{BASE}/articles/monthly-summary?year=2026&month=13', headers=auth)
        assert r.status_code == 400

    def test_monthly_summary_export(self, admin_auth, client):
        r = client.post(f'{BASE}/articles', headers=admin_auth, json={
            'title': '2026-12-31 工作日报',
            'content': '1 需求评审\n2 写代码\n3 测试',
            'category': '工作日报'
        })
        assert r.status_code == 201, r.text
        aid = r.json()['id']
        try:
            r = client.get(f'{BASE}/articles/monthly-summary/export?year=2026&month=12', headers=admin_auth)
            assert r.status_code == 200, r.text
            assert 'text/csv' in r.headers['Content-Type']
            text = r.content.decode('gbk')
            assert '序号,日期,分组,事项' in text
            assert '需求评审' in text and '写代码' in text and '测试' in text
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=admin_auth)

    def test_monthly_summary_export_no_auth_401(self, client):
        r = client.get(f'{BASE}/articles/monthly-summary/export?year=2026&month=12')
        assert r.status_code == 401

    def test_monthly_summary_export_empty_404(self, admin_auth, client):
        r = client.get(f'{BASE}/articles/monthly-summary/export?year=2026&month=1', headers=admin_auth)
        assert r.status_code == 404

    def test_yearly_summary(self, admin_auth, client):
        r = client.post(f'{BASE}/articles', headers=admin_auth, json={
            'title': '2026-12-31 工作日报',
            'content': '1 需求评审\n2 写代码',
            'category': '工作日报'
        })
        assert r.status_code == 201, r.text
        aid = r.json()['id']
        try:
            r = client.get(f'{BASE}/articles/yearly-summary?year=2026', headers=admin_auth)
            assert r.status_code == 200, r.text
            data = r.json()
            assert data['year'] == 2026
            assert len(data['months']) == 12
            assert data['total_items'] >= 2
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=admin_auth)

    def test_yearly_summary_export(self, admin_auth, client):
        r = client.post(f'{BASE}/articles', headers=admin_auth, json={
            'title': '2026-12-31 工作日报',
            'content': '1 需求评审\n2 写代码',
            'category': '工作日报'
        })
        assert r.status_code == 201, r.text
        aid = r.json()['id']
        try:
            r = client.get(f'{BASE}/articles/yearly-summary/export?year=2026', headers=admin_auth)
            assert r.status_code == 200, r.text
            assert 'text/csv' in r.headers['Content-Type']
            text = r.content.decode('gbk')
            assert '序号,日期,分组,事项' in text
            assert '需求评审' in text
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=admin_auth)


@pytest.mark.p0
@pytest.mark.smoke
class TestSecurityHardening:
    """安全加固与数值校验冒烟"""

    def test_expense_reject_inf(self, auth, client):
        r = client.post(f'{BASE}/expenses', headers=auth, json={
            'category': '交通', 'amount': '1e999', 'date': '2026-07-08'
        })
        assert r.status_code == 400, r.text

    def test_kiwi_reject_inf(self, auth, client):
        r = client.post(f'{BASE}/kiwi-sales', headers=auth, json={
            'customer_name': 'InfCust', 'phone': '13800138000',
            'address': 'Addr', 'order_date': '2026-07-08',
            'quantity': 1, 'payment_amount': '1e999', 'status': '未发货'
        })
        assert r.status_code == 400, r.text


    def test_category_same_name_cross_user(self, auth, admin_auth, client):
        # 不同用户可创建同名分类（复合唯一，而非全局唯一）
        r = client.post(f'{BASE}/categories', headers=auth, json={'name': '跨用户同名'})
        assert r.status_code == 201, r.text
        r2 = client.post(f'{BASE}/categories', headers=admin_auth, json={'name': '跨用户同名'})
        assert r2.status_code == 201, r2.text

    def test_category_duplicate_same_user_400(self, auth, client):
        r = client.post(f'{BASE}/categories', headers=auth, json={'name': '重复分类'})
        assert r.status_code == 201, r.text
        r2 = client.post(f'{BASE}/categories', headers=auth, json={'name': '重复分类'})
        assert r2.status_code == 400, r2.text


@pytest.mark.p0
@pytest.mark.smoke
class TestAuthEdgeCases:
    """鉴权边界（不依赖 auth fixture）"""

    def test_no_token_401(self, client):
        r = client.get(f'{BASE}/articles')
        assert r.status_code == 401

    def test_invalid_token_401(self, client):
        r = client.get(f'{BASE}/articles',
                       headers={'Authorization': 'Bearer invalid.token'})
        assert r.status_code == 401

    def test_404_json(self, client):
        r = client.get(f'{BASE}/nonexist')
        assert r.status_code == 404 and 'error' in r.json()
