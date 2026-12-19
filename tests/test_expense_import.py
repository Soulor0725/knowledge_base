"""消费记录 CSV 导入回归测试（P0）

覆盖：
- 本系统导出的 GBK CSV 导出→删除→导入 完整回环（中文、逗号备注、公式前缀备注）
- Excel 常见的 UTF-8 BOM、斜杠日期、千分位金额文件
- 无效行跳过并在 details 中说明；空文件/缺表头/非 CSV 拒绝
- 未登录拒绝访问
"""
import csv
import io

import pytest

BASE = 'http://localhost:5001/api'


def _cleanup_date(client, auth, date):
    """删除指定日期的消费记录，保证测试前后环境干净"""
    r = client.get(f'{BASE}/expenses', headers=auth,
                   params={'date': date, 'page': 1, 'page_size': 15})
    if r.status_code == 200:
        for rec in r.json().get('records', []):
            client.delete(f'{BASE}/expenses/{rec["id"]}', headers=auth)


def _list_date(client, auth, date):
    r = client.get(f'{BASE}/expenses', headers=auth,
                   params={'date': date, 'page': 1, 'page_size': 15})
    assert r.status_code == 200
    return r.json().get('records', [])


def _upload(client, auth, filename, content, field='file'):
    # client session 默认带 Content-Type: application/json，上传 multipart 时必须去掉，
    # 否则 requests 不会生成 multipart boundary，后端收不到文件
    headers = {'Authorization': auth['Authorization'], 'Content-Type': None}
    return client.post(f'{BASE}/expenses/import', headers=headers,
                       files={field: (filename, content, 'text/csv')})


@pytest.mark.p0
class TestExpenseImport:
    def test_export_then_import_roundtrip(self, auth, client):
        """刚导出的 CSV 删除原记录后可以原样导入回来"""
        date = '2026-08-15'
        _cleanup_date(client, auth, date)
        try:
            rows = [
                {'category': '交通', 'amount': 12.5, 'date': date, 'remark': '地铁'},
                {'category': '餐饮', 'amount': 23.0, 'date': date, 'remark': '午饭, 公司附近'},
                {'category': '其他', 'amount': 0.01, 'date': date, 'remark': '=1+1'},
            ]
            for row in rows:
                r = client.post(f'{BASE}/expenses', headers=auth, json=row)
                assert r.status_code == 201

            export_r = client.get(f'{BASE}/expenses/export', headers=auth,
                                  params={'date': date})
            assert export_r.status_code == 200
            raw = export_r.content
            # 导出文件为 GBK 编码，表头为 ID,分类,金额,日期,备注
            exported_text = raw.decode('gbk')
            assert exported_text.splitlines()[0] == 'ID,分类,金额,日期,备注'
            assert '餐饮' in exported_text and '午饭, 公司附近' in exported_text

            _cleanup_date(client, auth, date)
            assert _list_date(client, auth, date) == []

            import_r = _upload(client, auth, 'expense_record_20260815.csv', raw)
            assert import_r.status_code == 200, import_r.text
            data = import_r.json()
            assert data['inserted'] == 3
            assert data['skipped'] == 0
            assert '导入完成' in data['message']

            records = _list_date(client, auth, date)
            assert len(records) == 3
            got = sorted((x['category'], round(x['amount'], 2), x['remark'], x['date']) for x in records)
            expected = sorted((x['category'], round(x['amount'], 2), x['remark'], x['date']) for x in rows)
            assert got == expected
        finally:
            _cleanup_date(client, auth, date)

    def test_import_utf8_bom_excel_style(self, auth, client):
        """Excel 另存的 UTF-8 BOM、2026/8/16 日期、千分位金额也能导入"""
        date = '2026-08-16'
        _cleanup_date(client, auth, date)
        try:
            out = io.StringIO()
            writer = csv.writer(out, lineterminator='\r\n')
            writer.writerow(['分类', '金额', '日期', '备注'])
            writer.writerow(['餐饮', '1,234.50', '2026/8/16', 'UTF-8 文件'])
            content = out.getvalue().encode('utf-8-sig')

            r = _upload(client, auth, 'excel_export.csv', content)
            assert r.status_code == 200, r.text
            assert r.json()['inserted'] == 1
            assert r.json()['skipped'] == 0

            records = _list_date(client, auth, date)
            assert len(records) == 1
            assert records[0]['category'] == '餐饮'
            assert round(records[0]['amount'], 2) == 1234.5
            assert records[0]['remark'] == 'UTF-8 文件'
        finally:
            _cleanup_date(client, auth, date)

    def test_import_skips_invalid_rows_with_details(self, auth, client):
        date = '2026-08-17'
        _cleanup_date(client, auth, date)
        try:
            out = io.StringIO()
            writer = csv.writer(out, lineterminator='\n')
            writer.writerow(['ID', '分类', '金额', '日期', '备注'])
            writer.writerow([1, '交通', '10.00', date, 'ok'])
            writer.writerow([2, '不存在的分类', '5.00', date, 'bad cat'])
            writer.writerow([3, '餐饮', '-5', date, 'bad amount'])
            writer.writerow([4, '餐饮', '8.00', '2026-02-30', 'bad date'])
            content = out.getvalue().encode('gbk')

            r = _upload(client, auth, 'mixed.csv', content)
            assert r.status_code == 200, r.text
            data = r.json()
            assert data['inserted'] == 1
            assert data['skipped'] == 3
            assert len(data['details']) == 3
            assert all('行' in d for d in data['details'])

            records = _list_date(client, auth, date)
            assert len(records) == 1
            assert records[0]['remark'] == 'ok'
        finally:
            _cleanup_date(client, auth, date)

    def test_import_rejects_bad_input(self, auth, client):
        # 非 CSV 扩展名
        r = _upload(client, auth, 'notes.txt', '分类,金额,日期\n餐饮,1,2026-08-18\n'.encode('gbk'))
        assert r.status_code == 400

        # 缺少表头
        r = _upload(client, auth, 'no_header.csv', '餐饮,1.00,2026-08-18\n'.encode('gbk'))
        assert r.status_code == 400
        assert '表头' in r.json()['error']

        # 只有表头
        r = _upload(client, auth, 'header_only.csv', 'ID,分类,金额,日期,备注\n'.encode('gbk'))
        assert r.status_code == 400

        # 空文件
        r = _upload(client, auth, 'empty.csv', b'')
        assert r.status_code == 400

        # 全部为无效行
        r = _upload(client, auth, 'all_bad.csv',
                    '分类,金额,日期,备注\n不存在,abc,bad,xx\n'.encode('gbk'))
        assert r.status_code == 400
        body = r.json()
        assert body['inserted'] == 0
        assert body['skipped'] == 1
        assert body['details']

    def test_import_requires_login(self, client):
        content = '分类,金额,日期,备注\n餐饮,1.00,2026-08-18,未登录\n'.encode('gbk')
        r = client.post(f'{BASE}/expenses/import',
                        files={'file': ('x.csv', content, 'text/csv')})
        assert r.status_code == 401
