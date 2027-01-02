"""审计加固回归测试：输入类型、边界、导出编码、上传与安全响应头。"""
import os
import sqlite3

import pytest

import db
from config import UPLOAD_FOLDER
from utils import month_to_range, year_to_range, sanitize_csv_field, verify_password

BASE = '/api'
FAKE_PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 16


@pytest.mark.p0
@pytest.mark.regression
class TestArticleAuditHardening:
    def test_draft_accepts_missing_title_and_content(self, client, auth):
        created = client.post(f'{BASE}/articles', headers=auth, json={
            'category': '技术', 'is_draft': 1,
        })
        assert created.status_code == 201, created.text
        aid = created.json()['id']
        try:
            detail = client.get(f'{BASE}/articles/{aid}', headers=auth)
            assert detail.status_code == 200
            data = detail.json()
            assert data['title'] == ''
            assert data['content'] == ''
            assert data['is_draft'] == 1

            # 更新后时间使用 SQLite CURRENT_TIMESTAMP 格式，不混入 +00:00
            updated = client.put(f'{BASE}/articles/{aid}', headers=auth, json={'title': '草案更新'})
            assert updated.status_code == 200, updated.text
            detail2 = client.get(f'{BASE}/articles/{aid}', headers=auth).json()
            assert '+' not in detail2['updated_at']
            assert len(detail2['updated_at']) == 19
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=auth)

    def test_non_str_fields_and_invalid_flags_return_400(self, client, auth):
        bad_payloads = [
            {'title': ['x'], 'content': 'ok', 'category': '技术'},
            {'title': 'ok', 'content': {'a': 1}, 'category': '技术'},
            {'title': 'ok', 'content': 'ok', 'category': 123},
            {'title': 'ok', 'content': 'ok', 'category': '技术', 'tags': ['a']},
            {'title': 'ok', 'content': 'ok', 'category': '技术', 'is_draft': 'abc'},
            {'title': 'ok', 'content': 'ok', 'category': '技术', 'is_draft': 2},
        ]
        for payload in bad_payloads:
            r = client.post(f'{BASE}/articles', headers=auth, json=payload)
            assert r.status_code == 400, (payload, r.text)

        created = client.post(f'{BASE}/articles', headers=auth, json={
            'title': 'Flag Test', 'content': 'body', 'category': '技术',
        })
        assert created.status_code == 201, created.text
        aid = created.json()['id']
        try:
            for field in ('is_favorite', 'is_draft'):
                r = client.put(f'{BASE}/articles/{aid}', headers=auth, json={field: 'maybe'})
                assert r.status_code == 400, r.text
            r = client.put(f'{BASE}/articles/{aid}', headers=auth, json={'category': '不存在的分类'})
            assert r.status_code == 400
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=auth)

    def test_category_color_validation_and_unclassified_ensure(self, client, auth):
        bad = client.post(f'{BASE}/categories', headers=auth, json={
            'name': '恶意分类', 'color': 'red;background:url(javascript:alert(1))',
        })
        assert bad.status_code == 400
        bad_type = client.post(f'{BASE}/categories', headers=auth, json={
            'name': '坏颜色', 'color': 123,
        })
        assert bad_type.status_code == 400

        good = client.post(f'{BASE}/categories', headers=auth, json={
            'name': '合法颜色分类', 'color': '#AbC123',
        })
        assert good.status_code == 201, good.text
        cat_id = good.json()['id']

        article = client.post(f'{BASE}/articles', headers=auth, json={
            'title': '未分类文章', 'content': 'body', 'category': '未分类',
        })
        assert article.status_code == 201, article.text
        aid = article.json()['id']
        try:
            names = [c['name'] for c in client.get(f'{BASE}/categories', headers=auth).json()]
            assert '未分类' in names
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=auth)
            client.delete(f'{BASE}/categories/{cat_id}', headers=auth)

    def test_summary_rejects_invalid_year_and_month(self, client, auth):
        for url in (
            f'{BASE}/articles/monthly-summary?year=abc&month=12',
            f'{BASE}/articles/monthly-summary?year=2026&month=abc',
            f'{BASE}/articles/monthly-summary?year=9999&month=12',
            f'{BASE}/articles/monthly-summary/export?year=abc&month=12',
            f'{BASE}/articles/yearly-summary?year=abc',
            f'{BASE}/articles/yearly-summary/export?year=9999',
        ):
            r = client.get(url, headers=auth)
            assert r.status_code == 400, (url, r.text)

    def test_monthly_export_handles_emoji_without_500(self, client, auth):
        category = client.post(f'{BASE}/categories', headers=auth, json={'name': '工作日报'})
        assert category.status_code == 201, category.text
        cat_id = category.json()['id']
        article = client.post(f'{BASE}/articles', headers=auth, json={
            'title': '2026-12-31 日报😀',
            'content': '1 完成测试😀事项',
            'category': '工作日报',
        })
        assert article.status_code == 201, article.text
        aid = article.json()['id']
        try:
            r = client.get(
                f'{BASE}/articles/monthly-summary/export?year=2026&month=12',
                headers=auth,
            )
            assert r.status_code == 200, r.text
            text = r.content.decode('gbk')
            assert '完成测试' in text
            assert 'filename=' in r.headers.get('Content-Disposition', '')
        finally:
            client.delete(f'{BASE}/articles/{aid}', headers=auth)
            client.delete(f'{BASE}/categories/{cat_id}', headers=auth)

    def test_upload_chinese_filename_keeps_extension_and_unique_name(self, client, auth):
        saved = []
        try:
            urls = []
            for _ in range(2):
                r = client.post(f'{BASE}/upload', headers=auth, files={
                    'file': ('测试图片.png', FAKE_PNG, 'image/png'),
                })
                assert r.status_code == 200, r.text
                data = r.json()
                assert data['filename'].endswith('.png')
                assert data['url'].endswith('.png')
                urls.append(data['url'])
                saved.append(os.path.join(UPLOAD_FOLDER, data['filename']))
            assert urls[0] != urls[1]
        finally:
            for path in saved:
                try:
                    os.remove(path)
                except OSError:
                    pass


@pytest.mark.p0
@pytest.mark.regression
class TestExpenseAuditHardening:
    def test_create_update_reject_non_str_and_long_remark(self, client, auth):
        payloads = [
            {'category': 123, 'amount': 1, 'date': '2026-01-01'},
            {'category': '交通', 'amount': 1, 'date': '2026-01-01', 'remark': ['x']},
            {'category': '交通', 'amount': 1, 'date': 20260101},
            {'category': '交通', 'amount': True, 'date': '2026-01-01'},
            {'category': '交通', 'amount': 1, 'date': '2026-01-01', 'remark': 'x' * 501},
        ]
        for payload in payloads:
            r = client.post(f'{BASE}/expenses', headers=auth, json=payload)
            assert r.status_code == 400, (payload, r.text)

        created = client.post(f'{BASE}/expenses', headers=auth, json={
            'category': '交通', 'amount': 2, 'date': '2026-01-01',
        })
        assert created.status_code == 201, created.text
        eid = created.json()['id']
        try:
            bad = client.put(f'{BASE}/expenses/{eid}', headers=auth, json={
                'category': '交通', 'amount': 2, 'date': '2026-01-01', 'remark': ['x'],
            })
            assert bad.status_code == 400
        finally:
            client.delete(f'{BASE}/expenses/{eid}', headers=auth)

    def test_stats_param_validation_and_single_digit_month_filter(self, client, auth):
        for url in (
            f'{BASE}/expenses/stats?year=abc',
            f'{BASE}/expenses/stats?month=2026-13',
            f'{BASE}/expenses/stats?start_year=2026&start_month=13',
            f'{BASE}/expenses/stats/monthly?year=abc',
            f'{BASE}/expenses/stats/monthly-by-category?year=9999',
            f'{BASE}/expenses/stats/daily?start_month=13',
            f'{BASE}/expenses/stats/category-trend?start_month=0',
        ):
            r = client.get(url, headers=auth)
            assert r.status_code == 400, (url, r.text)

        ids = []
        try:
            for date, amount in (('2026-01-15', 1.0), ('2026-11-15', 2.0)):
                created = client.post(f'{BASE}/expenses', headers=auth, json={
                    'category': '交通', 'amount': amount, 'date': date,
                })
                assert created.status_code == 201, created.text
                ids.append(created.json()['id'])

            r = client.get(
                f'{BASE}/expenses/stats?year=2026&start_month=1&end_month=1',
                headers=auth,
            )
            assert r.status_code == 200, r.text
            assert r.json()['total_count'] == 1
            assert r.json()['grand_total'] == 1.0
        finally:
            for eid in ids:
                client.delete(f'{BASE}/expenses/{eid}', headers=auth)

    def test_export_ids_limit_and_emoji_encoding(self, client, auth):
        too_many = client.post(f'{BASE}/expenses/export', headers=auth,
                               json={'ids': list(range(1, 502))})
        assert too_many.status_code == 400
        bool_id = client.post(f'{BASE}/expenses/export', headers=auth, json={'ids': [True]})
        assert bool_id.status_code == 400

        created = client.post(f'{BASE}/expenses', headers=auth, json={
            'category': '交通', 'amount': 3.5, 'date': '2026-02-02', 'remark': '打车😀',
        })
        assert created.status_code == 201, created.text
        eid = created.json()['id']
        try:
            r = client.post(f'{BASE}/expenses/export', headers=auth, json={'ids': [eid]})
            assert r.status_code == 200, r.text
            text = r.content.decode('gbk')
            assert '打车' in text
            disposition = r.headers.get('Content-Disposition', '')
            assert 'filename=' in disposition and 'filename*=UTF-8' in disposition
        finally:
            client.delete(f'{BASE}/expenses/{eid}', headers=auth)

    def test_import_csv_too_large_field_returns_400(self, client, auth):
        content = '分类,金额,日期,备注\n餐饮,10,2026-01-01,' + 'A' * 200000 + '\n'
        r = client.post(f'{BASE}/expenses/import', headers=auth, files={
            'file': ('huge_field.csv', content.encode('gbk'), 'text/csv'),
        })
        assert r.status_code == 400, r.text
        assert 'CSV' in r.json().get('error', '')


@pytest.mark.p0
@pytest.mark.regression
class TestKiwiSalesAuditHardening:
    def test_validation_rejects_bad_types_and_bounds(self, client, auth):
        base = {
            'customer_name': '校验客户', 'phone': '13800138000', 'address': '测试地址',
            'order_date': '2026-07-08', 'quantity': 1, 'payment_amount': 10,
            'status': '未发货',
        }
        bad_variants = [
            {'customer_name': ['x']},
            {'phone': 13800138000},
            {'address': {'a': 1}},
            {'order_date': 20260708},
            {'ship_date': 123},
            {'ship_date': '2026-07-01'},
            {'tracking_number': ['x']},
            {'remark': ['x']},
            {'quantity': True},
            {'quantity': 10 ** 12},
            {'payment_amount': True},
            {'status': 1},
            {'salesperson': ['x']},
        ]
        for variant in bad_variants:
            payload = {**base, **variant}
            r = client.post(f'{BASE}/kiwi-sales', headers=auth, json=payload)
            assert r.status_code == 400, (variant, r.text)

    def test_export_unicode_filter_and_invalid_year(self, client, auth):
        created = client.post(f'{BASE}/kiwi-sales', headers=auth, json={
            'customer_name': '中文客户',
            'phone': '13800138000',
            'address': '陕西省西安市雁塔区',
            'order_date': '2026-07-08',
            'quantity': 2,
            'payment_amount': 88.8,
            'status': '未发货',
            'tracking_number': 'TRACKAUDIT123',
            'salesperson': '审计员',
        })
        assert created.status_code == 201, created.text
        sid = created.json()['id']
        try:
            r = client.get(f'{BASE}/kiwi-sales/export', headers=auth,
                           params={'customer': '中文客户'})
            assert r.status_code == 200, r.text
            disposition = r.headers.get('Content-Disposition', '')
            assert disposition.startswith('attachment; filename="kiwi_sales_export_')
            assert "filename*=UTF-8''" in disposition
            assert '中文客户' in r.content.decode('gbk')

            by_tracking = client.get(f'{BASE}/kiwi-sales/export', headers=auth,
                                     params={'tracking': 'TRACKAUDIT123'})
            assert by_tracking.status_code == 200, by_tracking.text
            assert '中文客户' in by_tracking.content.decode('gbk')

            missing = client.get(f'{BASE}/kiwi-sales/export', headers=auth,
                                 params={'tracking': 'NO_SUCH_TRACKING'})
            assert missing.status_code == 404

            for url in (
                f'{BASE}/kiwi-sales?year=abc',
                f'{BASE}/kiwi-sales-report?year=abc',
                f'{BASE}/kiwi-order-source?year=abc',
                f'{BASE}/kiwi-sales-region-report?year=abc',
                f'{BASE}/kiwi-sales/export?year=abc',
                f'{BASE}/kiwi-sales?year=9999',
            ):
                bad = client.get(url, headers=auth)
                assert bad.status_code == 400, (url, bad.text)

            too_many = client.post(f'{BASE}/kiwi-sales/export', headers=auth,
                                   json={'ids': list(range(1, 502))})
            assert too_many.status_code == 400
        finally:
            client.delete(f'{BASE}/kiwi-sales/{sid}', headers=auth)


@pytest.mark.security
@pytest.mark.regression
class TestDepositAndSecurityAuditHardening:
    def test_malformed_hashes_return_401_not_500(self, client, auth):
        me = client.get(f'{BASE}/auth/me', headers=auth)
        assert me.status_code == 200
        user_id = me.json()['id']

        set_pw = client.post(f'{BASE}/deposits/security/set-password', headers=auth,
                             json={'password': 'ModPass123'})
        assert set_pw.status_code == 201, set_pw.text

        conn = sqlite3.connect(db.DATABASE)
        try:
            conn.execute(
                "UPDATE deposit_security SET password_hash = 'broken-hash' WHERE user_id = ?",
                (user_id,),
            )
            conn.execute(
                "UPDATE users SET password = 'broken-hash' WHERE id = ?",
                (user_id,),
            )
            conn.commit()
        finally:
            conn.close()

        unlock = client.post(f'{BASE}/deposits/security/unlock', headers=auth,
                             json={'password': 'ModPass123'})
        assert unlock.status_code == 401, unlock.text

        reset = client.post(f'{BASE}/deposits/security/reset-password', headers=auth,
                            json={'login_password': 'Test1234', 'new_password': 'NewPass123'})
        assert reset.status_code == 401, reset.text

    def test_unlock_rejects_overlong_password(self, client, auth):
        created = client.post(f'{BASE}/deposits/security/set-password', headers=auth,
                              json={'password': 'RightPass1'})
        assert created.status_code == 201, created.text
        r = client.post(f'{BASE}/deposits/security/unlock', headers=auth,
                        json={'password': 'x' * 5000})
        assert r.status_code == 401, r.text

    def test_metrics_optional_token_and_security_headers(self, client, monkeypatch):
        monkeypatch.delenv('METRICS_TOKEN', raising=False)
        assert client.get('/metrics').status_code == 200

        monkeypatch.setenv('METRICS_TOKEN', 'secret-metrics-token')
        unauthorized = client.get('/metrics')
        assert unauthorized.status_code == 401
        authorized = client.get('/metrics', headers={
            'Authorization': 'Bearer secret-metrics-token',
        })
        assert authorized.status_code == 200

        health = client.get(f'{BASE}/health')
        assert health.status_code == 200
        assert health.headers.get('X-Content-Type-Options') == 'nosniff'
        assert health.headers.get('X-Frame-Options') == 'DENY'
        assert health.headers.get('Referrer-Policy') == 'strict-origin-when-cross-origin'
        assert health.headers.get('Cache-Control') == 'no-store'

    def test_utils_range_edge_and_csv_sanitize(self):
        assert month_to_range('9999-12') == (None, None)
        assert year_to_range('9999') == (None, None)
        assert month_to_range('2026-1') == (None, None)
        assert verify_password('whatever', 'not-a-valid-hash') is False
        assert verify_password('whatever', None) is False
        assert sanitize_csv_field(' =1+1').startswith("'")
        assert sanitize_csv_field('\t@SUM(A1)').startswith("'")
