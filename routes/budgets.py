"""预算管理路由模块"""
import math
from datetime import datetime
from flask import request, jsonify, g
from routes import budgets_bp
from config import EXPENSE_CATEGORIES, BUDGET_MAX_AMOUNT
from db import get_db
from utils import safe_get_json, safe_commit, parse_text_field, month_to_range
from auth_utils import login_required

_BUDGET_FIELDS = 'id, month, category, amount, created_at, updated_at'


def _err(message):
    return jsonify({'error': message}), 400


def _parse_month(value, default_now=False):
    if value is None or value == '':
        if default_now:
            return datetime.now().strftime('%Y-%m'), None
        return None, _err('请选择月份')
    if not isinstance(value, str):
        return None, _err('月份格式错误，请使用YYYY-MM')
    month = value.strip()
    start, end = month_to_range(month)
    if not (start and end):
        return None, _err('月份格式错误，请使用YYYY-MM')
    return month, None


def _parse_category(value, allow_empty=True):
    if value is None:
        value = ''
    if not isinstance(value, str):
        return None, _err('分类格式不正确')
    category = value.strip()
    if not category:
        if allow_empty:
            return '', None
        return None, _err('请选择分类')
    if category not in EXPENSE_CATEGORIES:
        return None, _err(f'无效的分类: {category}')
    return category, None


def _parse_amount(value):
    if value is None or value == '':
        return None, _err('请输入预算金额')
    if isinstance(value, bool):
        return None, _err('预算金额格式错误')
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None, _err('预算金额格式错误')
    if not math.isfinite(amount) or amount <= 0:
        return None, _err('预算金额必须大于0')
    if amount > BUDGET_MAX_AMOUNT:
        return None, _err('预算金额过大')
    return round(amount, 2), None


def _serialize_budget(row):
    item = dict(row)
    item.pop('user_id', None)
    item['amount'] = round(float(item.get('amount') or 0), 2)
    return item


def _build_budget_summary(cursor, user_id, month, start, end):
    cursor.execute(
        "SELECT type, COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt "
        "FROM expenses WHERE user_id = ? AND date >= ? AND date < ? "
        "GROUP BY type",
        (user_id, start, end))
    income_total = 0.0
    expense_total = 0.0
    for row in cursor.fetchall():
        if row['type'] == 'income':
            income_total = float(row['total'] or 0)
        else:
            expense_total += float(row['total'] or 0)
    income_total = round(income_total, 2)
    expense_total = round(expense_total, 2)

    cursor.execute(
        "SELECT category, COALESCE(SUM(amount), 0) AS total FROM expenses "
        "WHERE user_id = ? AND COALESCE(type, 'expense') = 'expense' "
        "AND date >= ? AND date < ? GROUP BY category",
        (user_id, start, end))
    category_spent = {row['category']: float(row['total'] or 0)
                      for row in cursor.fetchall()}

    cursor.execute(
        f'SELECT {_BUDGET_FIELDS} FROM budgets WHERE user_id = ? AND month = ? '
        "ORDER BY CASE WHEN category = '' THEN 0 ELSE 1 END, id ASC",
        (user_id, month))
    rows = cursor.fetchall()

    overall = {
        'id': None,
        'category': '',
        'amount': 0.0,
        'spent': expense_total,
        'remaining': 0.0,
        'percentage': 0.0,
        'over_budget': False,
        'configured': False,
    }
    items = []
    for row in rows:
        budget = _serialize_budget(row)
        category = budget['category'] or ''
        if category == '':
            amount = budget['amount']
            remaining = round(amount - expense_total, 2)
            overall = {
                'id': budget['id'],
                'category': '',
                'amount': amount,
                'spent': expense_total,
                'remaining': remaining,
                'percentage': round(expense_total / amount * 100, 1) if amount > 0 else 0,
                'over_budget': expense_total > amount,
                'configured': True,
            }
            continue
        spent = round(category_spent.get(category, 0.0), 2)
        amount = budget['amount']
        remaining = round(amount - spent, 2)
        items.append({
            'id': budget['id'],
            'month': budget['month'],
            'category': category,
            'amount': amount,
            'spent': spent,
            'remaining': remaining,
            'percentage': round(spent / amount * 100, 1) if amount > 0 else 0,
            'over_budget': spent > amount,
        })

    items.sort(key=lambda item: (-item['amount'], item['category']))
    return {
        'month': month,
        'income': income_total,
        'expense': expense_total,
        'balance': round(income_total - expense_total, 2),
        'overall': overall,
        'items': items,
        'category_budget_total': round(sum(item['amount'] for item in items), 2),
    }


@budgets_bp.route('/budgets', methods=['GET'])
@login_required
def list_budgets():
    month, err = _parse_month(request.args.get('month'), default_now=True)
    if err:
        return err
    start, end = month_to_range(month)
    db = get_db()
    cursor = db.cursor()
    summary = _build_budget_summary(cursor, g.user_id, month, start, end)
    return jsonify(summary)


@budgets_bp.route('/budgets', methods=['POST'])
@login_required
def save_budget():
    """新增预算；同一用户同一月份同一分类已存在时更新金额。"""
    data, err = safe_get_json()
    if err:
        return err
    month, err = _parse_month(data.get('month'))
    if err:
        return err
    category, err = _parse_category(data.get('category'), allow_empty=True)
    if err:
        return err
    amount, err = _parse_amount(data.get('amount'))
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'SELECT id FROM budgets WHERE user_id = ? AND month = ? AND category = ?',
        (g.user_id, month, category))
    existing = cursor.fetchone()
    if existing:
        cursor.execute(
            'UPDATE budgets SET amount = ?, updated_at = CURRENT_TIMESTAMP '
            'WHERE id = ? AND user_id = ?',
            (amount, existing['id'], g.user_id))
        budget_id = existing['id']
        message = '预算已更新'
        status_code = 200
        updated = True
    else:
        cursor.execute(
            'INSERT INTO budgets (user_id, month, category, amount) VALUES (?, ?, ?, ?)',
            (g.user_id, month, category, amount))
        budget_id = cursor.lastrowid
        message = '添加成功'
        status_code = 201
        updated = False
    err = safe_commit(db)
    if err:
        return err
    return jsonify({
        'message': message,
        'id': budget_id,
        'month': month,
        'category': category,
        'amount': amount,
        'updated': updated,
    }), status_code


@budgets_bp.route('/budgets/<int:budget_id>', methods=['PUT'])
@login_required
def update_budget(budget_id):
    data, err = safe_get_json()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        f'SELECT {_BUDGET_FIELDS} FROM budgets WHERE id = ? AND user_id = ?',
        (budget_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '预算不存在'}), 404

    month = row['month']
    category = row['category'] or ''
    amount = round(float(row['amount'] or 0), 2)

    if 'month' in data:
        month, err = _parse_month(data.get('month'))
        if err:
            return err
    if 'category' in data:
        category, err = _parse_category(data.get('category'), allow_empty=True)
        if err:
            return err
    if 'amount' in data:
        amount, err = _parse_amount(data.get('amount'))
        if err:
            return err

    cursor.execute(
        'SELECT id FROM budgets WHERE user_id = ? AND month = ? AND category = ? AND id != ?',
        (g.user_id, month, category, budget_id))
    if cursor.fetchone():
        return _err('该月份和分类的预算已存在')

    cursor.execute(
        'UPDATE budgets SET month = ?, category = ?, amount = ?, '
        'updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?',
        (month, category, amount, budget_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({
        'message': '更新成功',
        'id': budget_id,
        'month': month,
        'category': category,
        'amount': amount,
    })


@budgets_bp.route('/budgets/<int:budget_id>', methods=['DELETE'])
@login_required
def delete_budget(budget_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM budgets WHERE id = ? AND user_id = ?',
                   (budget_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '预算不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '删除成功'})
