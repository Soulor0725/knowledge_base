"""猕猴桃销售路由模块"""
import io
import csv
import re
import math
import logging
from datetime import datetime, timezone
from flask import request, jsonify, g, Response, stream_with_context
from routes import kiwi_sales_bp
from db import get_db
from utils import (safe_get_json, safe_commit, clamp_pagination, validate_date,
                   year_to_range, fetchall_dicts, sanitize_csv_field, encode_gbk,
                   attachment_content_disposition)
from auth_utils import login_required

logger = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 10000
MAX_EXPORT_IDS = 500
MAX_QUANTITY = 1_000_000_000
MAX_PAYMENT_AMOUNT = 1e12


def _year_filter_arg():
    """解析可选的 year 查询参数，返回 (SQL 过滤片段, 参数列表, 错误响应)。"""
    year = request.args.get('year', '', type=str).strip()
    if not year:
        return '', [], None
    yr_start, yr_end = year_to_range(year)
    if not (yr_start and yr_end):
        return None, None, (jsonify({'error': '年份参数不合法'}), 400)
    return 'AND order_date >= ? AND order_date < ?', [yr_start, yr_end], None

_IMPORT_HEADER_ALIASES = {
    '客户名': 'customer_name', '客户': 'customer_name', 'customer_name': 'customer_name', 'customer': 'customer_name',
    '电话': 'phone', '手机号': 'phone', 'phone': 'phone',
    '地址': 'address', '收货地址': 'address', 'address': 'address',
    '接单日期': 'order_date', '订单日期': 'order_date', 'order_date': 'order_date', 'date': 'order_date',
    '状态': 'status', '发货状态': 'status', 'status': 'status',
    '运单号': 'tracking_number', '物流单号': 'tracking_number',
    'tracking_number': 'tracking_number', 'tracking': 'tracking_number',
    '规格': 'remark', '备注': 'remark', '规格/备注': 'remark', 'remark': 'remark',
    '数量': 'quantity', 'quantity': 'quantity',
    '支付金额': 'payment_amount', '金额': 'payment_amount',
    'payment_amount': 'payment_amount', 'amount': 'payment_amount',
    '销售人': 'salesperson', 'salesperson': 'salesperson',
}


def _decode_import_csv(raw):
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def _unsanitize_import_value(value):
    if len(value) >= 2 and value[0] == "'" and value[1] in ('=', '+', '-', '@', '\t', '\r'):
        return value[1:]
    return value


def _import_header_key(cell):
    key = (cell or '').strip().lstrip('\ufeff').lower().replace(' ', '')
    return _IMPORT_HEADER_ALIASES.get(key)


def _parse_kiwi_sales_csv(text):
    reader = csv.reader(io.StringIO(text))
    mapping = None
    rows = []
    try:
        for row in reader:
            if not row or all(not (cell or '').strip() for cell in row):
                continue
            if mapping is None:
                mapping = {}
                for index, cell in enumerate(row):
                    key = _import_header_key(cell)
                    if key and key not in mapping:
                        mapping[key] = index
                missing = [
                    label for key, label in (
                        ('customer_name', '客户名'), ('phone', '电话'),
                        ('address', '地址'), ('order_date', '接单日期')
                    ) if key not in mapping
                ]
                if missing:
                    return [], f'CSV 表头缺少：{"、".join(missing)}'
                continue
            if len(rows) >= MAX_IMPORT_ROWS:
                return [], f'单次最多导入 {MAX_IMPORT_ROWS} 条记录，请拆分文件后再试'

            values = {}
            for key, index in mapping.items():
                value = row[index] if index < len(row) else ''
                values[key] = _unsanitize_import_value((value or '').strip())
            values['_line'] = reader.line_num
            rows.append(values)
    except csv.Error:
        return [], 'CSV 文件格式错误'

    if mapping is None:
        return [], 'CSV 文件为空或缺少表头'
    return rows, None


def _normalize_import_date(value):
    value = (value or '').strip().split(' ')[0].replace('/', '-').replace('.', '-')
    try:
        return datetime.strptime(value, '%Y-%m-%d').strftime('%Y-%m-%d')
    except (ValueError, TypeError):
        return None


def _parse_import_quantity(value):
    text = (value or '').strip()
    if not text:
        return 0
    try:
        number = float(text.replace(',', '').replace('，', ''))
        if not math.isfinite(number) or not number.is_integer() or number < 0 or number > 9223372036854775807:
            return None
        return int(number)
    except (ValueError, TypeError, OverflowError):
        return None


def _parse_import_amount(value):
    text = (value or '').strip()
    for char in (',', '，', '¥', '￥', ' '):
        text = text.replace(char, '')
    try:
        amount = float(text)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(amount) or amount < 0:
        return None
    return round(amount, 2)


def _str_field(data, key, default=''):
    value = data.get(key, default)
    if value is None:
        return ''
    if not isinstance(value, str):
        return None
    return value.strip()


def _validate_kiwi_sale_data(data):
    """Validate kiwi sale input. Returns (error_tuple_or_None, validated_fields_or_None)."""
    customer_name = _str_field(data, 'customer_name')
    if customer_name is None:
        return (jsonify({'error': '客户名格式不正确'}), 400), None
    if not customer_name:
        return (jsonify({'error': '客户名不能为空'}), 400), None
    if len(customer_name) > 50:
        return (jsonify({'error': '客户名不能超过50个字符'}), 400), None

    # 电话校验
    phone = _str_field(data, 'phone')
    if phone is None:
        return (jsonify({'error': '电话号码格式不正确'}), 400), None
    if not phone:
        return (jsonify({'error': '电话号码不能为空'}), 400), None
    if not phone.isdigit() or len(phone) != 11:
        return (jsonify({'error': '请输入有效的11位手机号码'}), 400), None

    # 地址校验
    address = _str_field(data, 'address')
    if address is None:
        return (jsonify({'error': '收货地址格式不正确'}), 400), None
    if not address:
        return (jsonify({'error': '收货地址不能为空'}), 400), None
    if len(address) > 200:
        return (jsonify({'error': '地址不能超过200个字符'}), 400), None

    # 接单日期校验
    order_date = data.get('order_date')
    if not isinstance(order_date, str) or not order_date.strip():
        if order_date is None or order_date == '':
            return (jsonify({'error': '接单日期不能为空'}), 400), None
        return (jsonify({'error': '接单日期格式错误，请使用YYYY-MM-DD'}), 400), None
    order_date = order_date.strip()
    date_err = validate_date(order_date, '接单日期')
    if date_err:
        return date_err

    # 发货日期校验
    ship_date = data.get('ship_date', '')
    if ship_date is not None and not isinstance(ship_date, str):
        return (jsonify({'error': '发货日期格式错误，请使用YYYY-MM-DD'}), 400), None
    ship_date = (ship_date or '').strip()
    if ship_date:
        date_err = validate_date(ship_date, '发货日期')
        if date_err:
            return date_err
        if ship_date < order_date:
            return (jsonify({'error': '发货日期不能早于接单日期'}), 400), None

    # 运单号校验
    tracking_number = _str_field(data, 'tracking_number')
    if tracking_number is None:
        return (jsonify({'error': '运单号格式不正确'}), 400), None
    if tracking_number and len(tracking_number) > 50:
        return (jsonify({'error': '运单号不能超过50个字符'}), 400), None

    # 备注校验
    remark = _str_field(data, 'remark')
    if remark is None:
        return (jsonify({'error': '备注格式不正确'}), 400), None
    if remark and len(remark) > 50:
        return (jsonify({'error': '备注不能超过50个字符'}), 400), None

    # 数量校验
    quantity = data.get('quantity', 0)
    if (isinstance(quantity, bool) or not isinstance(quantity, int)
            or quantity < 0 or quantity > MAX_QUANTITY):
        return (jsonify({'error': '数量必须是0~1000000000之间的整数'}), 400), None

    # 支付金额校验
    payment_amount = data.get('payment_amount', 0.00)
    if isinstance(payment_amount, bool):
        return (jsonify({'error': '支付金额必须是数字'}), 400), None
    try:
        payment_amount = float(payment_amount)
        if not math.isfinite(payment_amount) or payment_amount < 0:
            return (jsonify({'error': '支付金额不能为负数'}), 400), None
        if payment_amount > MAX_PAYMENT_AMOUNT:
            return (jsonify({'error': '支付金额过大'}), 400), None
        payment_amount = round(payment_amount, 2)
    except (ValueError, TypeError):
        return (jsonify({'error': '支付金额必须是数字'}), 400), None

    # 状态校验
    status = _str_field(data, 'status', '未发货')
    if status is None or status not in ['已发货', '未发货']:
        return (jsonify({'error': '状态必须是已发货或未发货'}), 400), None

    # 销售人校验
    salesperson = _str_field(data, 'salesperson')
    if salesperson is None:
        return (jsonify({'error': '销售人格式不正确'}), 400), None
    if salesperson and len(salesperson) > 20:
        return (jsonify({'error': '销售人不能超过20个字符'}), 400), None

    return None, {
        'customer_name': customer_name,
        'phone': phone,
        'address': address,
        'order_date': order_date,
        'tracking_number': tracking_number,
        'remark': remark,
        'quantity': quantity,
        'payment_amount': payment_amount,
        'status': status,
        'salesperson': salesperson,
    }


@kiwi_sales_bp.route('/kiwi-sales', methods=['GET'])
@login_required
def get_kiwi_sales():
    db = get_db()
    cursor = db.cursor()
    
    # 分页参数
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 5, type=int))
    offset = (page - 1) * page_size
    
    # 搜索参数
    customer = request.args.get('customer', '', type=str).strip()
    phone = request.args.get('phone', '', type=str).strip()
    year = request.args.get('year', '', type=str).strip()
    status = request.args.get('status', '', type=str).strip()
    tracking = request.args.get('tracking', '', type=str)
    salesperson = request.args.get('salesperson', '', type=str)
    address = request.args.get('address', '', type=str)
    province = request.args.get('province', '', type=str)
    city = request.args.get('city', '', type=str)
    
    # 构建查询
    conditions = ['user_id = ?']
    params = [g.user_id]
    
    if customer:
        conditions.append('customer_name LIKE ?')
        params.append(f'%{customer}%')
    
    if phone:
        conditions.append('phone LIKE ?')
        params.append(f'%{phone}%')
    
    if year:
        yr_start, yr_end = year_to_range(year)
        if not (yr_start and yr_end):
            return jsonify({'error': '年份参数不合法'}), 400
        conditions.append("order_date >= ? AND order_date < ?")
        params.extend([yr_start, yr_end])
    
    if status:
        conditions.append('status = ?')
        params.append(status)
    
    if tracking:
        conditions.append('tracking_number LIKE ?')
        params.append(f'%{tracking}%')
    
    if salesperson:
        conditions.append('salesperson LIKE ?')
        params.append(f'%{salesperson}%')
    if address:
        conditions.append('address LIKE ?')
        params.append(f'%{address}%')
    
    where_clause = 'WHERE ' + ' AND '.join(conditions)
    
    if province or city:
        data_query = f'''SELECT id, customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson, created_at FROM kiwi_sales {where_clause} ORDER BY created_at DESC'''
        cursor.execute(data_query, params)
        region_sales = []
        for row in cursor.fetchall():
            row_province, row_city = _extract_province_city(row['address'])
            if province:
                province_alias = _PROVINCE_ALIAS.get(province.rstrip('省自治区市'), '')
                normalized_province = province_alias or province
                if row_province != normalized_province:
                    continue
            if city and row_city != city:
                continue
            region_sales.append(dict(row))
        total = len(region_sales)
        sales = region_sales[offset:offset + page_size]
    else:
        # 获取总数
        count_query = f'SELECT COUNT(*) FROM kiwi_sales {where_clause}'
        cursor.execute(count_query, params)
        total = cursor.fetchone()[0]

        # 获取数据
        data_query = f'''SELECT id, customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson, created_at FROM kiwi_sales {where_clause} ORDER BY created_at DESC LIMIT ? OFFSET ?'''
        params.extend([page_size, offset])
        cursor.execute(data_query, params)
        sales = [dict(row) for row in cursor.fetchall()]
    
    return jsonify({
        'sales': sales,
        'total': total,
        'page': page,
        'page_size': page_size
    })


@kiwi_sales_bp.route('/kiwi-sales', methods=['POST'])
@login_required
def add_kiwi_sale():
    data, err = safe_get_json()
    if err:
        return err
    if not data:
        return jsonify({'error': '请提供订单信息（客户名、电话、地址、接单日期等）'}), 400
    
    err, validated = _validate_kiwi_sale_data(data)
    if err:
        return err

    # 数据库操作
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        INSERT INTO kiwi_sales (customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson, user_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (validated['customer_name'], validated['phone'], validated['address'],
          validated['order_date'], validated['status'], validated['tracking_number'],
          validated['remark'], validated['quantity'], validated['payment_amount'],
          validated['salesperson'], g.user_id))
    err = safe_commit(db)
    if err:
        return err

    return jsonify({'message': '添加成功', 'id': cursor.lastrowid}), 201


@kiwi_sales_bp.route('/kiwi-sales/<int:sale_id>', methods=['PUT'])
@login_required
def update_kiwi_sale(sale_id):
    data, err = safe_get_json()
    if err:
        return err
    if not data:
        return jsonify({'error': '请提供订单信息（客户名、电话、地址、接单日期等）'}), 400
    
    err, validated = _validate_kiwi_sale_data(data)
    if err:
        return err

    # 数据库操作
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        UPDATE kiwi_sales SET customer_name=?, phone=?, address=?, order_date=?, status=?, tracking_number=?, remark=?, quantity=?, payment_amount=?, salesperson=?
        WHERE id=? AND user_id=?
    ''', (validated['customer_name'], validated['phone'], validated['address'],
          validated['order_date'], validated['status'], validated['tracking_number'],
          validated['remark'], validated['quantity'], validated['payment_amount'],
          validated['salesperson'], sale_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '记录不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '更新成功'})


@kiwi_sales_bp.route('/kiwi-sales/<int:sale_id>', methods=['DELETE'])
@login_required
def delete_kiwi_sale(sale_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM kiwi_sales WHERE id=? AND user_id=?', (sale_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '记录不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '删除成功'})


@kiwi_sales_bp.route('/kiwi-sales/batch-delete', methods=['POST'])
@login_required
def batch_delete_kiwi_sales():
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
    cursor.execute(f'DELETE FROM kiwi_sales WHERE id IN ({placeholders}) AND user_id=?', ids + [g.user_id])
    deleted = cursor.rowcount
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': f'成功删除 {deleted} 条记录', 'deleted': deleted})


@kiwi_sales_bp.route('/kiwi-sales-report', methods=['GET'])
@login_required
def get_kiwi_sales_report():
    db = get_db()
    cursor = db.cursor()
    
    # 获取分页参数
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 5, type=int))
    
    # 获取年份筛选参数
    year_filter, year_params, year_err = _year_filter_arg()
    if year_err:
        return year_err
    
    # 先获取所有客户数据进行分组计算，按最新接单日期倒序排列
    cursor.execute(f'''
        SELECT customer_name, remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount, MAX(order_date) as latest_order_date
        FROM kiwi_sales
        WHERE user_id = ? AND customer_name IS NOT NULL AND customer_name != '' {year_filter}
        GROUP BY customer_name, remark
        ORDER BY latest_order_date DESC, customer_name, remark
        LIMIT 5000
    ''', (g.user_id,) + tuple(year_params))
    
    all_results = [dict(row) for row in cursor.fetchall()]
    
    # 按客户名分组，保持SQL查询的排序顺序（按最新接单日期倒序）
    grouped_data = {}
    customers_order = []  # 保持客户出现的顺序
    for row in all_results:
        customer = row['customer_name']
        if customer not in grouped_data:
            grouped_data[customer] = {
                'customer_name': customer,
                'items': [],
                'total_quantity': 0,
                'total_amount': 0,
                'latest_order_date': row.get('latest_order_date', '')
            }
            customers_order.append(customer)
        grouped_data[customer]['items'].append(row)
        grouped_data[customer]['total_quantity'] += (row['total_quantity'] or 0)
        grouped_data[customer]['total_amount'] += (row['total_amount'] or 0)
    
    # 按客户出现的顺序转换为列表（SQL查询已按最新接单日期倒序排列）
    customers_list = [grouped_data[customer] for customer in customers_order]
    total_customers = len(customers_list)
    total_pages = (total_customers + page_size - 1) // page_size
    
    # 获取当前页数据
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    page_customers = customers_list[start_idx:end_idx]
    
    # 展平数据用于前端显示
    report_data = []
    for customer in page_customers:
        report_data.extend(customer['items'])

    # 汇总统计：按规格（remark）分组统计数量和金额
    cursor.execute(f'''
        SELECT remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount
        FROM kiwi_sales
        WHERE user_id = ? {year_filter}
        GROUP BY remark
    ''', (g.user_id,) + tuple(year_params))
    summary_rows = cursor.fetchall()
    summary = {}
    total_quantity = 0
    total_amount = 0
    for row in summary_rows:
        remark = row['remark'] or '其他'
        qty = row['total_quantity'] or 0
        amt = row['total_amount'] or 0
        total_quantity += qty
        total_amount += amt
        if remark not in summary:
            summary[remark] = {'quantity': 0, 'amount': 0}
        summary[remark]['quantity'] += qty
        summary[remark]['amount'] += amt

    summary_output = {k: {'quantity': v['quantity'], 'amount': round(v['amount'], 2)} for k, v in summary.items()}

    # 按销售人分组统计数量、规格、总金额、订单数
    cursor.execute(f'''
        SELECT salesperson, remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount, COUNT(*) as order_count
        FROM kiwi_sales
        WHERE user_id = ? {year_filter}
        GROUP BY salesperson, remark
    ''', (g.user_id,) + tuple(year_params))
    sp_rows = cursor.fetchall()
    salesperson_stats = {}
    for row in sp_rows:
        sp = (row['salesperson'] or '').strip() or '未指定'
        remark = row['remark'] or '其他'
        qty = row['total_quantity'] or 0
        amt = row['total_amount'] or 0
        if sp not in salesperson_stats:
            salesperson_stats[sp] = {'total_quantity': 0, 'total_amount': 0, 'order_count': 0, 'specs': {}}
        salesperson_stats[sp]['total_quantity'] += qty
        salesperson_stats[sp]['total_amount'] += amt
        salesperson_stats[sp]['order_count'] += row['order_count'] or 0
        if remark not in salesperson_stats[sp]['specs']:
            salesperson_stats[sp]['specs'][remark] = {'quantity': 0, 'amount': 0}
        salesperson_stats[sp]['specs'][remark]['quantity'] += qty
        salesperson_stats[sp]['specs'][remark]['amount'] += amt

    # 序列化销售人统计
    salesperson_summary = {}
    for sp, data in salesperson_stats.items():
        salesperson_summary[sp] = {
            'total_quantity': data['total_quantity'],
            'order_count': data['order_count'],
            'total_amount': round(data['total_amount'], 2),
            'specs': {k: {'quantity': v['quantity'], 'amount': round(v['amount'], 2)} for k, v in data['specs'].items()}
        }

    return jsonify({
        'report': report_data,
        'page': page,
        'page_size': page_size,
        'total_customers': total_customers,
        'total_pages': total_pages,
        'summary': {
            **summary_output,
            'total_quantity': total_quantity,
            'total_amount': round(total_amount, 2)
        },
        'salesperson_summary': salesperson_summary
    })


@kiwi_sales_bp.route('/kiwi-order-source', methods=['GET'])
@login_required
def get_order_source():
    db = get_db()
    cursor = db.cursor()
    
    # 获取年份筛选参数
    year_filter, year_params, year_err = _year_filter_arg()
    if year_err:
        return year_err
    
    # 按销售人分组统计数量、规格、总金额、订单数
    cursor.execute(f'''
        SELECT salesperson, remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount, COUNT(*) as order_count
        FROM kiwi_sales
        WHERE user_id = ? {year_filter}
        GROUP BY salesperson, remark
    ''', (g.user_id,) + tuple(year_params))
    sp_rows = cursor.fetchall()
    salesperson_stats = {}
    for row in sp_rows:
        sp = (row['salesperson'] or '').strip() or '未指定'
        remark = row['remark'] or '其他'
        qty = row['total_quantity'] or 0
        amt = row['total_amount'] or 0
        if sp not in salesperson_stats:
            salesperson_stats[sp] = {'total_quantity': 0, 'total_amount': 0, 'order_count': 0, 'specs': {}}
        salesperson_stats[sp]['total_quantity'] += qty
        salesperson_stats[sp]['total_amount'] += amt
        salesperson_stats[sp]['order_count'] += row['order_count'] or 0
        if remark not in salesperson_stats[sp]['specs']:
            salesperson_stats[sp]['specs'][remark] = {'quantity': 0, 'amount': 0}
        salesperson_stats[sp]['specs'][remark]['quantity'] += qty
        salesperson_stats[sp]['specs'][remark]['amount'] += amt

    # 序列化销售人统计
    salesperson_summary = {}
    for sp, data in salesperson_stats.items():
        salesperson_summary[sp] = {
            'total_quantity': data['total_quantity'],
            'order_count': data['order_count'],
            'total_amount': round(data['total_amount'], 2),
            'specs': {k: {'quantity': v['quantity'], 'amount': round(v['amount'], 2)} for k, v in data['specs'].items()}
        }

    return jsonify({
        'salesperson_summary': salesperson_summary
    })


@kiwi_sales_bp.route('/kiwi-sales/export', methods=['GET', 'POST'])
@login_required
def export_kiwi_sales():
    try:
        db = get_db()
        cursor = db.cursor()
        
        # 初始化变量（POST 和 GET 共用文件名生成）
        customer = ''
        year = ''
        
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
            placeholders = ','.join(['?'] * len(ids))
            params = list(ids) + [g.user_id]
            cursor.execute(f'''SELECT id, customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson 
                              FROM kiwi_sales WHERE id IN ({placeholders}) AND user_id = ? ORDER BY created_at DESC''', params)
        else:
            customer = request.args.get('customer', '', type=str).strip()
            phone = request.args.get('phone', '', type=str).strip()
            year = request.args.get('year', '', type=str).strip()
            status = request.args.get('status', '', type=str).strip()
            tracking = request.args.get('tracking', '', type=str).strip()
            salesperson = request.args.get('salesperson', '', type=str).strip()
            address = request.args.get('address', '', type=str).strip()
            conditions = ['user_id = ?']
            params = [g.user_id]
            if customer:
                conditions.append('customer_name LIKE ?')
                params.append(f'%{customer}%')
            if phone:
                conditions.append('phone LIKE ?')
                params.append(f'%{phone}%')
            if year:
                yr_start, yr_end = year_to_range(year)
                if not (yr_start and yr_end):
                    return jsonify({'error': '年份参数不合法'}), 400
                conditions.append("order_date >= ? AND order_date < ?")
                params.extend([yr_start, yr_end])
            if status:
                conditions.append('status = ?')
                params.append(status)
            if tracking:
                conditions.append('tracking_number LIKE ?')
                params.append(f'%{tracking}%')
            if salesperson:
                conditions.append('salesperson LIKE ?')
                params.append(f'%{salesperson}%')
            if address:
                conditions.append('address LIKE ?')
                params.append(f'%{address}%')
            where_clause = 'WHERE ' + ' AND '.join(conditions)
            cursor.execute(f'''SELECT id, customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson 
                              FROM kiwi_sales {where_clause} ORDER BY created_at DESC LIMIT 10000''', params)
        
        rows = fetchall_dicts(cursor)
        if not rows:
            return jsonify({'error': '没有数据可导出'}), 404

        output = io.StringIO()
        writer = csv.writer(output, lineterminator='\n')
        writer.writerow(['序号', '客户名', '电话', '地址', '接单日期', '状态', '运单号', '规格', '数量', '支付金额', '销售人'])
        for idx, r in enumerate(rows):
            writer.writerow([
                idx + 1,
                sanitize_csv_field(r['customer_name']),
                sanitize_csv_field(r['phone']),
                sanitize_csv_field(r['address']),
                sanitize_csv_field(r['order_date'] or ''),
                sanitize_csv_field(r['status'] or '未发货'),
                sanitize_csv_field(r['tracking_number'] or ''),
                sanitize_csv_field(r['remark'] or ''),
                r['quantity'] or 0,
                (r['payment_amount'] or 0),
                sanitize_csv_field(r['salesperson'] or '')
            ])

        date_str = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')
        fallback_filename = f'kiwi_sales_export_{date_str}.csv'
        if request.method == 'POST':
            safe_filename = f"kiwi_sales_selected_{date_str}.csv"
        else:
            suffix = ''
            if customer:
                safe_customer = re.sub(r'[\\/:*?"<>|\r\n]+', '_', customer)[:30]
                suffix += f"_{safe_customer}"
            if year:
                suffix += f"_{year}year"
            safe_filename = f"kiwi_sales{suffix}_{date_str}.csv"
        
        csv_bytes = encode_gbk(output.getvalue())
        response = Response(csv_bytes, mimetype='text/csv;charset=gbk')
        response.headers['Content-Disposition'] = attachment_content_disposition(
            safe_filename, fallback=fallback_filename)
        return response
    except Exception as e:
        logger.warning('export_kiwi_sales failed: %s', e)
        return jsonify({'error': '导出猕猴桃销售记录失败'}), 500


@kiwi_sales_bp.route('/kiwi-sales/import-template', methods=['GET'])
@login_required
def download_kiwi_sales_import_template():
    output = io.StringIO()
    writer = csv.writer(output, lineterminator='\r\n')
    writer.writerow(['序号', '客户名', '电话', '地址', '接单日期', '状态', '运单号', '规格', '数量', '支付金额', '销售人'])
    response = Response(encode_gbk(output.getvalue()), mimetype='text/csv;charset=gbk')
    response.headers['Content-Disposition'] = attachment_content_disposition(
        'kiwi_sales_import_template.csv', fallback='kiwi_sales_import_template.csv')
    return response


@kiwi_sales_bp.route('/kiwi-sales/import', methods=['POST'])
@login_required
def import_kiwi_sales():
    """从本系统导出格式或同字段模板的 CSV 追加导入销售订单。"""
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

        rows, parse_error = _parse_kiwi_sales_csv(_decode_import_csv(raw))
        if parse_error:
            return jsonify({'error': parse_error}), 400
        if not rows:
            return jsonify({'error': '文件中没有可导入的记录'}), 400

        params = []
        skipped = 0
        details = []
        for row in rows:
            line = row.pop('_line')
            order_date = _normalize_import_date(row.get('order_date', ''))
            quantity = _parse_import_quantity(row.get('quantity', ''))
            payment_amount = _parse_import_amount(row.get('payment_amount', ''))
            if not order_date:
                reason = '接单日期格式错误'
            elif quantity is None:
                reason = '数量格式错误'
            elif payment_amount is None:
                reason = '支付金额格式错误'
            else:
                data = {
                    'customer_name': row.get('customer_name', ''),
                    'phone': row.get('phone', ''),
                    'address': row.get('address', ''),
                    'order_date': order_date,
                    'status': row.get('status') or '未发货',
                    'tracking_number': row.get('tracking_number', ''),
                    'remark': row.get('remark', ''),
                    'quantity': quantity,
                    'payment_amount': payment_amount,
                    'salesperson': row.get('salesperson', ''),
                }
                validation_error, validated = _validate_kiwi_sale_data(data)
                if validation_error:
                    error_response, _ = validation_error
                    reason = error_response.get_json().get('error', '订单信息格式错误')
                else:
                    params.append((
                        validated['customer_name'], validated['phone'], validated['address'],
                        validated['order_date'], validated['status'], validated['tracking_number'],
                        validated['remark'], validated['quantity'], validated['payment_amount'],
                        validated['salesperson'], g.user_id
                    ))
                    continue

            skipped += 1
            if len(details) < 10:
                details.append(f'第{line}行：{reason}')

        inserted = len(params)
        if not inserted:
            return jsonify({
                'error': '没有可导入的有效订单',
                'inserted': 0,
                'skipped': skipped,
                'details': details,
            }), 400

        db = get_db()
        cursor = db.cursor()
        cursor.executemany(
            '''INSERT INTO kiwi_sales
               (customer_name, phone, address, order_date, status, tracking_number,
                remark, quantity, payment_amount, salesperson, user_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            params
        )
        err = safe_commit(db)
        if err:
            return err

        return jsonify({
            'message': f'导入完成：成功 {inserted} 条，跳过 {skipped} 条',
            'inserted': inserted,
            'skipped': skipped,
            'details': details,
        }), 200
    except Exception as e:
        logger.warning('import_kiwi_sales failed: %s', e)
        return jsonify({'error': '导入猕猴桃销售订单失败'}), 500


# 省市区域统计：当年每个省、市订单数量，数量 + 百分比（饼图数据）
_COMMON_CITIES = [
    '北京', '上海', '天津', '重庆', '石家庄', '太原', '呼和浩特', '沈阳', '长春', '哈尔滨',
    '南京', '杭州', '合肥', '福州', '南昌', '济南', '郑州', '武汉', '长沙', '广州', '南宁',
    '海口', '成都', '贵阳', '昆明', '拉萨', '西安', '兰州', '西宁', '银川', '乌鲁木齐',
    '深圳', '东莞', '佛山', '无锡', '苏州', '宁波', '温州', '厦门', '青岛', '大连', '中山',
    '常州', '嘉兴', '绍兴', '惠州', '珠海', '汕头', '台州', '温州', '漳州', '泉州',
]
_COMMON_CITIES_SORTED = sorted(_COMMON_CITIES, key=len, reverse=True)

_PROVINCES = [
    '北京市', '天津市', '上海市', '重庆市',
    '安徽省', '福建省', '甘肃省', '广东省', '贵州省', '海南省', '河北省', '河南省',
    '黑龙江省', '湖北省', '湖南省', '吉林省', '江苏省', '江西省', '辽宁省', '内蒙古自治区',
    '宁夏回族自治区', '青海省', '山东省', '山西省', '陕西省', '四川省', '新疆维吾尔自治区',
    '西藏自治区', '云南省', '浙江省', '广西壮族自治区',
    '香港特别行政区', '澳门特别行政区', '台湾省',
]
_PROVINCES_SORTED = sorted(_PROVINCES, key=len, reverse=True)

# 省/自治区简称 -> 全称
_PROVINCE_ALIAS = {
    '北京': '北京市', '天津': '天津市', '上海': '上海市', '重庆': '重庆市',
    '陕西': '陕西省', '甘肃': '甘肃省', '广东': '广东省', '贵州': '贵州省', '海南': '海南省',
    '河北': '河北省', '河南': '河南省', '黑龙江': '黑龙江省', '湖北': '湖北省', '湖南': '湖南省',
    '吉林': '吉林省', '江苏': '江苏省', '江西': '江西省', '辽宁': '辽宁省', '内蒙古': '内蒙古自治区',
    '宁夏': '宁夏回族自治区', '青海': '青海省', '山东': '山东省', '山西': '山西省', '四川': '四川省',
    '新疆': '新疆维吾尔自治区', '西藏': '西藏自治区', '云南': '云南省', '浙江': '浙江省',
    '广西': '广西壮族自治区', '香港': '香港特别行政区', '澳门': '澳门特别行政区', '台湾': '台湾省',
}
_PROVINCE_ALIAS_SORTED = sorted(_PROVINCE_ALIAS.items(), key=lambda x: len(x[0]), reverse=True)

# 无省份前缀时，通过常见城市推断省份，避免“西安市雁塔区”被归为西安市自身。
_CITY_PROVINCE_MAP = {
    '北京': '北京市', '上海': '上海市', '天津': '天津市', '重庆': '重庆市',
    '石家庄': '河北省', '太原': '山西省', '呼和浩特': '内蒙古自治区', '沈阳': '辽宁省',
    '长春': '吉林省', '哈尔滨': '黑龙江省', '南京': '江苏省', '杭州': '浙江省',
    '合肥': '安徽省', '福州': '福建省', '南昌': '江西省', '济南': '山东省',
    '郑州': '河南省', '武汉': '湖北省', '长沙': '湖南省', '广州': '广东省',
    '南宁': '广西壮族自治区', '海口': '海南省', '成都': '四川省', '贵阳': '贵州省',
    '昆明': '云南省', '拉萨': '西藏自治区', '西安': '陕西省', '兰州': '甘肃省',
    '西宁': '青海省', '银川': '宁夏回族自治区', '乌鲁木齐': '新疆维吾尔自治区',
    '深圳': '广东省', '东莞': '广东省', '佛山': '广东省', '无锡': '江苏省',
    '苏州': '江苏省', '宁波': '浙江省', '温州': '浙江省', '厦门': '福建省',
    '青岛': '山东省', '大连': '辽宁省', '中山': '广东省', '常州': '江苏省',
    '嘉兴': '浙江省', '绍兴': '浙江省', '惠州': '广东省', '珠海': '广东省',
    '汕头': '广东省', '台州': '浙江省', '漳州': '福建省', '泉州': '福建省',
}


def _normalize_city(name):
    """把市名统一为带'市'后缀（直辖市等已带市的保持不变）。"""
    if not name:
        return name
    if name.endswith('市'):
        return name
    return name + '市'


def _extract_province_city(address):
    """从地址字符串中提取省和市。

    支持的格式示例：
      陕西省西安市雁塔区   -> 陕西省, 西安市
      陕西西安雁塔区       -> 陕西省, 西安市
      西安市雁塔区         -> 西安市, 西安市
      西安雁塔区           -> 西安市, 西安市
      北京市朝阳区         -> 北京市, 北京市
      广东省广州           -> 广东省, 广州市
    """
    if not address:
        return '未知', '未知'
    addr = address.strip()
    if not addr:
        return '未知', '未知'

    # 直辖市（带/不带'市'）
    for muni in ['北京市', '北京', '天津市', '天津', '上海市', '上海', '重庆市', '重庆']:
        if addr.startswith(muni):
            name = muni if muni.endswith('市') else muni + '市'
            return name, name

    # 港澳台
    for region in ['香港特别行政区', '香港', '澳门特别行政区', '澳门', '台湾省', '台湾']:
        if addr.startswith(region):
            if region.startswith('香港'):
                return '香港特别行政区', '香港特别行政区'
            if region.startswith('澳门'):
                return '澳门特别行政区', '澳门特别行政区'
            return '台湾省', '台湾省'

    # 先尝试匹配省全称（按长度降序，避免短名误匹配）
    matched_prefix = None      # 实际匹配到的地址前缀（用于切片）
    matched_province = None    # 标准化后的省名（用于返回）
    for prov in _PROVINCES_SORTED:
        if addr.startswith(prov):
            matched_prefix = prov
            matched_province = prov
            break

    # 省全称没匹配到，再尝试简称（如"陕西"->"陕西省"、"内蒙古"->"内蒙古自治区"）
    if not matched_province:
        for alias, full in _PROVINCE_ALIAS_SORTED:
            if addr.startswith(alias):
                matched_prefix = alias
                matched_province = full
                break

    if matched_province:
        rest = addr[len(matched_prefix):].strip()
        if rest:
            # 优先匹配完整常见城市名，避免只截取前两个字
            for city in _COMMON_CITIES_SORTED:
                if rest.startswith(city):
                    return matched_province, _normalize_city(city)
            # 带"市"的其他城市
            m = re.match(r'^(.{2,6}?市)', rest)
            if m:
                return matched_province, m.group(1)
            # 地级州、地区、盟等不带“市”的地级行政区
            m = re.match(r'^(.{2,6}?(?:自治州|地区|盟))', rest)
            if m:
                return matched_province, m.group(1)
            # 兜底：取前2-4字作为市名
            cand = rest[:4]
            for suffix in ['区', '县', '旗', '盟', '州', '市']:
                if cand.endswith(suffix) and len(cand) > 1:
                    cand = cand[:-len(suffix)]
                    break
            return matched_province, _normalize_city(cand) if cand else matched_province
        return matched_province, matched_province

    # 无省前缀：直接以市名开头（带"市"）
    m = re.match(r'^(.{2,6}?市)', addr)
    if m:
        city = m.group(1)
        province = _CITY_PROVINCE_MAP.get(city.rstrip('市'), city)
        return province, city

    # 无省前缀：直接以常见城市名开头（不带"市"）
    for city in _COMMON_CITIES_SORTED:
        if addr.startswith(city):
            normalized_city = _normalize_city(city)
            province = _CITY_PROVINCE_MAP.get(city, normalized_city)
            return province, normalized_city

    return '未知', '未知'


@kiwi_sales_bp.route('/kiwi-sales-region-report', methods=['GET'])
@login_required
def get_kiwi_sales_region_report():
    """当年按省、市统计订单数量，返回饼图数据与分级列表。"""
    db = get_db()
    cursor = db.cursor()

    year = request.args.get('year', '', type=str).strip()
    year_filter, year_params, year_err = _year_filter_arg()
    if year_err:
        return year_err

    # 查询当年所有订单的地址与数量
    cursor.execute(f'''
        SELECT address, quantity, order_date
        FROM kiwi_sales
        WHERE user_id = ? AND address IS NOT NULL AND address != '' {year_filter}
    ''', (g.user_id,) + tuple(year_params))
    rows = cursor.fetchall()

    # 按省聚合：{省: {quantity, order_count, cities: {市: {quantity, order_count}}}}
    province_stats = {}
    total_quantity = 0
    total_orders = 0

    for row in rows:
        province, city = _extract_province_city(row['address'])
        qty = row['quantity'] or 0
        if province not in province_stats:
            province_stats[province] = {
                'quantity': 0,
                'order_count': 0,
                'cities': {}
            }
        ps = province_stats[province]
        ps['quantity'] += qty
        ps['order_count'] += 1
        total_quantity += qty
        total_orders += 1

        if city not in ps['cities']:
            ps['cities'][city] = {'quantity': 0, 'order_count': 0}
        ps['cities'][city]['quantity'] += qty
        ps['cities'][city]['order_count'] += 1

    # 计算百分比并排序
    provinces_list = []
    for prov, data in province_stats.items():
        pct = round((data['quantity'] / total_quantity * 100) if total_quantity else 0, 2)
        provinces_list.append({
            'province': prov,
            'quantity': data['quantity'],
            'order_count': data['order_count'],
            'percentage': pct,
            'cities': [
                {
                    'city': c,
                    'quantity': d['quantity'],
                    'order_count': d['order_count'],
                    'percentage': round((d['quantity'] / data['quantity'] * 100) if data['quantity'] else 0, 2)
                }
                for c, d in sorted(data['cities'].items(), key=lambda x: -x[1]['quantity'])
            ]
        })
    provinces_list.sort(key=lambda x: -x['quantity'])

    # 饼图数据：遍历所有省份，每个省单独显示，不合并为“其他”
    pie_data = []
    for p in provinces_list:
        pie_data.append({
            'name': p['province'],
            'value': p['quantity'],
            'percentage': p['percentage']
        })

    return jsonify({
        'year': year or datetime.now().year,
        'total_quantity': total_quantity,
        'total_orders': total_orders,
        'provinces': provinces_list,
        'pie_data': pie_data
    })
