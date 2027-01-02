"""定期存款与站内到期提醒接口测试"""
import random
import string
from datetime import date, timedelta

import pytest

API = '/api'


def _date(offset_days=0):
    return (date.today() + timedelta(days=offset_days)).isoformat()


def _payload(**overrides):
    payload = {
        'bank_name': '工商银行',
        'account_name': '工资卡',
        'principal': 100000,
        'interest_rate': 2.1,
        'start_date': _date(0),
        'maturity_date': _date(90),
        'term_months': 3,
        'auto_renew': 0,
        'remind_days': 7,
        'remark': '测试存款',
    }
    payload.update(overrides)
    return payload


def _create(client, headers, **overrides):
    return client.post(f'{API}/deposits', headers=headers, json=_payload(**overrides))


def _new_user_headers(client):
    username = 'd_' + ''.join(random.choices(string.ascii_lowercase, k=8))
    response = client.post(f'{API}/auth/register', json={
        'username': username, 'password': 'Test1234', 'name': username,
    })
    assert response.status_code == 201, response.text
    return {'Authorization': f"Bearer {response.json()['token']}"}


def _set_or_unlock(client, headers, password='Test1234'):
    response = client.post(f'{API}/deposits/security/set-password', headers=headers,
                           json={'password': password})
    if response.status_code == 400:
        response = client.post(f'{API}/deposits/security/unlock', headers=headers,
                               json={'password': password})
    assert response.status_code in (200, 201), response.text
    return {**headers, 'X-Deposit-Unlock': response.json()['token']}


def _notifications(client, headers, **params):
    response = client.get(f'{API}/notifications', headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.p0
class TestDepositsCrud:
    def test_crud_and_interest(self, deposit_auth, client):
        start = _date(-10)
        maturity = _date(20)
        r = _create(client, deposit_auth, bank_name='招商银行', principal=10000, interest_rate=2.0,
                    start_date=start, maturity_date=maturity, term_months=12)
        assert r.status_code == 201, r.text
        deposit_id = r.json()['id']

        listed = client.get(f'{API}/deposits', headers=deposit_auth, params={'status': 'active'})
        assert listed.status_code == 200
        data = listed.json()
        assert data['total'] == 1
        record = data['records'][0]
        assert record['id'] == deposit_id
        assert record['bank_name'] == '招商银行'
        assert record['expected_interest'] == 200.0
        assert record['days_left'] == 20
        assert record['reminder_level'] is None
        assert 'user_id' not in record

        detail = client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth)
        assert detail.status_code == 200
        assert detail.json()['account_name'] == '工资卡'

        updated = client.put(f'{API}/deposits/{deposit_id}', headers=deposit_auth, json=_payload(
            bank_name='建设银行', principal=20000, interest_rate=2.0,
            start_date=start, maturity_date=maturity, term_months=12,
            auto_renew=1, remind_days=10, remark='已修改'))
        assert updated.status_code == 200, updated.text

        detail = client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth).json()
        assert detail['bank_name'] == '建设银行'
        assert detail['principal'] == 20000.0
        assert detail['auto_renew'] == 1
        assert detail['remind_days'] == 10
        assert detail['remark'] == '已修改'
        assert detail['expected_interest'] == 400.0

        deleted = client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)
        assert deleted.status_code == 200
        assert client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth).status_code == 404

    def test_interest_falls_back_to_actual_days(self, deposit_auth, client):
        r = _create(client, deposit_auth, principal=10000, interest_rate=3.65,
                    start_date=_date(-365), maturity_date=_date(0), term_months=0)
        assert r.status_code == 201, r.text
        deposit_id = r.json()['id']
        try:
            detail = client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth).json()
            assert detail['expected_interest'] == 365.0
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)

    def test_temp_deposit_fixture(self, temp_deposit, deposit_auth, client):
        detail = client.get(f'{API}/deposits/{temp_deposit}', headers=deposit_auth)
        assert detail.status_code == 200
        assert detail.json()['bank_name'] == 'Temp Bank'

    def test_search_pagination_and_status_filter(self, deposit_auth, client):
        created = []
        try:
            r1 = _create(client, deposit_auth, bank_name='招商%银行', maturity_date=_date(100))
            r2 = _create(client, deposit_auth, bank_name='平安银行', maturity_date=_date(10), remind_days=0)
            r3 = _create(client, deposit_auth, bank_name='交通银行', maturity_date=_date(200))
            created = [r1.json()['id'], r2.json()['id'], r3.json()['id']]
            assert client.post(f'{API}/deposits/{created[2]}/withdraw', headers=deposit_auth).status_code == 200

            # 通配符按字面匹配
            searched = client.get(f'{API}/deposits', headers=deposit_auth, params={'q': '%'}).json()
            assert searched['total'] == 1
            assert searched['records'][0]['bank_name'] == '招商%银行'

            # 按银行名搜索
            searched = client.get(f'{API}/deposits', headers=deposit_auth, params={'q': '平安'}).json()
            assert searched['total'] == 1
            assert searched['records'][0]['id'] == created[1]

            # 状态过滤
            withdrawn = client.get(f'{API}/deposits', headers=deposit_auth,
                                   params={'status': 'withdrawn', 'page_size': 10}).json()
            assert withdrawn['total'] == 1
            assert withdrawn['records'][0]['id'] == created[2]
            assert withdrawn['records'][0]['status'] == 'withdrawn'

            # 默认排序：存续在前，到期日升序
            all_rows = client.get(f'{API}/deposits', headers=deposit_auth,
                                  params={'status': 'all', 'page_size': 10}).json()
            assert all_rows['total'] == 3
            assert [r['id'] for r in all_rows['records']] == [created[1], created[0], created[2]]
            # 表头汇总：不受分页影响，包含当前筛选的全部记录，并按银行分组
            summary = all_rows['summary']
            assert summary['count'] == 3
            assert summary['principal_total'] == 300000.0
            assert summary['expected_interest_total'] == 1575.0
            by_bank = {group['bank_name']: group for group in summary['by_bank']}
            assert set(by_bank) == {'招商%银行', '平安银行', '交通银行'}
            assert all(group['count'] == 1 for group in by_bank.values())
            assert all(group['principal_total'] == 100000.0 for group in by_bank.values())
            assert all(group['expected_interest_total'] == 525.0 for group in by_bank.values())

            assert withdrawn['summary']['count'] == 1
            assert withdrawn['summary']['principal_total'] == 100000.0
            assert withdrawn['summary']['expected_interest_total'] == 525.0
            assert withdrawn['summary']['by_bank'] == [{
                'bank_name': '交通银行',
                'count': 1,
                'principal_total': 100000.0,
                'expected_interest_total': 525.0,
            }]

            # 分页（每页条数最小为 5）
            page1 = client.get(f'{API}/deposits', headers=deposit_auth,
                               params={'page': 1, 'page_size': 5}).json()
            assert page1['total'] == 3
            assert len(page1['records']) == 3
            assert page1['summary']['count'] == 3
            assert page1['summary']['principal_total'] == 300000.0
            assert page1['summary']['expected_interest_total'] == 1575.0
            assert len(page1['summary']['by_bank']) == 3
        finally:
            for deposit_id in created:
                client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)


@pytest.mark.fault_tolerance
class TestDepositValidation:
    @pytest.mark.parametrize('overrides', [
        {'bank_name': ''},
        {'bank_name': '   '},
        {'bank_name': 'x' * 101},
        {'principal': 0},
        {'principal': -100},
        {'principal': 'abc'},
        {'principal': None},
        {'interest_rate': -1},
        {'interest_rate': 101},
        {'start_date': '2026-13-40'},
        {'maturity_date': ''},
        {'start_date': _date(10), 'maturity_date': _date(5)},
        {'term_months': 1.5},
        {'term_months': -1},
        {'remind_days': -1},
        {'remind_days': 366},
        {'remind_days': 1.5},
        {'auto_renew': 'maybe'},
        {'remark': 'x' * 501},
        {'account_name': 'x' * 101},
    ])
    def test_invalid_payload_rejected(self, deposit_auth, client, overrides):
        r = _create(client, deposit_auth, **overrides)
        assert r.status_code == 400, f'{overrides} -> {r.status_code} {r.text}'

    def test_invalid_json_and_filter(self, deposit_auth, client):
        r = client.post(f'{API}/deposits', headers={**deposit_auth, 'Content-Type': 'application/json'},
                        data='not-json')
        assert r.status_code == 400
        r = client.get(f'{API}/deposits', headers=deposit_auth, params={'status': 'unknown'})
        assert r.status_code == 400


@pytest.mark.security
class TestDepositsSecurity:
    def test_auth_required(self, client):
        assert client.get(f'{API}/deposits').status_code == 401
        assert client.post(f'{API}/deposits', json=_payload()).status_code == 401
        assert client.get(f'{API}/notifications').status_code == 401
        assert client.post(f'{API}/notifications/read-all').status_code == 401
        assert client.get(f'{API}/deposits/security').status_code == 401
        assert client.post(f'{API}/deposits/security/set-password',
                           json={'password': 'Test1234'}).status_code == 401
        assert client.post(f'{API}/deposits/security/unlock',
                           json={'password': 'Test1234'}).status_code == 401
        assert client.post(f'{API}/deposits/security/reset-password',
                           json={'login_password': 'Test1234',
                                 'new_password': 'Test1234'}).status_code == 401

    def test_cross_user_isolation(self, deposit_auth, client):
        r = _create(client, deposit_auth, bank_name='隔离银行', maturity_date=_date(1))
        assert r.status_code == 201
        deposit_id = r.json()['id']
        notif = _notifications(client, deposit_auth)['items'][0]
        other = _set_or_unlock(client, _new_user_headers(client))
        try:
            listed = client.get(f'{API}/deposits', headers=other).json()
            assert listed['total'] == 0
            assert listed['records'] == []

            assert client.get(f'{API}/deposits/{deposit_id}', headers=other).status_code == 404
            assert client.put(f'{API}/deposits/{deposit_id}', headers=other,
                              json=_payload()).status_code == 404
            assert client.delete(f'{API}/deposits/{deposit_id}', headers=other).status_code == 404
            assert client.post(f'{API}/deposits/{deposit_id}/withdraw',
                               headers=other).status_code == 404
            assert _notifications(client, other)['items'] == []
            assert client.post(f'{API}/notifications/{notif["id"]}/read',
                               headers=other).status_code == 404

            # 原用户数据未受影响
            own = client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth).json()
            assert own['status'] == 'active'
            assert _notifications(client, deposit_auth)['unread_count'] == 1
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)


@pytest.mark.p0
class TestDepositReminders:
    def test_notification_dedupe_and_read_state(self, deposit_auth, client):
        r = _create(client, deposit_auth, bank_name='到期银行', principal=50000,
                    maturity_date=_date(5), remind_days=7)
        assert r.status_code == 201, r.text
        deposit_id = r.json()['id']
        try:
            data = _notifications(client, deposit_auth)
            assert data['unread_count'] == 1
            assert len(data['items']) == 1
            item = data['items'][0]
            assert item['type'] == 'deposit_maturity'
            assert item['ref_id'] == deposit_id
            assert item['level'] == 'info'
            assert item['is_read'] == 0
            assert item['due_date'] == _date(5)
            assert '到期' in item['title']
            assert '到期银行' in item['content']
            assert '50,000.00' in item['content']

            # 重复拉取不产生重复通知
            data = _notifications(client, deposit_auth)
            assert len(data['items']) == 1
            assert data['unread_count'] == 1

            # 标记已读后再次同步不会重置未读
            marked = client.post(f'{API}/notifications/{item["id"]}/read', headers=deposit_auth)
            assert marked.status_code == 200
            data = _notifications(client, deposit_auth)
            assert data['unread_count'] == 0
            assert data['items'][0]['is_read'] == 1

            # 再次标记已读幂等
            again = client.post(f'{API}/notifications/{item["id"]}/read', headers=deposit_auth)
            assert again.status_code == 200

            # 仅修改不影响提醒级别的字段，不重置未读
            updated = client.put(f'{API}/deposits/{deposit_id}', headers=deposit_auth,
                                 json=_payload(bank_name='到期银行2', principal=60000,
                                               maturity_date=_date(5), remind_days=7))
            assert updated.status_code == 200
            data = _notifications(client, deposit_auth)
            assert len(data['items']) == 1
            assert data['items'][0]['is_read'] == 1
            assert '到期银行2' in data['items'][0]['content']
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)

    def test_levels_and_overdue(self, deposit_auth, client):
        created = []
        try:
            warning = _create(client, deposit_auth, bank_name='警告银行', maturity_date=_date(2),
                              start_date=_date(-30), remind_days=7).json()['id']
            today_due = _create(client, deposit_auth, bank_name='今日银行', maturity_date=_date(0),
                                start_date=_date(-30), remind_days=7).json()['id']
            overdue = _create(client, deposit_auth, bank_name='逾期银行', maturity_date=_date(-3),
                              start_date=_date(-90), remind_days=7).json()['id']
            created = [warning, today_due, overdue]

            data = _notifications(client, deposit_auth)
            by_ref = {item['ref_id']: item for item in data['items']}
            assert data['unread_count'] == 3
            assert by_ref[warning]['level'] == 'warning'
            assert '3 天内' in by_ref[warning]['title']
            assert by_ref[today_due]['level'] == 'urgent'
            assert '今日' in by_ref[today_due]['title']
            assert by_ref[overdue]['level'] == 'urgent'
            assert '逾期 3 天' in by_ref[overdue]['content']

            # 列表返回 days_left 与提醒级别
            listed = client.get(f'{API}/deposits', headers=deposit_auth,
                                params={'status': 'active', 'page_size': 15}).json()
            days = {rec['id']: rec['days_left'] for rec in listed['records']}
            assert days[overdue] == -3
            assert days[today_due] == 0
        finally:
            for deposit_id in created:
                client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)

    def test_outside_window_and_remind_days(self, deposit_auth, client):
        created = []
        try:
            future = _create(client, deposit_auth, bank_name='远期银行', maturity_date=_date(30),
                             remind_days=7).json()['id']
            zero_tomorrow = _create(client, deposit_auth, bank_name='零提醒银行',
                                    maturity_date=_date(1), remind_days=0).json()['id']
            created = [future, zero_tomorrow]
            data = _notifications(client, deposit_auth)
            assert data['items'] == []
            assert data['unread_count'] == 0

            # 修改提醒天数进入窗口后生成通知
            updated = client.put(f'{API}/deposits/{future}', headers=deposit_auth, json=_payload(
                bank_name='远期银行', maturity_date=_date(30), remind_days=60))
            assert updated.status_code == 200
            data = _notifications(client, deposit_auth)
            assert len(data['items']) == 1
            assert data['items'][0]['ref_id'] == future
            assert data['items'][0]['level'] == 'info'

            # 到期日提前到 3 天内：旧通知清理、新通知生成
            updated = client.put(f'{API}/deposits/{future}', headers=deposit_auth, json=_payload(
                bank_name='远期银行', maturity_date=_date(2), remind_days=60))
            assert updated.status_code == 200
            data = _notifications(client, deposit_auth)
            assert len(data['items']) == 1
            assert data['items'][0]['ref_id'] == future
            assert data['items'][0]['level'] == 'warning'
            assert data['items'][0]['due_date'] == _date(2)

            # 移出窗口：通知被清理
            updated = client.put(f'{API}/deposits/{future}', headers=deposit_auth, json=_payload(
                bank_name='远期银行', maturity_date=_date(30), remind_days=7))
            assert updated.status_code == 200
            data = _notifications(client, deposit_auth)
            assert data['items'] == []
        finally:
            for deposit_id in created:
                client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)

    def test_withdraw_and_delete_clear_notifications(self, deposit_auth, client):
        r = _create(client, deposit_auth, bank_name='支取银行', maturity_date=_date(0))
        deposit_id = r.json()['id']
        try:
            assert len(_notifications(client, deposit_auth)['items']) == 1
            withdraw = client.post(f'{API}/deposits/{deposit_id}/withdraw', headers=deposit_auth)
            assert withdraw.status_code == 200
            assert _notifications(client, deposit_auth)['items'] == []

            detail = client.get(f'{API}/deposits/{deposit_id}', headers=deposit_auth).json()
            assert detail['status'] == 'withdrawn'
            assert detail['withdrawn_at'] == _date(0)
            assert detail['reminder_level'] is None

            again = client.post(f'{API}/deposits/{deposit_id}/withdraw', headers=deposit_auth)
            assert again.status_code == 400

            # 已支取存款不再触发提醒
            updated = client.put(f'{API}/deposits/{deposit_id}', headers=deposit_auth,
                                 json=_payload(bank_name='支取银行', maturity_date=_date(0)))
            assert updated.status_code == 200
            assert _notifications(client, deposit_auth)['items'] == []
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)

        r = _create(client, deposit_auth, bank_name='删除银行', maturity_date=_date(0))
        deposit_id = r.json()['id']
        assert len(_notifications(client, deposit_auth)['items']) == 1
        assert client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth).status_code == 200
        assert _notifications(client, deposit_auth)['items'] == []

    def test_read_all(self, deposit_auth, client):
        created = []
        try:
            created.append(_create(client, deposit_auth, maturity_date=_date(1)).json()['id'])
            created.append(_create(client, deposit_auth, maturity_date=_date(2)).json()['id'])
            data = _notifications(client, deposit_auth)
            assert data['unread_count'] == 2

            r = client.post(f'{API}/notifications/read-all', headers=deposit_auth)
            assert r.status_code == 200
            assert r.json()['updated'] == 2
            data = _notifications(client, deposit_auth)
            assert data['unread_count'] == 0
            assert all(item['is_read'] == 1 for item in data['items'])

            r = client.post(f'{API}/notifications/read-all', headers=deposit_auth)
            assert r.status_code == 200
            assert r.json()['updated'] == 0

            unread_only = _notifications(client, deposit_auth, unread=1)
            assert unread_only['items'] == []
        finally:
            for deposit_id in created:
                client.delete(f'{API}/deposits/{deposit_id}', headers=deposit_auth)


@pytest.mark.security
class TestDepositModulePassword:
    def test_status_set_password_and_unlock_flow(self, client):
        headers = _new_user_headers(client)
        status = client.get(f'{API}/deposits/security', headers=headers)
        assert status.status_code == 200
        assert status.json() == {'has_password': False, 'unlocked': False, 'expires_in': 0}

        locked = client.get(f'{API}/deposits', headers=headers)
        assert locked.status_code == 423
        assert locked.json()['code'] == 'module_locked'

        # 首次设密校验
        assert client.post(f'{API}/deposits/security/set-password', headers=headers,
                           json={'password': '123'}).status_code == 400
        assert client.post(f'{API}/deposits/security/set-password', headers=headers,
                           json={'password': '    '}).status_code == 400
        assert client.post(f'{API}/deposits/security/set-password', headers=headers,
                           json={'password': 1234}).status_code == 400

        created = client.post(f'{API}/deposits/security/set-password', headers=headers,
                              json={'password': 'Abcd1234'})
        assert created.status_code == 201, created.text
        token = created.json()['token']
        assert created.json()['expires_in'] > 0
        unlocked_headers = {**headers, 'X-Deposit-Unlock': token}

        status = client.get(f'{API}/deposits/security', headers=unlocked_headers).json()
        assert status['has_password'] is True
        assert status['unlocked'] is True

        # 已设置后不能重复首次设密
        again = client.post(f'{API}/deposits/security/set-password', headers=headers,
                            json={'password': 'Other1234'})
        assert again.status_code == 400

        # 列表、详情、新增、编辑、支取、删除均需要解锁凭证
        payload = _payload(maturity_date=_date(30))
        r = client.post(f'{API}/deposits', headers=unlocked_headers, json=payload)
        assert r.status_code == 201, r.text
        deposit_id = r.json()['id']
        try:
            assert client.get(f'{API}/deposits', headers=unlocked_headers).status_code == 200
            assert client.get(f'{API}/deposits/{deposit_id}',
                              headers=unlocked_headers).status_code == 200
            assert client.put(f'{API}/deposits/{deposit_id}', headers=unlocked_headers,
                              json=payload).status_code == 200
            assert client.post(f'{API}/deposits/{deposit_id}/withdraw',
                               headers=unlocked_headers).status_code == 200
            assert client.delete(f'{API}/deposits/{deposit_id}',
                                 headers=unlocked_headers).status_code == 200
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=unlocked_headers)

    def test_locked_endpoints_reject_actions(self, client):
        unlocked = _set_or_unlock(client, _new_user_headers(client), 'ModPass123')
        r = _create(client, unlocked, bank_name='锁定测试', maturity_date=_date(30))
        assert r.status_code == 201, r.text
        deposit_id = r.json()['id']
        locked = {'Authorization': unlocked['Authorization']}
        try:
            assert client.get(f'{API}/deposits', headers=locked).status_code == 423
            assert client.get(f'{API}/deposits/{deposit_id}', headers=locked).status_code == 423
            assert client.put(f'{API}/deposits/{deposit_id}', headers=locked,
                              json=_payload()).status_code == 423
            assert client.post(f'{API}/deposits/{deposit_id}/withdraw',
                               headers=locked).status_code == 423
            assert client.delete(f'{API}/deposits/{deposit_id}',
                                 headers=locked).status_code == 423
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=unlocked)

    def test_wrong_password_and_token_isolation(self, client):
        headers = _new_user_headers(client)
        created = client.post(f'{API}/deposits/security/set-password', headers=headers,
                              json={'password': 'RightPass1'})
        assert created.status_code == 201, created.text

        bad = client.post(f'{API}/deposits/security/unlock', headers=headers,
                          json={'password': 'WrongPass1'})
        assert bad.status_code == 401
        assert client.get(f'{API}/deposits/security', headers=headers).json()['unlocked'] is False

        good = client.post(f'{API}/deposits/security/unlock', headers=headers,
                           json={'password': 'RightPass1'})
        assert good.status_code == 200, good.text
        token = good.json()['token']

        # 模块解锁令牌不能冒充登录 token
        module_as_login = {'Authorization': f'Bearer {token}'}
        assert client.get(f'{API}/deposits/security', headers=module_as_login).status_code == 401
        assert client.get(f'{API}/deposits', headers=module_as_login).status_code == 401

        # A 用户的模块令牌不能解锁 B 用户
        other = _new_user_headers(client)
        cross = client.get(f'{API}/deposits',
                           headers={**other, 'X-Deposit-Unlock': token})
        assert cross.status_code == 423
        # B 用户自己的密码状态独立
        assert client.get(f'{API}/deposits/security', headers=other).json()['has_password'] is False

    def test_notifications_masked_when_locked(self, client):
        unlocked = _set_or_unlock(client, _new_user_headers(client), 'ModPass123')
        created = _create(client, unlocked, bank_name='隐私银行', account_name='私房卡',
                          principal=88888, maturity_date=_date(1), remind_days=7)
        assert created.status_code == 201, created.text
        deposit_id = created.json()['id']
        locked = {'Authorization': unlocked['Authorization']}
        try:
            masked = _notifications(client, locked)
            assert masked['unread_count'] == 1
            assert len(masked['items']) == 1
            item = masked['items'][0]
            assert item['masked'] is True
            assert item['title'] == '备忘事项提醒'
            assert '隐私银行' not in item['content']
            assert '私房卡' not in item['content']
            assert '88,888' not in item['content']
            assert item['ref_id'] is None
            assert item['due_date'] is None

            visible = _notifications(client, unlocked)
            assert visible['items'][0]['masked'] is False
            assert visible['items'][0]['ref_id'] == deposit_id
            assert '隐私银行' in visible['items'][0]['content']
            assert '88,888.00' in visible['items'][0]['content']
        finally:
            client.delete(f'{API}/deposits/{deposit_id}', headers=unlocked)

    def test_reset_password_invalidates_old_token(self, client):
        headers = _new_user_headers(client)
        created = client.post(f'{API}/deposits/security/set-password', headers=headers,
                              json={'password': 'OldPass1'})
        assert created.status_code == 201, created.text
        old_headers = {**headers, 'X-Deposit-Unlock': created.json()['token']}
        assert client.get(f'{API}/deposits', headers=old_headers).status_code == 200

        # 登录密码错误不允许重置
        bad = client.post(f'{API}/deposits/security/reset-password', headers=headers,
                          json={'login_password': 'Wrong1234', 'new_password': 'NewPass1'})
        assert bad.status_code == 401
        assert client.get(f'{API}/deposits', headers=old_headers).status_code == 200

        good = client.post(f'{API}/deposits/security/reset-password', headers=headers,
                           json={'login_password': 'Test1234', 'new_password': 'NewPass1'})
        assert good.status_code == 200, good.text
        new_token = good.json()['token']

        # 旧解锁凭证立即失效，旧密码不可再解锁
        assert client.get(f'{API}/deposits', headers=old_headers).status_code == 423
        old_pw = client.post(f'{API}/deposits/security/unlock', headers=headers,
                             json={'password': 'OldPass1'})
        assert old_pw.status_code == 401
        new_pw = client.post(f'{API}/deposits/security/unlock', headers=headers,
                             json={'password': 'NewPass1'})
        assert new_pw.status_code == 200
        assert client.get(f'{API}/deposits', headers={**headers, 'X-Deposit-Unlock': new_token}).status_code == 200
