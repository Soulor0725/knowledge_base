"""猕猴桃销售路由模块"""
import io
import csv
import math
import logging
from datetime import datetime, timezone
from flask import request, jsonify, g, Response, stream_with_context
from routes import kiwi_sales_bp
from db import get_db
from utils import safe_get_json, safe_commit, clamp_pagination, validate_date, year_to_range, fetchall_dicts, sanitize_csv_field
from auth_utils import login_required

logger = logging.getLogger(__name__)

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 10000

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


def _validate_kiwi_sale_data(data):
    """Validate kiwi sale input. Returns (error_tuple_or_None, validated_fields_or_None)."""
    customer_name = data.get('customer_name', '').strip()
    if not customer_name:
        return (jsonify({'error': '客户名不能为空'}), 400), None
    if len(customer_name) > 50:
        return (jsonify({'error': '客户名不能超过50个字符'}), 400), None

    # 电话校验
    phone = data.get('phone', '').strip()
    if not phone:
        return (jsonify({'error': '电话号码不能为空'}), 400), None
    if not phone.isdigit() or len(phone) != 11:
        return (jsonify({'error': '请输入有效的11位手机号码'}), 400), None

    # 地址校验
    address = data.get('address', '').strip()
    if not address:
        return (jsonify({'error': '收货地址不能为空'}), 400), None
    if len(address) > 200:
        return (jsonify({'error': '地址不能超过200个字符'}), 400), None

    # 接单日期校验
    order_date = data.get('order_date')
    if not order_date:
        return (jsonify({'error': '接单日期不能为空'}), 400), None
    date_err = validate_date(order_date, '接单日期')
    if date_err:
        return date_err

    # 发货日期校验
    ship_date = data.get('ship_date', '')
    if ship_date and ship_date < order_date:
        return (jsonify({'error': '发货日期不能早于接单日期'}), 400), None

    # 运单号校验
    tracking_number = data.get('tracking_number', '').strip()
    if tracking_number and len(tracking_number) > 50:
        return (jsonify({'error': '运单号不能超过50个字符'}), 400), None

    # 备注校验
    remark = data.get('remark', '').strip()
    if remark and len(remark) > 50:
        return (jsonify({'error': '备注不能超过50个字符'}), 400), None

    # 数量校验
    quantity = data.get('quantity', 0)
    if not isinstance(quantity, int) or quantity < 0:
        return (jsonify({'error': '数量必须是正整数'}), 400), None

    # 支付金额校验
    payment_amount = data.get('payment_amount', 0.00)
    try:
        payment_amount = float(payment_amount)
        if not math.isfinite(payment_amount) or payment_amount < 0:
            return (jsonify({'error': '支付金额不能为负数'}), 400), None
        payment_amount = round(payment_amount, 2)
    except (ValueError, TypeError):
        return (jsonify({'error': '支付金额必须是数字'}), 400), None

    # 状态校验
    status = data.get('status', '未发货')
    if status not in ['已发货', '未发货']:
        return (jsonify({'error': '状态必须是已发货或未发货'}), 400), None

    # 销售人校验
    salesperson = data.get('salesperson', '').strip()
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
    customer = request.args.get('customer', '', type=str)
    phone = request.args.get('phone', '', type=str)
    year = request.args.get('year', '', type=str)
    status = request.args.get('status', '', type=str)
    tracking = request.args.get('tracking', '', type=str)
    salesperson = request.args.get('salesperson', '', type=str)
    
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
        if yr_start and yr_end:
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
    
    where_clause = 'WHERE ' + ' AND '.join(conditions)
    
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
    year = request.args.get('year', '', type=str)
    
    # 构建年份筛选条件
    year_filter = ''
    year_params = []
    if year:
        yr_start, yr_end = year_to_range(year)
        if yr_start and yr_end:
            year_filter = 'AND order_date >= ? AND order_date < ?'
            year_params = [yr_start, yr_end]
    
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

    # 按销售人分组统计数量、规格、总金额
    cursor.execute(f'''
        SELECT salesperson, remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount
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
            salesperson_stats[sp] = {'total_quantity': 0, 'total_amount': 0, 'specs': {}}
        salesperson_stats[sp]['total_quantity'] += qty
        salesperson_stats[sp]['total_amount'] += amt
        if remark not in salesperson_stats[sp]['specs']:
            salesperson_stats[sp]['specs'][remark] = {'quantity': 0, 'amount': 0}
        salesperson_stats[sp]['specs'][remark]['quantity'] += qty
        salesperson_stats[sp]['specs'][remark]['amount'] += amt

    # 序列化销售人统计
    salesperson_summary = {}
    for sp, data in salesperson_stats.items():
        salesperson_summary[sp] = {
            'total_quantity': data['total_quantity'],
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
    year = request.args.get('year', '', type=str)
    
    # 构建年份筛选条件
    year_filter = ''
    year_params = []
    if year:
        yr_start, yr_end = year_to_range(year)
        if yr_start and yr_end:
            year_filter = 'AND order_date >= ? AND order_date < ?'
            year_params = [yr_start, yr_end]
    
    # 按销售人分组统计数量、规格、总金额
    cursor.execute(f'''
        SELECT salesperson, remark, SUM(quantity) as total_quantity, SUM(payment_amount) as total_amount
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
            salesperson_stats[sp] = {'total_quantity': 0, 'total_amount': 0, 'specs': {}}
        salesperson_stats[sp]['total_quantity'] += qty
        salesperson_stats[sp]['total_amount'] += amt
        if remark not in salesperson_stats[sp]['specs']:
            salesperson_stats[sp]['specs'][remark] = {'quantity': 0, 'amount': 0}
        salesperson_stats[sp]['specs'][remark]['quantity'] += qty
        salesperson_stats[sp]['specs'][remark]['amount'] += amt

    # 序列化销售人统计
    salesperson_summary = {}
    for sp, data in salesperson_stats.items():
        salesperson_summary[sp] = {
            'total_quantity': data['total_quantity'],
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
            if not all(isinstance(i, int) for i in ids):
                return jsonify({'error': 'ids必须为整数列表'}), 400
            placeholders = ','.join(['?'] * len(ids))
            params = list(ids) + [g.user_id]
            cursor.execute(f'''SELECT id, customer_name, phone, address, order_date, status, tracking_number, remark, quantity, payment_amount, salesperson 
                              FROM kiwi_sales WHERE id IN ({placeholders}) AND user_id = ? ORDER BY created_at DESC''', params)
        else:
            customer = request.args.get('customer', '', type=str)
            phone = request.args.get('phone', '', type=str)
            year = request.args.get('year', '', type=str)
            status = request.args.get('status', '', type=str)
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
                if yr_start and yr_end:
                    conditions.append("order_date >= ? AND order_date < ?")
                    params.extend([yr_start, yr_end])
            if status:
                conditions.append('status = ?')
                params.append(status)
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
        if request.method == 'POST':
            safe_filename = f"kiwi_sales_selected_{date_str}.csv"
        else:
            suffix = ''
            if customer:
                suffix += f"_{customer}"
            if year:
                suffix += f"_{year}year"
            safe_filename = f"kiwi_sales{suffix}_{date_str}.csv"
        
        csv_bytes = output.getvalue().encode('gbk')
        response = Response(csv_bytes, mimetype='text/csv;charset=gbk')
        response.headers['Content-Disposition'] = f"attachment; filename=\"safe_filename\"; filename*=UTF-8''{safe_filename}"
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
    response = Response(output.getvalue().encode('gbk'), mimetype='text/csv;charset=gbk')
    response.headers['Content-Disposition'] = 'attachment; filename="kiwi_sales_import_template.csv"'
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
