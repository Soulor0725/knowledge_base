"""记账路由模块"""
import io
import csv
import math
import logging
from datetime import datetime, timezone
from flask import request, jsonify, g, Response
from routes import expenses_bp
from config import EXPENSE_CATEGORIES, INCOME_CATEGORIES, FINANCE_TYPES
from db import get_db
from utils import (safe_get_json, safe_commit, clamp_pagination, validate_date,
                   month_to_range, year_to_range, fetchall_dicts, sanitize_csv_field,
                   parse_text_field, encode_gbk, attachment_content_disposition)
from auth_utils import login_required

logger = logging.getLogger(__name__)

# ── 消费记录导入 ──
MAX_IMPORT_BYTES = 10 * 1024 * 1024   # 单个 CSV 最大 10MB
MAX_IMPORT_ROWS = 10000               # 单次最多导入 10000 行
MAX_EXPORT_IDS = 500                  # 单次导出最多选择 500 条，避免 SQLite 变量上限
MAX_REMARK_LENGTH = 500
MAX_AMOUNT = 1e12

_IMPORT_HEADER_ALIASES = {
    '分类': 'category', 'category': 'category',
    '金额': 'amount', '金额(元)': 'amount', '金额（元）': 'amount',
    'amount': 'amount', 'amount(cny)': 'amount',
    '日期': 'date', 'date': 'date',
    '备注': 'remark', 'remark': 'remark', 'note': 'remark',
    '类型': 'type', 'type': 'type', '收支类型': 'type', '收支': 'type',
}


def _categories_for_type(expense_type):
    return INCOME_CATEGORIES if expense_type == 'income' else EXPENSE_CATEGORIES


def _parse_finance_type(value, default='expense'):
    """校验请求体中的收支类型，统一返回小写 expense/income。"""
    if value is None or value == '':
        return default, None
    if not isinstance(value, str):
        return None, (jsonify({'error': '类型格式不正确'}), 400)
    text = value.strip().lower()
    if text not in FINANCE_TYPES:
        return None, (jsonify({'error': '类型不合法，可选 expense/income'}), 400)
    return text, None


def _get_query_type_filter(default='expense'):
    """解析 GET 查询参数 type，返回 (过滤值或 None=全部, 错误响应)。"""
    raw = (request.args.get('type') or '').strip().lower()
    if raw == '':
        raw = default
    if raw in ('all', ''):
        return None, None
    if raw not in FINANCE_TYPES:
        return None, (jsonify({'error': '类型参数不合法'}), 400)
    return raw, None


def _parse_amount_value(value):
    if value is None or value == '':
        return None, (jsonify({'error': '请输入金额'}), 400)
    if isinstance(value, bool):
        return None, (jsonify({'error': '金额格式错误'}), 400)
    try:
        amount = float(value)
    except (ValueError, TypeError):
        return None, (jsonify({'error': '金额格式错误'}), 400)
    if not math.isfinite(amount) or amount <= 0:
        return None, (jsonify({'error': '金额必须大于0'}), 400)
    if amount > MAX_AMOUNT:
        return None, (jsonify({'error': '金额过大'}), 400)
    return round(amount, 2), None


def _normalize_import_type(value):
    text = (value or '').strip().lower()
    if text in ('', '支出', 'expense', 'out'):
        return 'expense'
    if text in ('收入', 'income', 'in'):
        return 'income'
    return None


def _get_expense_stats_range():
    """解析消费统计的跨年日期区间，兼容旧的 year/start_month/end_month 参数。"""
    year = request.args.get('year', '', type=str).strip()
    start_year = request.args.get('start_year', '', type=str).strip()
    end_year = request.args.get('end_year', '', type=str).strip()
    start_month = request.args.get('start_month', '', type=str).strip()
    end_month = request.args.get('end_month', '', type=str).strip()

    if not start_year:
        start_year = year or end_year
    if not end_year:
        end_year = start_year

    def valid_year(value):
        return value.isdigit() and len(value) == 4 and 1 <= int(value) <= 9998

    def valid_month(value):
        return value.isdigit() and 1 <= int(value) <= 12

    if start_year and not valid_year(start_year):
        return None, None, None, (jsonify({'error': '开始年份参数不合法'}), 400)
    if end_year and not valid_year(end_year):
        return None, None, None, (jsonify({'error': '结束年份参数不合法'}), 400)
    if start_month and not valid_month(start_month):
        return None, None, None, (jsonify({'error': '开始月份参数不合法'}), 400)
    if end_month and not valid_month(end_month):
        return None, None, None, (jsonify({'error': '结束月份参数不合法'}), 400)

    if not start_year:
        return None, None, None, None

    sy = int(start_year)
    ey = int(end_year or start_year)
    sm = int(start_month or '1')
    em = int(end_month or '12')
    if (ey, em) < (sy, sm):
        return None, None, None, (jsonify({'error': '结束日期不能早于开始日期'}), 400)

    start = f"{sy:04d}-{sm:02d}-01"
    if em == 12:
        end = f"{ey + 1:04d}-01-01"
    else:
        end = f"{ey:04d}-{em + 1:02d}-01"
    return start, end, {'start_year': sy, 'end_year': ey, 'start_month': sm, 'end_month': em}, None


def _build_stats_filters(include_month=False):
    """统一解析并校验消费统计筛选参数，返回 (conditions, params, cross_year, error)。"""
    year = request.args.get('year', '', type=str).strip()
    start_year = request.args.get('start_year', '', type=str).strip()
    end_year = request.args.get('end_year', '', type=str).strip()
    start_month = request.args.get('start_month', '', type=str).strip()
    end_month = request.args.get('end_month', '', type=str).strip()

    conditions = ['user_id = ?']
    params = [g.user_id]
    cross_year = False

    type_value, type_err = _get_query_type_filter()
    if type_err:
        return None, None, False, type_err
    if type_value:
        conditions.append('type = ?')
        params.append(type_value)

    if include_month:
        month = request.args.get('month', '', type=str).strip()
        if month:
            m_start, m_end = month_to_range(month)
            if not (m_start and m_end):
                return None, None, False, (jsonify({'error': '月份参数不合法'}), 400)
            conditions.append('date >= ? AND date < ?')
            params.extend([m_start, m_end])
            return conditions, params, False, None

    if start_year or end_year:
        start, end, _range, err = _get_expense_stats_range()
        if err:
            return None, None, False, err
        if start and end:
            conditions.append('date >= ? AND date < ?')
            params.extend([start, end])
        cross_year = True
    elif year:
        yr_start, yr_end = year_to_range(year)
        if not (yr_start and yr_end):
            return None, None, False, (jsonify({'error': '年份参数不合法'}), 400)
        conditions.append('date >= ? AND date < ?')
        params.extend([yr_start, yr_end])

    if not (start_year or end_year):
        sm_text = em_text = None
        if start_month:
            if not start_month.isdigit() or not (1 <= int(start_month) <= 12):
                return None, None, False, (jsonify({'error': '开始月份参数不合法'}), 400)
            sm_text = f'{int(start_month):02d}'
        if end_month:
            if not end_month.isdigit() or not (1 <= int(end_month) <= 12):
                return None, None, False, (jsonify({'error': '结束月份参数不合法'}), 400)
            em_text = f'{int(end_month):02d}'
        if sm_text and em_text and em_text < sm_text:
            return None, None, False, (jsonify({'error': '结束月份不能早于开始月份'}), 400)
        if sm_text:
            conditions.append('substr(date, 6, 2) >= ?')
            params.append(sm_text)
        if em_text:
            conditions.append('substr(date, 6, 2) <= ?')
            params.append(em_text)

    return conditions, params, cross_year, None


def _decode_import_csv(raw):
    """解码上传的 CSV：兼容本系统导出的 GBK，以及 Excel 常见的 UTF-8/UTF-8 BOM。"""
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def _unsanitize_csv_field(value):
    """还原导出时 sanitize_csv_field 为防公式注入添加的前导单引号。"""
    if len(value) >= 2 and value[0] == "'" and value[1] in ('=', '+', '-', '@', '\t', '\r'):
        return value[1:]
    return value


def _import_header_key(cell):
    key = (cell or '').strip().lstrip('\ufeff').lower().replace(' ', '')
    key = key.replace('（', '(').replace('）', ')')
    return _IMPORT_HEADER_ALIASES.get(key)


def _parse_expense_csv(text):
    """解析收支记录 CSV，返回 (rows, error)。rows 元素为 (分类, 金额, 日期, 备注, 类型)。"""
    reader = csv.reader(io.StringIO(text))
    header = None
    rows = []
    try:
        for row in reader:
            if not row or all(not (c or '').strip() for c in row):
                continue
            if header is None:
                mapping = {}
                for i, cell in enumerate(row):
                    key = _import_header_key(cell)
                    if key and key not in mapping:
                        mapping[key] = i
                missing = [label for key, label in (('category', '分类'), ('amount', '金额'), ('date', '日期'))
                           if key not in mapping]
                if missing:
                    return [], f'CSV 表头缺少：{"、".join(missing)}（需包含 分类、金额、日期，可选 备注、类型）'
                header = mapping
                continue
            if len(rows) >= MAX_IMPORT_ROWS:
                return [], f'单次最多导入 {MAX_IMPORT_ROWS} 条记录，请拆分文件后再试'

            def cell(key):
                idx = header.get(key)
                value = row[idx] if idx is not None and idx < len(row) else ''
                return _unsanitize_csv_field((value or '').strip())

            rows.append((cell('category'), cell('amount'), cell('date'),
                         cell('remark'), cell('type')))
    except csv.Error:
        return [], 'CSV 文件格式错误'
    if header is None:
        return [], 'CSV 文件为空或缺少表头'
    return rows, None


def _normalize_import_date(value):
    """接受 2026-08-15 / 2026/8/15 / 2026.8.15（Excel 另存后常见），返回 YYYY-MM-DD。"""
    value = (value or '').strip().split(' ')[0]
    if not value:
        return None
    value = value.replace('/', '-').replace('.', '-')
    try:
        return datetime.strptime(value, '%Y-%m-%d').strftime('%Y-%m-%d')
    except (ValueError, TypeError):
        return None


def _parse_import_amount(value):
    text = (value or '').strip()
    for ch in (',', '，', '¥', '￥', ' '):
        text = text.replace(ch, '')
    try:
        amount = float(text)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(amount) or amount <= 0:
        return None
    return round(amount, 2)



@expenses_bp.route('/expenses', methods=['GET'])
@login_required
def get_expenses():
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 5, type=int))
    date = request.args.get('date', '', type=str)
    year = request.args.get('year', '', type=str)
    month = request.args.get('month', '', type=str).strip()
    category = request.args.get('category', '', type=str)
    offset = (page - 1) * page_size

    type_value, type_err = _get_query_type_filter()
    if type_err:
        return type_err

    conditions = ['user_id = ?']
    params = [g.user_id]
    if type_value:
        conditions.append('type = ?')
        params.append(type_value)
    if date:
        date_err = validate_date(date)
        if date_err:
            return date_err
        conditions.append('date = ?')
        params.append(date)
    if month:
        m_start, m_end = month_to_range(month)
        if not (m_start and m_end):
            return jsonify({'error': '月份参数不合法'}), 400
        conditions.append('date >= ? AND date < ?')
        params.extend([m_start, m_end])
    if year:
        yr_start, yr_end = year_to_range(year)
        if yr_start and yr_end:
            conditions.append('date >= ? AND date < ?')
            params.extend([yr_start, yr_end])
        else:
            return jsonify({'error': '年份参数不合法'}), 400
    if category:
        conditions.append('category = ?')
        params.append(category)

    where_clause = ' AND '.join(conditions)
    db = get_db()
    cursor = db.cursor()

    cursor.execute(f'SELECT COUNT(*) FROM expenses WHERE {where_clause}', params)
    total = cursor.fetchone()[0]

    cursor.execute(f'SELECT id, category, amount, remark, date, type FROM expenses WHERE {where_clause} ORDER BY date DESC, id DESC LIMIT ? OFFSET ?',
                   params + [page_size, offset])
    records = [dict(row) for row in cursor.fetchall()]
    for record in records:
        if not record.get('type'):
            record['type'] = 'expense'

    return jsonify({'records': records, 'total': total, 'page': page, 'page_size': page_size})


@expenses_bp.route('/expenses', methods=['POST'])
@login_required
def add_expense():
    data, err = safe_get_json()
    if err:
        return err
    expense_type, field_err = _parse_finance_type(data.get('type'), 'expense')
    if field_err:
        return field_err
    category, field_err = parse_text_field(data, 'category', '分类', max_len=50)
    if field_err:
        return field_err
    remark, field_err = parse_text_field(data, 'remark', '备注', max_len=MAX_REMARK_LENGTH)
    if field_err:
        return field_err
    date, field_err = parse_text_field(data, 'date', '日期', max_len=10)
    if field_err:
        return field_err

    if not category:
        return jsonify({'error': '请选择分类'}), 400
    if category not in _categories_for_type(expense_type):
        return jsonify({'error': f'无效的分类: {category}'}), 400
    amount, field_err = _parse_amount_value(data.get('amount'))
    if field_err:
        return field_err
    if not date:
        return jsonify({'error': '请选择日期'}), 400
    date_err = validate_date(date)
    if date_err:
        return date_err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'INSERT INTO expenses (category, amount, remark, date, type, user_id) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (category, amount, remark, date, expense_type, g.user_id))
    new_id = cursor.lastrowid
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '添加成功', 'id': new_id, 'type': expense_type}), 201


@expenses_bp.route('/expenses/<int:expense_id>', methods=['PUT'])
@login_required
def update_expense(expense_id):
    data, err = safe_get_json()
    if err:
        return err
    provided_type = None
    type_arg = data.get('type')
    if type_arg is not None and type_arg != '':
        provided_type, field_err = _parse_finance_type(type_arg, 'expense')
        if field_err:
            return field_err
    category, field_err = parse_text_field(data, 'category', '分类', max_len=50)
    if field_err:
        return field_err
    remark, field_err = parse_text_field(data, 'remark', '备注', max_len=MAX_REMARK_LENGTH)
    if field_err:
        return field_err
    date, field_err = parse_text_field(data, 'date', '日期', max_len=10)
    if field_err:
        return field_err

    if not category:
        return jsonify({'error': '无效的分类'}), 400
    amount, field_err = _parse_amount_value(data.get('amount'))
    if field_err:
        return field_err
    if not date:
        return jsonify({'error': '请选择日期'}), 400
    date_err = validate_date(date)
    if date_err:
        return date_err

    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT type FROM expenses WHERE id=? AND user_id=?',
                   (expense_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '记录不存在'}), 404
    final_type = provided_type or (row['type'] or 'expense')
    if final_type not in FINANCE_TYPES:
        final_type = 'expense'
    if category not in _categories_for_type(final_type):
        return jsonify({'error': '无效的分类'}), 400

    cursor.execute(
        'UPDATE expenses SET category=?, amount=?, remark=?, date=?, type=? '
        'WHERE id=? AND user_id=?',
        (category, amount, remark, date, final_type, expense_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '更新成功', 'type': final_type})


@expenses_bp.route('/expenses/<int:expense_id>', methods=['DELETE'])
@login_required
def delete_expense(expense_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM expenses WHERE id=? AND user_id=?', (expense_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '记录不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '删除成功'})


@expenses_bp.route('/expenses/batch-delete', methods=['POST'])
@login_required
def batch_delete_expenses():
    data, err = safe_get_json()
    if err:
        return err
    ids = data.get('ids', [])
    if not ids or not isinstance(ids, list):
        return jsonify({'error': '请提供要删除的记录ID列表'}), 400
    if len(ids) > 100:
        return jsonify({'error': '单次删除不能超过100条记录'}), 400
    db = get_db()
    cursor = db.cursor()
    if not all(isinstance(i, int) for i in ids):
        return jsonify({'error': 'ID列表必须全部为整数'}), 400
    placeholders = ','.join(['?'] * len(ids))
    cursor.execute(f'DELETE FROM expenses WHERE id IN ({placeholders}) AND user_id=?', ids + [g.user_id])
    deleted = cursor.rowcount
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': f'成功删除 {deleted} 条记录', 'deleted': deleted})


@expenses_bp.route('/expenses/stats', methods=['GET'])
@login_required
def get_expenses_stats():
    conditions, params, _cross_year, err = _build_stats_filters(include_month=True)
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    where_clause = ' AND '.join(conditions)

    cursor.execute(f"SELECT category, SUM(amount) as total, COUNT(*) as cnt FROM expenses WHERE {where_clause} GROUP BY category ORDER BY total DESC", params)
    rows = cursor.fetchall()
    cursor.execute(f"SELECT SUM(amount), COUNT(*) FROM expenses WHERE {where_clause}", params)
    summary = cursor.fetchone()
    grand_total = summary[0] or 0
    total_count = summary[1] or 0

    categories = []
    for row in rows:
        total = row['total'] or 0
        pct = round(total / grand_total * 100, 1) if grand_total > 0 else 0
        categories.append({'category': row['category'], 'amount': round(total, 2), 'percentage': pct, 'count': row['cnt']})

    return jsonify({'categories': categories, 'grand_total': round(grand_total, 2), 'total_count': total_count})


@expenses_bp.route('/expenses/today', methods=['GET'])
@login_required
def get_expenses_today():
    """返回指定日期（默认当日）的消费合计。日期由前端传入本地 YYYY-MM-DD。"""
    date = request.args.get('date', '', type=str).strip()
    if not date:
        date = datetime.now().strftime('%Y-%m-%d')
    date_err = validate_date(date)
    if date_err:
        return date_err
    type_value, type_err = _get_query_type_filter()
    if type_err:
        return type_err

    db = get_db()
    cursor = db.cursor()
    query = (
        'SELECT COUNT(*) as cnt, COALESCE(SUM(amount), 0) as total '
        'FROM expenses WHERE user_id = ? AND date = ?'
    )
    params = [g.user_id, date]
    if type_value:
        query += ' AND type = ?'
        params.append(type_value)
    cursor.execute(query, params)
    row = cursor.fetchone()
    return jsonify({
        'date': date,
        'count': row['cnt'],
        'total': round(row['total'], 2)
    })


@expenses_bp.route('/expenses/overview', methods=['GET'])
@login_required
def get_expenses_overview():
    """按月返回收支汇总及分类明细（默认当月）。"""
    month = (request.args.get('month') or '').strip()
    if not month:
        month = datetime.now().strftime('%Y-%m')
    start, end = month_to_range(month)
    if not (start and end):
        return jsonify({'error': '月份参数不合法'}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        "SELECT CASE WHEN type = 'income' THEN 'income' ELSE 'expense' END AS kind, "
        "COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt "
        "FROM expenses WHERE user_id = ? AND date >= ? AND date < ? GROUP BY kind",
        (g.user_id, start, end))
    totals = {'income': {'total': 0.0, 'count': 0},
              'expense': {'total': 0.0, 'count': 0}}
    for row in cursor.fetchall():
        kind = row['kind']
        totals[kind] = {
            'total': round(float(row['total'] or 0), 2),
            'count': int(row['cnt'] or 0),
        }

    cursor.execute(
        "SELECT CASE WHEN type = 'income' THEN 'income' ELSE 'expense' END AS kind, "
        "category, COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt "
        "FROM expenses WHERE user_id = ? AND date >= ? AND date < ? "
        "GROUP BY kind, category ORDER BY total DESC",
        (g.user_id, start, end))
    income_categories = []
    expense_categories = []
    grand_total = round(totals['income']['total'] + totals['expense']['total'], 2)
    for row in cursor.fetchall():
        total = round(float(row['total'] or 0), 2)
        item = {
            'category': row['category'],
            'amount': total,
            'count': int(row['cnt'] or 0),
            'percentage': round(total / grand_total * 100, 1) if grand_total > 0 else 0,
        }
        if row['kind'] == 'income':
            income_categories.append(item)
        else:
            expense_categories.append(item)

    return jsonify({
        'month': month,
        'income': totals['income'],
        'expense': totals['expense'],
        'balance': round(totals['income']['total'] - totals['expense']['total'], 2),
        'income_categories': income_categories,
        'expense_categories': expense_categories,
    })


@expenses_bp.route('/expenses/stats/monthly', methods=['GET'])
@login_required
def get_expenses_stats_monthly():
    conditions, params, cross_year, err = _build_stats_filters()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    where_clause = ' AND '.join(conditions)

    if cross_year:
        cursor.execute(
            f"SELECT substr(date, 1, 7) as period, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY period ORDER BY period",
            params
        )
    else:
        cursor.execute(
            f"SELECT CAST(substr(date, 6, 2) AS INTEGER) as month, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY month ORDER BY month",
            params
        )
    rows = cursor.fetchall()

    months = []
    for row in rows:
        if cross_year:
            period = row['period']
            year_part, month_part = period.split('-', 1)
            months.append({'period': period, 'year': int(year_part), 'month': int(month_part),
                           'total': round(row['total'] or 0, 2)})
        else:
            months.append({'month': row['month'], 'total': round(row['total'] or 0, 2)})

    return jsonify({'months': months})


@expenses_bp.route('/expenses/stats/monthly-by-category', methods=['GET'])
@login_required
def get_expenses_stats_monthly_by_category():
    """按月×分类返回支出明细，供堆叠图使用。"""
    conditions, params, cross_year, err = _build_stats_filters()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    where_clause = ' AND '.join(conditions)

    if cross_year:
        cursor.execute(
            f"SELECT substr(date, 1, 7) as period, category, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY period, category ORDER BY period, total DESC",
            params
        )
    else:
        cursor.execute(
            f"SELECT CAST(substr(date, 6, 2) AS INTEGER) as month, category, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY month, category ORDER BY month, total DESC",
            params
        )
    rows = cursor.fetchall()

    # 收集所有分类
    categories_set = set()
    month_map = {}  # month -> {category: total}
    for row in rows:
        m = row['period'] if cross_year else row['month']
        cat = row['category']
        categories_set.add(cat)
        if m not in month_map:
            month_map[m] = {}
        month_map[m][cat] = round(row['total'] or 0, 2)

    months = sorted(month_map.keys())
    categories = sorted(categories_set)

    return jsonify({
        'months': months,
        'categories': categories,
        'data': {str(m): month_map[m] for m in months},
    })


@expenses_bp.route('/expenses/stats/daily', methods=['GET'])
@login_required
def get_expenses_stats_daily():
    """按日返回支出汇总，用于日均分析。"""
    conditions, params, _cross_year, err = _build_stats_filters()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    where_clause = ' AND '.join(conditions)

    cursor.execute(
        f"SELECT date, SUM(amount) as total, COUNT(*) as cnt "
        f"FROM expenses WHERE {where_clause} GROUP BY date ORDER BY date",
        params
    )
    rows = cursor.fetchall()

    daily = []
    for row in rows:
        daily.append({'date': row['date'], 'total': round(row['total'] or 0, 2), 'count': row['cnt']})

    return jsonify({'daily': daily})


@expenses_bp.route('/expenses/stats/category-trend', methods=['GET'])
@login_required
def get_expenses_stats_category_trend():
    """按分类返回月度支出趋势，用于多线对比。"""
    conditions, params, cross_year, err = _build_stats_filters()
    if err:
        return err
    # 指定关注的分类，逗号分隔；为空则返回全部
    focus = request.args.get('focus', '', type=str)
    if focus:
        focus_cats = [c.strip() for c in focus.split(',') if c.strip()]
        focus_cats = focus_cats[:50]
        if focus_cats:
            ph = ','.join(['?'] * len(focus_cats))
            conditions.append(f'category IN ({ph})')
            params.extend(focus_cats)

    db = get_db()
    cursor = db.cursor()
    where_clause = ' AND '.join(conditions)

    if cross_year:
        cursor.execute(
            f"SELECT category, substr(date, 1, 7) as period, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY category, period ORDER BY category, period",
            params
        )
    else:
        cursor.execute(
            f"SELECT category, CAST(substr(date, 6, 2) AS INTEGER) as month, SUM(amount) as total "
            f"FROM expenses WHERE {where_clause} GROUP BY category, month ORDER BY category, month",
            params
        )
    rows = cursor.fetchall()

    # 整理为 {category: {month: total}}
    cat_map = {}
    months_set = set()
    for row in rows:
        cat = row['category']
        m = row['period'] if cross_year else row['month']
        months_set.add(m)
        if cat not in cat_map:
            cat_map[cat] = {}
        cat_map[cat][m] = round(row['total'] or 0, 2)

    return jsonify({
        'months': sorted(months_set),
        'categories': sorted(cat_map.keys()),
        'data': cat_map,
    })


@expenses_bp.route('/expenses/export', methods=['GET', 'POST'])
@login_required
def export_expenses():
    """导出消费/收支记录为 CSV"""
    try:
        db = get_db()
        cursor = db.cursor()

        if request.method == 'POST':
            data, err = safe_get_json()
            if err:
                return err
            data = data or {}
            ids = data.get('ids', [])
            if not ids:
                return jsonify({'error': 'ids不能为空'}), 400
            if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                return jsonify({'error': 'ids必须为整数列表'}), 400
            if len(ids) > MAX_EXPORT_IDS:
                return jsonify({'error': f'单次最多导出 {MAX_EXPORT_IDS} 条记录'}), 400
            include_type = data.get('include_type') in (True, 1, '1', 'true', 'yes', 'True')
            placeholders = ','.join(['?'] * len(ids))
            params = list(ids) + [g.user_id]
            cursor.execute(
                f"SELECT id, category, amount, remark, date, type FROM expenses "
                f"WHERE id IN ({placeholders}) AND user_id = ? ORDER BY date DESC",
                params)
            rows = fetchall_dicts(cursor)
        else:
            date = request.args.get('date', '')
            year = request.args.get('year', '')
            month = request.args.get('month', '').strip()
            category = request.args.get('category', '')
            include_type = (request.args.get('include_type') or '').strip().lower() in ('1', 'true', 'yes')
            type_value, type_err = _get_query_type_filter()
            if type_err:
                return type_err
            conditions = ['user_id = ?']
            params = [g.user_id]
            if type_value:
                conditions.append('type = ?')
                params.append(type_value)
            if date:
                date_err = validate_date(date)
                if date_err:
                    return date_err
                conditions.append('date = ?')
                params.append(date)
            if month:
                m_start, m_end = month_to_range(month)
                if not (m_start and m_end):
                    return jsonify({'error': '月份参数不合法'}), 400
                conditions.append('date >= ? AND date < ?')
                params.extend([m_start, m_end])
            if year:
                yr_start, yr_end = year_to_range(year)
                if yr_start and yr_end:
                    conditions.append('date >= ? AND date < ?')
                    params.extend([yr_start, yr_end])
                else:
                    return jsonify({'error': '年份参数不合法'}), 400
            if category:
                conditions.append('category = ?')
                params.append(category)
            where_clause = ' AND '.join(conditions)
            cursor.execute(
                f"SELECT id, category, amount, remark, date, type FROM expenses "
                f"WHERE {where_clause} ORDER BY date DESC LIMIT 10000", params)
            rows = fetchall_dicts(cursor)

        if not rows:
            return jsonify({'error': '没有数据可导出'}), 404

        def generate_csv():
            output = io.StringIO()
            writer = csv.writer(output, lineterminator='\n')
            if include_type:
                writer.writerow(['ID', '类型', '分类', '金额', '日期', '备注'])
            else:
                writer.writerow(['ID', '分类', '金额', '日期', '备注'])
            for r in rows:
                line = output.getvalue()
                yield encode_gbk(line)
                output.seek(0)
                output.truncate(0)
                if include_type:
                    type_label = '收入' if r.get('type') == 'income' else '支出'
                    writer.writerow([
                        sanitize_csv_field(r['id']), type_label,
                        sanitize_csv_field(r['category']), float(r['amount']),
                        sanitize_csv_field(r['date']), sanitize_csv_field(r['remark'] or ''),
                    ])
                else:
                    writer.writerow([
                        sanitize_csv_field(r['id']), sanitize_csv_field(r['category']),
                        float(r['amount']), sanitize_csv_field(r['date']),
                        sanitize_csv_field(r['remark'] or ''),
                    ])
            final = output.getvalue()
            if final:
                yield encode_gbk(final)

        prefix = 'finance_record' if include_type else 'expense_record'
        safe_filename = f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
        response = Response(generate_csv(), mimetype='text/csv;charset=gbk')
        response.headers['Content-Disposition'] = attachment_content_disposition(
            safe_filename, fallback=safe_filename)
        return response
    except Exception as e:
        logger.warning('export_expenses failed: %s', e)
        return jsonify({'error': '导出消费记录失败'}), 500


@expenses_bp.route('/expenses/import', methods=['POST'])
@login_required
def import_expenses():
    """从 CSV 导入消费记录。

    支持本系统导出的 GBK CSV（ID,分类,金额,日期,备注），
    也兼容 UTF-8 / UTF-8 BOM、以及 Excel 另存后常见的 2026/8/15 日期格式。
    导入为追加写入，不会覆盖已有记录。
    """
    try:
        file = request.files.get('file')
        if file is None or not file.filename:
            return jsonify({'error': '请选择要导入的 CSV 文件'}), 400
        if not file.filename.lower().endswith('.csv'):
            return jsonify({'error': '仅支持 .csv 文件'}), 400

        raw = file.read(MAX_IMPORT_BYTES + 1)
        if len(raw) > MAX_IMPORT_BYTES:
            return jsonify({'error': '文件过大，最大支持 10MB'}), 400
        if not raw.strip():
            return jsonify({'error': '文件内容为空'}), 400

        rows, parse_err = _parse_expense_csv(_decode_import_csv(raw))
        if parse_err:
            return jsonify({'error': parse_err}), 400
        if not rows:
            return jsonify({'error': '文件中没有可导入的记录'}), 400

        params = []
        skipped = 0
        details = []
        for index, (category, amount_text, date_text, remark, type_text) in enumerate(rows, start=2):
            finance_type = _normalize_import_type(type_text)
            if finance_type is None:
                skipped += 1
                if len(details) < 5:
                    details.append(f'第{index}行：类型“{type_text}”不合法')
                continue
            if category not in _categories_for_type(finance_type):
                skipped += 1
                if len(details) < 5:
                    details.append(f'第{index}行：分类“{category}”不在可选分类中')
                continue
            amount = _parse_import_amount(amount_text)
            if amount is None:
                skipped += 1
                if len(details) < 5:
                    details.append(f'第{index}行：金额格式错误')
                continue
            date = _normalize_import_date(date_text)
            if not date:
                skipped += 1
                if len(details) < 5:
                    details.append(f'第{index}行：日期格式错误')
                continue
            if len(remark) > MAX_REMARK_LENGTH:
                skipped += 1
                if len(details) < 5:
                    details.append(f'第{index}行：备注不能超过{MAX_REMARK_LENGTH}个字符')
                continue
            params.append((category, amount, remark, date, finance_type, g.user_id))

        inserted = len(params)
        if inserted == 0:
            return jsonify({
                'error': '没有可导入的有效记录',
                'inserted': 0,
                'skipped': skipped,
                'details': details,
            }), 400

        db = get_db()
        cursor = db.cursor()
        cursor.executemany(
            'INSERT INTO expenses (category, amount, remark, date, type, user_id) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            params
        )
        err = safe_commit(db)
        if err:
            return err

        message = f'导入完成：成功 {inserted} 条，跳过 {skipped} 条'
        return jsonify({
            'message': message,
            'inserted': inserted,
            'skipped': skipped,
            'details': details,
        }), 200
    except Exception as e:
        logger.warning('import_expenses failed: %s', e)
        return jsonify({'error': '导入消费记录失败'}), 500
