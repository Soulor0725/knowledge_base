"""共享测试 fixtures：在临时 SQLite 数据库和 Flask 测试客户端上运行。"""
import io
import random
import sqlite3
import string

import pytest
from passlib.hash import pbkdf2_sha256


def _random_user():
    username = 't_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    return username, 'Test1234'


class _Response:
    def __init__(self, response):
        self._response = response

    def json(self):
        return self._response.get_json()

    @property
    def text(self):
        return self._response.get_data(as_text=True)

    @property
    def content(self):
        return self._response.data

    def __getattr__(self, name):
        return getattr(self._response, name)


class _Client:
    """Keep the requests-style interface used by API tests over Flask's local client."""
    def __init__(self, client):
        self._client = client

    def request(self, method, url, **kwargs):
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        path = parsed.path or '/'
        if parsed.query:
            path = f'{path}?{parsed.query}'
        params = kwargs.pop('params', None)
        if params:
            kwargs['query_string'] = params

        files = kwargs.pop('files', None)
        if files:
            data = kwargs.setdefault('data', {})
            for field, upload in files.items():
                filename, content, content_type = upload
                if isinstance(content, str):
                    content = content.encode()
                data[field] = (io.BytesIO(content), filename, content_type)

        headers = kwargs.get('headers')
        if headers:
            kwargs['headers'] = {key: value for key, value in headers.items() if value is not None}
        return _Response(self._client.open(path, method=method, **kwargs))

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)

    def put(self, url, **kwargs):
        return self.request('PUT', url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request('DELETE', url, **kwargs)


@pytest.fixture(scope='session')
def app(tmp_path_factory):
    import db
    from app import create_app

    db_path = tmp_path_factory.mktemp('echo-test-db') / 'knowledge_base_test.db'
    original_database = db.DATABASE
    db.DATABASE = str(db_path)
    db.init_db()

    connection = sqlite3.connect(db.DATABASE)
    try:
        connection.execute(
            'INSERT INTO users (username, password, name) VALUES (?, ?, ?)',
            ('root', pbkdf2_sha256.hash('root123'), '测试管理员')
        )
        root_id = connection.execute(
            'SELECT id FROM users WHERE username = ?', ('root',)
        ).fetchone()[0]
        connection.execute(
            'INSERT INTO categories (name, color, user_id) VALUES (?, ?, ?)',
            ('工作日报', '#f472b6', root_id)
        )
        connection.commit()
    finally:
        connection.close()

    application = create_app({
        'TESTING': True,
        'SECRET_KEY': 'echo-pytest-secret-key-with-at-least-32-bytes',
    })
    yield application
    db.close_db_keeper()
    db.DATABASE = original_database


@pytest.fixture(scope='function')
def client(app):
    return _Client(app.test_client())


@pytest.fixture(scope='function')
def auth(client):
    username, password = _random_user()
    response = client.post('/api/auth/register', json={
        'username': username, 'password': password, 'name': username
    })
    assert response.status_code == 201, response.text
    headers = {'Authorization': f"Bearer {response.json()['token']}"}

    for category in ('技术', '生活', '学习', '工作'):
        created = client.post('/api/categories', headers=headers, json={'name': category})
        assert created.status_code == 201, created.text
    return headers


@pytest.fixture(scope='function')
def admin_auth(client):
    response = client.post('/api/auth/login', json={
        'username': 'root', 'password': 'root123'
    })
    assert response.status_code == 200, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


@pytest.fixture
def temp_article(auth, client):
    response = client.post('/api/articles', headers=auth, json={
        'title': 'Temp Article', 'content': 'Temp content', 'category': '技术'
    })
    assert response.status_code == 201, response.text
    article_id = response.json()['id']
    yield article_id
    client.delete(f'/api/articles/{article_id}', headers=auth)


@pytest.fixture
def temp_expense(auth, client):
    response = client.post('/api/expenses', headers=auth, json={
        'category': '交通', 'amount': 10.0, 'date': '2026-07-08'
    })
    assert response.status_code == 201, response.text
    expense_id = response.json()['id']
    yield expense_id
    client.delete(f'/api/expenses/{expense_id}', headers=auth)


@pytest.fixture
def deposit_auth(auth, client):
    response = client.post('/api/deposits/security/set-password', headers=auth,
                           json={'password': 'Test1234'})
    assert response.status_code == 201, response.text
    return {**auth, 'X-Deposit-Unlock': response.json()['token']}


@pytest.fixture
def temp_deposit(deposit_auth, client):
    from datetime import date, timedelta
    today = date.today()
    response = client.post('/api/deposits', headers=deposit_auth, json={
        'bank_name': 'Temp Bank',
        'principal': 10000,
        'interest_rate': 2.0,
        'start_date': today.isoformat(),
        'maturity_date': (today + timedelta(days=90)).isoformat(),
        'term_months': 3,
        'remind_days': 7,
    })
    assert response.status_code == 201, response.text
    deposit_id = response.json()['id']
    yield deposit_id
    client.delete(f'/api/deposits/{deposit_id}', headers=deposit_auth)


@pytest.fixture
def temp_kiwi(auth, client):
    response = client.post('/api/kiwi-sales', headers=auth, json={
        'customer_name': 'TestCust',
        'phone': '13800138000',
        'address': 'TestAddr',
        'order_date': '2026-07-08',
        'quantity': 10,
        'payment_amount': 500.0,
        'status': '未发货',
    })
    assert response.status_code == 201, response.text
    kiwi_id = response.json()['id']
    yield kiwi_id
    client.delete(f'/api/kiwi-sales/{kiwi_id}', headers=auth)
