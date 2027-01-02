"""到期备忘与站内提醒路由模块"""
import math
import time
import sqlite3
from datetime import date
from functools import wraps
from flask import request, jsonify, g
from passlib.hash import pbkdf2_sha256
from routes import deposits_bp
from config import (DEPOSIT_DEFAULT_REMIND_DAYS, DEPOSIT_REMIND_DAYS_MAX,
                    DEPOSIT_STATUSES, DEPOSIT_PASSWORD_MIN_LENGTH,
                    DEPOSIT_PASSWORD_MAX_LENGTH, DEPOSIT_UNLOCK_MINUTES,
                    DEPOSIT_UNLOCK_MAX_ATTEMPTS, LOGIN_LOCK, RATE_LIMIT_WINDOW,
                    login_attempts)
from db import get_db
from utils import safe_get_json, safe_commit, clamp_pagination, validate_date, verify_password
from auth_utils import login_required, generate_deposit_token, decode_token

_UNLOCK_HEADER = 'X-Deposit-Unlock'

_DEPOSIT_FIELDS = (
    'id, bank_name, account_name, principal, interest_rate, start_date, '
    'maturity_date, term_months, auto_renew, remind_days, status, remark, '
    'created_at, updated_at, withdrawn_at'
)


def _err(message):
    return jsonify({'error': message}), 400


def _validate_module_token(user_id, db, token=None):
    """校验模块解锁令牌是否有效，并确认密码版本匹配。"""
    token = token if token is not None else (request.headers.get(_UNLOCK_HEADER) or '').strip()
    if not token:
        return False
    payload = decode_token(token)
    if not payload or payload.get('scope') != 'deposit_unlock':
        return False
    if payload.get('user_id') != user_id:
        return False
    cursor = db.cursor()
    cursor.execute('SELECT token_version FROM deposit_security WHERE user_id = ?', (user_id,))
    row = cursor.fetchone()
    if not row:
        return False
    try:
        return int(payload.get('mver', -1)) == int(row['token_version'])
    except (TypeError, ValueError):
        return False


def deposit_unlocked_required(f):
    """要求已通过模块访问密码解锁。"""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not _validate_module_token(g.user_id, get_db()):
            return jsonify({'error': '请先解锁到期备忘', 'code': 'module_locked'}), 423
        return f(*args, **kwargs)
    return wrapper


def _deposit_attempt_key(user_id):
    return f'deposit-auth:{user_id}'


def _check_deposit_attempt_allowed(user_id):
    key = _deposit_attempt_key(user_id)
    with LOGIN_LOCK:
        now = time.time()
        attempts = [t for t in login_attempts.get(key, []) if now - t < RATE_LIMIT_WINDOW]
        login_attempts[key] = attempts
        return len(attempts) < DEPOSIT_UNLOCK_MAX_ATTEMPTS


def _record_deposit_attempt_failure(user_id):
    key = _deposit_attempt_key(user_id)
    with LOGIN_LOCK:
        now = time.time()
        attempts = [t for t in login_attempts.get(key, []) if now - t < RATE_LIMIT_WINDOW]
        attempts.append(now)
        login_attempts[key] = attempts


def _clear_deposit_attempts(user_id):
    with LOGIN_LOCK:
        login_attempts.pop(_deposit_attempt_key(user_id), None)


def _validate_module_password(password):
    if not isinstance(password, str):
        return None, _err('密码格式不正确')
    if len(password) < DEPOSIT_PASSWORD_MIN_LENGTH:
        return None, _err(f'访问密码长度不能少于 {DEPOSIT_PASSWORD_MIN_LENGTH} 位')
    if len(password) > DEPOSIT_PASSWORD_MAX_LENGTH:
        return None, _err(f'访问密码长度不能超过 {DEPOSIT_PASSWORD_MAX_LENGTH} 位')
    if not password.strip():
        return None, _err('访问密码不能为空')
    return password, None


def _unlock_response(message, token, status=200):
    return jsonify({
        'message': message,
        'token': token,
        'expires_in': DEPOSIT_UNLOCK_MINUTES * 60,
    }), status


def _reminder_level(days_left):
    """根据剩余天数返回提醒级别"""
    if days_left <= 0:
        return 'urgent'
    if days_left <= 3:
        return 'warning'
    return 'info'


def _expected_interest(principal, interest_rate, term_months, start_date, maturity_date):
    """计算预计利息：有存期按月数，否则按实际天数/365"""
    try:
        principal = float(principal or 0)
        interest_rate = float(interest_rate or 0)
    except (TypeError, ValueError):
        return 0.0
    if principal <= 0 or interest_rate <= 0:
        return 0.0
    if term_months and term_months > 0:
        years = term_months / 12.0
    else:
        try:
            days = (date.fromisoformat(maturity_date) - date.fromisoformat(start_date)).days
        except (TypeError, ValueError):
            days = 0
        years = max(days, 0) / 365.0
    return round(principal * (interest_rate / 100.0) * years, 2)


def _serialize_deposit(row, today=None):
    """将数据库行转换为响应字典，补充剩余天数与预计利息"""
    today = today or date.today()
    item = dict(row)
    item.pop('user_id', None)
    try:
        days_left = (date.fromisoformat(item['maturity_date']) - today).days
    except (TypeError, ValueError):
        days_left = 0
    item['days_left'] = days_left
    item['expected_interest'] = _expected_interest(
        item.get('principal'), item.get('interest_rate'), item.get('term_months'),
        item.get('start_date'), item.get('maturity_date'))
    if item.get('status') == 'active' and days_left <= int(item.get('remind_days') or 0):
        item['reminder_level'] = _reminder_level(days_left)
    else:
        item['reminder_level'] = None
    return item


def _parse_text(value, field, max_len, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str):
        return None, _err(f'{field}格式不正确')
    value = value.strip()
    if required and not value:
        return None, _err(f'请输入{field}')
    if len(value) > max_len:
        return None, _err(f'{field}长度不能超过 {max_len} 个字符')
    return value, None


def _parse_number(value, field, required=True, minimum=0.0, maximum=None, allow_zero=True):
    if value is None or value == '':
        if required:
            return None, _err(f'请输入{field}')
        return 0.0, None
    if isinstance(value, bool):
        return None, _err(f'{field}格式不正确')
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, _err(f'{field}格式不正确')
    if not math.isfinite(number):
        return None, _err(f'{field}格式不正确')
    if allow_zero and number < minimum or (not allow_zero and number <= minimum):
        return None, _err(f'{field}必须大于 {minimum:g}' if not allow_zero else f'{field}不能小于 {minimum:g}')
    if maximum is not None and number > maximum:
        return None, _err(f'{field}不能超过 {maximum:g}')
    return number, None


def _parse_int(value, field, default, minimum, maximum):
    if value is None or value == '':
        return default, None
    if isinstance(value, bool):
        return None, _err(f'{field}必须为整数')
    try:
        if isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                raise ValueError
            number = int(value)
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                return default, None
            number = int(text)
        else:
            number = int(value)
    except (TypeError, ValueError):
        return None, _err(f'{field}必须为整数')
    if number < minimum or number > maximum:
        return None, _err(f'{field}需在 {minimum}~{maximum} 之间')
    return number, None


def _parse_flag(value, field):
    if value is None or value == '':
        return 0, None
    if isinstance(value, bool):
        return int(value), None
    if isinstance(value, (int, float)) and value in (0, 1):
        return int(value), None
    if isinstance(value, str) and value.strip().lower() in ('0', '1', 'true', 'false'):
        return 1 if value.strip().lower() in ('1', 'true') else 0, None
    return None, _err(f'{field}取值不合法')


def _validate_deposit_payload(data):
    """校验并规范化新增/编辑定期存款的请求体"""
    bank_name, err = _parse_text(data.get('bank_name'), '机构名称', 100, required=True)
    if err:
        return None, err
    account_name, err = _parse_text(data.get('account_name'), '户名', 100)
    if err:
        return None, err
    principal, err = _parse_number(data.get('principal'), '金额', required=True, minimum=0.0,
                                   maximum=1e12, allow_zero=False)
    if err:
        return None, err
    principal = round(principal, 2)

    interest_rate, err = _parse_number(data.get('interest_rate'), '年利率', required=False,
                                       minimum=0.0, maximum=100.0, allow_zero=True)
    if err:
        return None, err
    interest_rate = round(interest_rate, 4)

    start_date = data.get('start_date')
    if not isinstance(start_date, str) or not start_date.strip():
        return None, _err('请选择起始日')
    start_date = start_date.strip()
    date_err = validate_date(start_date, '起始日')
    if date_err:
        return None, date_err

    maturity_date = data.get('maturity_date')
    if not isinstance(maturity_date, str) or not maturity_date.strip():
        return None, _err('请选择到期日')
    maturity_date = maturity_date.strip()
    date_err = validate_date(maturity_date, '到期日')
    if date_err:
        return None, date_err
    if maturity_date < start_date:
        return None, _err('到期日不能早于起始日')

    term_months, err = _parse_int(data.get('term_months'), '期限（月）', 0, 0, 1200)
    if err:
        return None, err

    remind_days, err = _parse_int(data.get('remind_days'), '提前提醒天数',
                                  DEPOSIT_DEFAULT_REMIND_DAYS, 0, DEPOSIT_REMIND_DAYS_MAX)
    if err:
        return None, err

    auto_renew, err = _parse_flag(data.get('auto_renew'), '自动转存')
    if err:
        return None, err

    remark, err = _parse_text(data.get('remark'), '备注', 500)
    if err:
        return None, err

    return {
        'bank_name': bank_name,
        'account_name': account_name,
        'principal': principal,
        'interest_rate': interest_rate,
        'start_date': start_date,
        'maturity_date': maturity_date,
        'term_months': term_months,
        'auto_renew': auto_renew,
        'remind_days': remind_days,
        'remark': remark,
    }, None


def _reminder_text(deposit, days_left):
    """生成通知标题与内容"""
    name = deposit['bank_name'] or '备忘事项'
    if deposit.get('account_name'):
        name = f"{name}（{deposit['account_name']}）"
    principal = float(deposit.get('principal') or 0)
    due = deposit['maturity_date']
    if days_left > 3:
        title = '备忘事项即将到期'
        content = f'{name} 金额 ¥{principal:,.2f} 将于 {due} 到期，还剩 {days_left} 天'
    elif days_left > 0:
        title = '备忘事项 3 天内到期'
        content = f'{name} 金额 ¥{principal:,.2f} 将于 {due} 到期，还剩 {days_left} 天'
    elif days_left == 0:
        title = '备忘事项今日到期'
        content = f'{name} 金额 ¥{principal:,.2f} 今日（{due}）到期，请及时处理'
    else:
        title = '备忘事项已到期'
        content = f'{name} 金额 ¥{principal:,.2f} 已于 {due} 到期，已逾期 {-days_left} 天'
    return title, content


def sync_deposit_reminders(user_id, db):
    """同步当前用户的定期存款到期提醒（幂等，不提交事务）。

    规则：
    - 仅 status='active' 的存款参与提醒；
    - 剩余天数 <= remind_days 时生成站内通知（含已到期/逾期）；
    - 同一存款同一到期日仅一条通知（dedupe_key 去重），级别升级时重新置未读；
    - 存款被删除、已支取或到期日变化时，旧通知自动清理。
    """
    today = date.today()
    cursor = db.cursor()
    cursor.execute(
        "SELECT id, bank_name, account_name, principal, maturity_date, remind_days "
        "FROM deposits WHERE user_id = ? AND status = 'active'", (user_id,))
    active_deposits = {row['id']: dict(row) for row in cursor.fetchall()}

    cursor.execute(
        "SELECT id, ref_id, dedupe_key, level, title, content FROM notifications "
        "WHERE user_id = ? AND type = 'deposit_maturity'", (user_id,))
    existing = {}
    for note in cursor.fetchall():
        ref = active_deposits.get(note['ref_id'])
        expected_key = f"deposit:{note['ref_id']}:{ref['maturity_date']}" if ref else None
        if not expected_key or note['dedupe_key'] != expected_key:
            cursor.execute('DELETE FROM notifications WHERE id = ? AND user_id = ?',
                           (note['id'], user_id))
            continue
        existing[note['dedupe_key']] = note

    for deposit_id, deposit in active_deposits.items():
        try:
            days_left = (date.fromisoformat(deposit['maturity_date']) - today).days
        except (TypeError, ValueError):
            continue
        if days_left > int(deposit['remind_days'] or 0):
            continue
        key = f"deposit:{deposit_id}:{deposit['maturity_date']}"
        level = _reminder_level(days_left)
        title, content = _reminder_text(deposit, days_left)
        note = existing.get(key)
        if note is None:
            cursor.execute(
                "INSERT OR IGNORE INTO notifications "
                "(user_id, type, ref_id, dedupe_key, title, content, due_date, level, is_read) "
                "VALUES (?, 'deposit_maturity', ?, ?, ?, ?, ?, ?, 0)",
                (user_id, deposit_id, key, title, content, deposit['maturity_date'], level))
        elif note['level'] != level:
            cursor.execute(
                "UPDATE notifications SET title = ?, content = ?, due_date = ?, level = ?, is_read = 0 "
                "WHERE id = ? AND user_id = ?",
                (title, content, deposit['maturity_date'], level, note['id'], user_id))
        elif note['title'] != title or note['content'] != content:
            cursor.execute(
                "UPDATE notifications SET title = ?, content = ?, due_date = ?, level = ? "
                "WHERE id = ? AND user_id = ?",
                (title, content, deposit['maturity_date'], level, note['id'], user_id))


def sync_todo_overdue_reminders(user_id, db):
    """同步逾期待办提醒；每条待办在持续逾期期间只生成一条通知。"""
    today = date.today().isoformat()
    cursor = db.cursor()
    cursor.execute(
        "SELECT id, title, due_date FROM todos "
        "WHERE user_id = ? AND status = 'pending' "
        "AND due_date IS NOT NULL AND due_date != '' AND due_date < ?",
        (user_id, today))
    overdue_todos = {row['id']: dict(row) for row in cursor.fetchall()}

    cursor.execute(
        "SELECT id, ref_id, dedupe_key, title, content FROM notifications "
        "WHERE user_id = ? AND type = 'todo_overdue'", (user_id,))
    existing = {}
    for note in cursor.fetchall():
        todo = overdue_todos.get(note['ref_id'])
        expected_key = f"todo:{note['ref_id']}:overdue" if todo else None
        if not expected_key or note['dedupe_key'] != expected_key:
            cursor.execute('DELETE FROM notifications WHERE id = ? AND user_id = ?',
                           (note['id'], user_id))
            continue
        existing[note['ref_id']] = note

    for todo_id, todo in overdue_todos.items():
        key = f'todo:{todo_id}:overdue'
        title = '待办事项已逾期'
        content = f"「{todo['title']}」已于 {todo['due_date']} 逾期，请及时处理"
        note = existing.get(todo_id)
        if note is None:
            cursor.execute(
                "INSERT OR IGNORE INTO notifications "
                "(user_id, type, ref_id, dedupe_key, title, content, due_date, level, is_read) "
                "VALUES (?, 'todo_overdue', ?, ?, ?, ?, ?, 'urgent', 0)",
                (user_id, todo_id, key, title, content, todo['due_date']))
        elif note['title'] != title or note['content'] != content:
            cursor.execute(
                "UPDATE notifications SET title = ?, content = ?, due_date = ?, level = 'urgent' "
                "WHERE id = ? AND user_id = ?",
                (title, content, todo['due_date'], note['id'], user_id))


@deposits_bp.route('/deposits/security', methods=['GET'])
@login_required
def deposit_security_status():
    """查询当前用户是否已设置模块密码，以及当前令牌是否有效。"""
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT token_version FROM deposit_security WHERE user_id = ?', (g.user_id,))
    row = cursor.fetchone()
    unlocked = bool(row) and _validate_module_token(g.user_id, db)
    return jsonify({
        'has_password': bool(row),
        'unlocked': unlocked,
        'expires_in': DEPOSIT_UNLOCK_MINUTES * 60 if unlocked else 0,
    })


@deposits_bp.route('/deposits/security/set-password', methods=['POST'])
@login_required
def set_deposit_password():
    """首次设置模块访问密码，并直接返回解锁令牌。"""
    data, err = safe_get_json()
    if err:
        return err
    if not data:
        return _err('请提供访问密码')
    password, err = _validate_module_password(data.get('password'))
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT user_id FROM deposit_security WHERE user_id = ?', (g.user_id,))
    if cursor.fetchone():
        return _err('已设置访问密码，请使用重置密码')

    try:
        cursor.execute(
            'INSERT INTO deposit_security (user_id, password_hash, token_version, updated_at) '
            'VALUES (?, ?, 1, CURRENT_TIMESTAMP)',
            (g.user_id, pbkdf2_sha256.hash(password)))
        err = safe_commit(db)
    except sqlite3.IntegrityError:
        db.rollback()
        return _err('已设置访问密码，请使用重置密码')
    if err:
        return err
    token = generate_deposit_token(g.user_id, 1)
    return _unlock_response('访问密码设置成功', token, 201)


@deposits_bp.route('/deposits/security/unlock', methods=['POST'])
@login_required
def unlock_deposits():
    """校验模块访问密码并签发短期解锁令牌。"""
    if not _check_deposit_attempt_allowed(g.user_id):
        return jsonify({'error': '尝试过于频繁，请稍后再试'}), 429

    data, err = safe_get_json()
    if err:
        return err
    if not data or not isinstance(data.get('password'), str) or not data.get('password'):
        return _err('请输入访问密码')
    password = data.get('password')
    if len(password) > DEPOSIT_PASSWORD_MAX_LENGTH:
        _record_deposit_attempt_failure(g.user_id)
        return jsonify({'error': '访问密码错误'}), 401

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'SELECT password_hash, token_version FROM deposit_security WHERE user_id = ?',
        (g.user_id,))
    row = cursor.fetchone()
    if not row:
        return _err('请先设置访问密码')

    if not verify_password(password, row['password_hash']):
        _record_deposit_attempt_failure(g.user_id)
        return jsonify({'error': '访问密码错误'}), 401

    _clear_deposit_attempts(g.user_id)
    token = generate_deposit_token(g.user_id, row['token_version'])
    return _unlock_response('解锁成功', token)


@deposits_bp.route('/deposits/security/reset-password', methods=['POST'])
@login_required
def reset_deposit_password():
    """校验登录密码后重置模块访问密码，并使旧解锁令牌失效。"""
    if not _check_deposit_attempt_allowed(g.user_id):
        return jsonify({'error': '尝试过于频繁，请稍后再试'}), 429

    data, err = safe_get_json()
    if err:
        return err
    if not data:
        return _err('请提供登录密码和新访问密码')
    login_password = data.get('login_password')
    if not isinstance(login_password, str) or not login_password:
        return _err('请输入当前登录密码')
    if len(login_password) > 128:
        _record_deposit_attempt_failure(g.user_id)
        return jsonify({'error': '登录密码错误'}), 401
    new_password, err = _validate_module_password(data.get('new_password'))
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT password FROM users WHERE id = ?', (g.user_id,))
    user_row = cursor.fetchone()
    if not user_row:
        return jsonify({'error': '用户不存在'}), 404
    if not verify_password(login_password, user_row['password']):
        _record_deposit_attempt_failure(g.user_id)
        return jsonify({'error': '登录密码错误'}), 401

    cursor.execute('SELECT token_version FROM deposit_security WHERE user_id = ?', (g.user_id,))
    security_row = cursor.fetchone()
    if security_row:
        new_version = int(security_row['token_version'] or 1) + 1
        cursor.execute(
            'UPDATE deposit_security SET password_hash = ?, token_version = ?, '
            'updated_at = CURRENT_TIMESTAMP WHERE user_id = ?',
            (pbkdf2_sha256.hash(new_password), new_version, g.user_id))
    else:
        new_version = 1
        cursor.execute(
            'INSERT INTO deposit_security (user_id, password_hash, token_version, updated_at) '
            'VALUES (?, ?, 1, CURRENT_TIMESTAMP) '
            'ON CONFLICT(user_id) DO UPDATE SET password_hash = excluded.password_hash, '
            'token_version = 1, updated_at = CURRENT_TIMESTAMP',
            (g.user_id, pbkdf2_sha256.hash(new_password)))
    err = safe_commit(db)
    if err:
        return err

    _clear_deposit_attempts(g.user_id)
    token = generate_deposit_token(g.user_id, new_version)
    return _unlock_response('访问密码重置成功', token)


@deposits_bp.route('/deposits', methods=['GET'])
@login_required
@deposit_unlocked_required
def list_deposits():
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 10, type=int))
    status = (request.args.get('status') or '').strip()
    if status in ('', 'all'):
        status_value = None
    elif status in DEPOSIT_STATUSES:
        status_value = status
    else:
        return _err('状态参数不合法')

    q = (request.args.get('q') or '').strip()[:100]
    conditions = ['user_id = ?']
    params = [g.user_id]
    if status_value:
        conditions.append('status = ?')
        params.append(status_value)
    if q:
        escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        like = f'%{escaped}%'
        conditions.append("(bank_name LIKE ? ESCAPE '\\' OR account_name LIKE ? ESCAPE '\\' "
                          "OR remark LIKE ? ESCAPE '\\')")
        params.extend([like, like, like])
    where_clause = ' AND '.join(conditions)

    db = get_db()
    cursor = db.cursor()
    cursor.execute(f'SELECT COUNT(*) FROM deposits WHERE {where_clause}', params)
    total = cursor.fetchone()[0]
    offset = (page - 1) * page_size
    cursor.execute(
        f"SELECT {_DEPOSIT_FIELDS} FROM deposits WHERE {where_clause} "
        "ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, maturity_date ASC, id DESC "
        "LIMIT ? OFFSET ?",
        params + [page_size, offset])
    today = date.today()
    records = [_serialize_deposit(row, today) for row in cursor.fetchall()]

    # 表头汇总：按当前筛选/搜索条件统计全部记录，不受分页影响
    cursor.execute(
        'SELECT bank_name, principal, interest_rate, term_months, start_date, maturity_date '
        f'FROM deposits WHERE {where_clause}',
        params)
    summary_rows = cursor.fetchall()
    principal_total = 0.0
    expected_interest_total = 0.0
    bank_groups = {}
    for row in summary_rows:
        principal = float(row['principal'] or 0)
        interest = _expected_interest(
            row['principal'], row['interest_rate'], row['term_months'],
            row['start_date'], row['maturity_date'])
        principal_total += principal
        expected_interest_total += interest
        bank_name = (row['bank_name'] or '未填写机构').strip() or '未填写机构'
        group = bank_groups.setdefault(bank_name, {
            'bank_name': bank_name,
            'count': 0,
            'principal_total': 0.0,
            'expected_interest_total': 0.0,
        })
        group['count'] += 1
        group['principal_total'] += principal
        group['expected_interest_total'] += interest
    by_bank = []
    for group in sorted(bank_groups.values(),
                        key=lambda item: (-item['principal_total'], item['bank_name'])):
        by_bank.append({
            'bank_name': group['bank_name'],
            'count': group['count'],
            'principal_total': round(group['principal_total'], 2),
            'expected_interest_total': round(group['expected_interest_total'], 2),
        })
    summary = {
        'count': total,
        'principal_total': round(principal_total, 2),
        'expected_interest_total': round(expected_interest_total, 2),
        'by_bank': by_bank,
    }
    return jsonify({
        'records': records,
        'total': total,
        'page': page,
        'page_size': page_size,
        'summary': summary,
    })


@deposits_bp.route('/deposits/<int:deposit_id>', methods=['GET'])
@login_required
@deposit_unlocked_required
def get_deposit(deposit_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        f'SELECT {_DEPOSIT_FIELDS} FROM deposits WHERE id = ? AND user_id = ?',
        (deposit_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '记录不存在'}), 404
    return jsonify(_serialize_deposit(row))


@deposits_bp.route('/deposits', methods=['POST'])
@login_required
@deposit_unlocked_required
def create_deposit():
    data, err = safe_get_json()
    if err:
        return err
    payload, err = _validate_deposit_payload(data)
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'INSERT INTO deposits (user_id, bank_name, account_name, principal, interest_rate, '
        'start_date, maturity_date, term_months, auto_renew, remind_days, status, remark) '
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)",
        (g.user_id, payload['bank_name'], payload['account_name'], payload['principal'],
         payload['interest_rate'], payload['start_date'], payload['maturity_date'],
         payload['term_months'], payload['auto_renew'], payload['remind_days'],
         payload['remark']))
    new_id = cursor.lastrowid
    sync_deposit_reminders(g.user_id, db)
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '添加成功', 'id': new_id}), 201


@deposits_bp.route('/deposits/<int:deposit_id>', methods=['PUT'])
@login_required
@deposit_unlocked_required
def update_deposit(deposit_id):
    data, err = safe_get_json()
    if err:
        return err
    payload, err = _validate_deposit_payload(data)
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT id FROM deposits WHERE id = ? AND user_id = ?',
                   (deposit_id, g.user_id))
    if not cursor.fetchone():
        return jsonify({'error': '记录不存在'}), 404
    cursor.execute(
        'UPDATE deposits SET bank_name = ?, account_name = ?, principal = ?, interest_rate = ?, '
        'start_date = ?, maturity_date = ?, term_months = ?, auto_renew = ?, remind_days = ?, '
        'remark = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?',
        (payload['bank_name'], payload['account_name'], payload['principal'],
         payload['interest_rate'], payload['start_date'], payload['maturity_date'],
         payload['term_months'], payload['auto_renew'], payload['remind_days'],
         payload['remark'], deposit_id, g.user_id))
    sync_deposit_reminders(g.user_id, db)
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '更新成功'})


@deposits_bp.route('/deposits/<int:deposit_id>/withdraw', methods=['POST'])
@login_required
@deposit_unlocked_required
def withdraw_deposit(deposit_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT id, status FROM deposits WHERE id = ? AND user_id = ?',
                   (deposit_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '记录不存在'}), 404
    if row['status'] == 'withdrawn':
        return _err('该记录已标记为处理')
    cursor.execute(
        "UPDATE deposits SET status = 'withdrawn', withdrawn_at = ?, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ? AND user_id = ? AND status = 'active'",
        (date.today().isoformat(), deposit_id, g.user_id))
    sync_deposit_reminders(g.user_id, db)
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '已标记为处理'})


@deposits_bp.route('/deposits/<int:deposit_id>', methods=['DELETE'])
@login_required
@deposit_unlocked_required
def delete_deposit(deposit_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM deposits WHERE id = ? AND user_id = ?',
                   (deposit_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '记录不存在'}), 404
    sync_deposit_reminders(g.user_id, db)
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '删除成功'})


@deposits_bp.route('/notifications', methods=['GET'])
@login_required
def list_notifications():
    db = get_db()
    sync_deposit_reminders(g.user_id, db)
    sync_todo_overdue_reminders(g.user_id, db)
    err = safe_commit(db)
    if err:
        return err

    unread_only = (request.args.get('unread') or '').strip().lower() in ('1', 'true', 'yes')
    try:
        limit = int(request.args.get('limit', 50))
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 100))

    cursor = db.cursor()
    where_clause = 'user_id = ?'
    params = [g.user_id]
    if unread_only:
        where_clause += ' AND is_read = 0'
    cursor.execute(
        "SELECT id, type, ref_id, title, content, due_date, level, is_read, created_at "
        f"FROM notifications WHERE {where_clause} ORDER BY id DESC LIMIT ?",
        params + [limit])
    unlocked = _validate_module_token(g.user_id, db)
    items = []
    for row in cursor.fetchall():
        item = dict(row)
        if unlocked or item['type'] != 'deposit_maturity':
            item['masked'] = False
        else:
            item = {
                'id': item['id'],
                'type': item['type'],
                'ref_id': None,
                'title': '备忘事项提醒',
                'content': '有到期事项需要处理，解锁后查看详情',
                'due_date': None,
                'level': 'info',
                'is_read': item['is_read'],
                'created_at': item['created_at'],
                'masked': True,
            }
        items.append(item)
    cursor.execute('SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0',
                   (g.user_id,))
    unread_count = cursor.fetchone()[0]
    return jsonify({'items': items, 'unread_count': unread_count})


@deposits_bp.route('/notifications/<int:notification_id>/read', methods=['POST'])
@login_required
def mark_notification_read(notification_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT id FROM notifications WHERE id = ? AND user_id = ?',
                   (notification_id, g.user_id))
    if not cursor.fetchone():
        return jsonify({'error': '通知不存在'}), 404
    cursor.execute('UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?',
                   (notification_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '已读'})


@deposits_bp.route('/notifications/read-all', methods=['POST'])
@login_required
def mark_all_notifications_read():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0',
                   (g.user_id,))
    updated = cursor.rowcount
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '全部已读', 'updated': updated})
