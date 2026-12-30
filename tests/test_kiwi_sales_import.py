"""猕猴桃销售订单 CSV 导入回归测试。"""
import csv
import io
import random
import string

import pytest


EXPORT_HEADERS = ['序号', '客户名', '电话', '地址', '接单日期', '状态', '运单号', '规格', '数量', '支付金额', '销售人']


@pytest.fixture
def import_client(tmp_path, monkeypatch):
    import db
    from app import create_app

    monkeypatch.setattr(db, 'DATABASE', str(tmp_path / 'kiwi_import_test.db'))
    db.init_db()
    app = create_app()
    app.config.update(TESTING=True, SECRET_KEY='kiwi-sales-import-test-key-32bytes')
    with app.test_client() as client:
        yield client


@pytest.fixture
def import_auth(import_client):
    username = 'import_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = import_client.post('/api/auth/register', json={
        'username': username,
        'password': 'Test1234',
        'name': username,
    })
    assert response.status_code == 201
    return {'Authorization': f"Bearer {response.json['token']}"}


def _unique_customer():
    return 'Import' + ''.join(random.choices(string.ascii_lowercase, k=8))


def _upload(client, auth, filename, content):
    return client.post(
        '/api/kiwi-sales/import',
        headers=auth,
        data={'file': (io.BytesIO(content), filename, 'text/csv')},
    )


@pytest.mark.p0
def test_import_exported_kiwi_sales_csv_roundtrip(import_auth, import_client):
    client = import_client
    auth = import_auth
    customer = _unique_customer()
    created = client.post('/api/kiwi-sales', headers=auth, json={
        'customer_name': customer,
        'phone': '13800138000',
        'address': '西安市测试路1号',
        'order_date': '2026-08-15',
        'status': '已发货',
        'tracking_number': 'YT123456',
        'remark': '5斤装',
        'quantity': 2,
        'payment_amount': 139.8,
        'salesperson': '测试销售',
    })
    assert created.status_code == 201

    exported = client.post(
        '/api/kiwi-sales/export',
        headers=auth,
        json={'ids': [created.json['id']]},
    )
    assert exported.status_code == 200
    assert exported.data.decode('gbk').splitlines()[0] == ','.join(EXPORT_HEADERS)

    imported = _upload(client, auth, 'kiwi_sales.csv', exported.data)
    assert imported.status_code == 200, imported.get_data(as_text=True)
    assert imported.json['inserted'] == 1
    assert imported.json['skipped'] == 0

    listed = client.get(
        '/api/kiwi-sales',
        headers=auth,
        query_string={'customer': customer, 'page': 1, 'page_size': 15},
    )
    matches = [sale for sale in listed.json['sales'] if sale['customer_name'] == customer]
    assert len(matches) == 2
    assert matches[0]['remark'] == '5斤装'
    assert matches[0]['payment_amount'] == 139.8


@pytest.mark.p0
def test_import_utf8_template_and_skips_invalid_rows(import_auth, import_client):
    client = import_client
    auth = import_auth
    customer = _unique_customer()
    output = io.StringIO()
    writer = csv.writer(output, lineterminator='\r\n')
    writer.writerow(EXPORT_HEADERS)
    writer.writerow([
        1, customer, '13800138001', '测试地址', '2026/8/16', '未发货',
        '', '10斤装', '1', '1,234.50', '模板测试',
    ])
    writer.writerow([
        2, customer, 'bad-phone', '错误地址', '2026-08-16', '未发货',
        '', '', '1', '12.00', '',
    ])

    imported = _upload(client, auth, 'template.csv', output.getvalue().encode('utf-8-sig'))
    assert imported.status_code == 200, imported.get_data(as_text=True)
    data = imported.json
    assert data['inserted'] == 1
    assert data['skipped'] == 1
    assert '第3行' in data['details'][0]

    listed = client.get(
        '/api/kiwi-sales',
        headers=auth,
        query_string={'customer': customer, 'page': 1, 'page_size': 15},
    )
    matches = [sale for sale in listed.json['sales'] if sale['customer_name'] == customer]
    assert len(matches) == 1
    assert matches[0]['order_date'] == '2026-08-16'
    assert matches[0]['payment_amount'] == 1234.5


def test_kiwi_sales_import_requires_auth(import_client):
    response = import_client.post('/api/kiwi-sales/import')
    assert response.status_code == 401


def test_kiwi_sales_import_template_uses_excel_compatible_gbk(import_auth, import_client):
    response = import_client.get('/api/kiwi-sales/import-template', headers=import_auth)
    assert response.status_code == 200
    assert response.mimetype == 'text/csv'
    assert response.data.decode('gbk').splitlines()[0] == ','.join(EXPORT_HEADERS)


@pytest.mark.p0
def test_region_report_merges_xian_address_formats(import_auth, import_client):
    client = import_client
    auth = import_auth

    for address, quantity in (
        ('陕西省西安市雁塔区科技路1号', 3),
        ('陕西西安高新区科技路2号', 4),
        ('西安市未央区科技路3号', 5),
    ):
        created = client.post('/api/kiwi-sales', headers=auth, json={
            'customer_name': '地区测试',
            'phone': '13800138000',
            'address': address,
            'order_date': '2026-08-15',
            'status': '已发货',
            'quantity': quantity,
            'payment_amount': 100,
        })
        assert created.status_code == 201

    report = client.get(
        '/api/kiwi-sales-region-report',
        headers=auth,
        query_string={'year': '2026'},
    )
    assert report.status_code == 200
    shaanxi = next(p for p in report.json['provinces'] if p['province'] == '陕西省')
    xian = next(c for c in shaanxi['cities'] if c['city'] == '西安市')
    assert xian['quantity'] == 12
    assert xian['order_count'] == 3

    detail = client.get(
        '/api/kiwi-sales',
        headers=auth,
        query_string={
            'year': '2026',
            'province': '陕西省',
            'city': '西安市',
            'page': 1,
            'page_size': 15,
        },
    )
    assert detail.status_code == 200
    assert detail.json['total'] == 3


def test_health_endpoint_reports_current_app_version(import_client):
    from config import APP_VERSION

    response = import_client.get('/api/health')
    assert response.status_code == 200
    assert response.json['version'] == APP_VERSION
