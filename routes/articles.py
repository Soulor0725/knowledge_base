"""文章路由模块"""
import re
import os
import io
import csv
import uuid
import sqlite3
import logging
from datetime import datetime
from werkzeug.utils import secure_filename
from flask import request, jsonify, g, Response
from routes import articles_bp
from config import ALLOWED_EXTENSIONS, ALLOWED_MIME_TYPES, UPLOAD_FOLDER
from db import get_db
from utils import (safe_get_json, safe_commit, clamp_pagination, sanitize_csv_field,
                   parse_text_field, encode_gbk, attachment_content_disposition)
from auth_utils import login_required
from cache import (get_cached, set_cached, invalidate_stats, invalidate_tags,
                   _stats_cache, _stats_cache_time, _tags_cache, _tags_cache_time,
                   CACHE_EXPIRED)

logger = logging.getLogger(__name__)

_COLOR_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')


def _parse_flag(value, label):
    if value is None or value == '':
        return 0, None
    if isinstance(value, bool):
        return int(value), None
    if isinstance(value, int) and value in (0, 1):
        return value, None
    if isinstance(value, str) and value.strip().lower() in ('0', '1', 'true', 'false'):
        return (1 if value.strip().lower() in ('1', 'true') else 0), None
    return None, (jsonify({'error': f'{label}取值不合法'}), 400)


def _ensure_unclassified_category(cursor, color='#64748b'):
    """确保「未分类」分类存在，供默认分类/删除分类回退使用。"""
    cursor.execute(
        "SELECT 1 FROM categories WHERE (user_id = ? OR user_id = 0) AND name = '未分类' LIMIT 1",
        (g.user_id,))
    if cursor.fetchone():
        return
    cursor.execute(
        "INSERT OR IGNORE INTO categories (name, color, user_id) VALUES ('未分类', ?, 0)",
        (color,))


def _parse_summary_year(label='年份'):
    raw = request.args.get('year')
    if raw is None or not str(raw).strip():
        return datetime.now().year, None
    text = str(raw).strip()
    if not text.isdigit():
        return None, (jsonify({'error': f'{label}参数不合法'}), 400)
    year = int(text)
    if not (2000 <= year <= 2100):
        return None, (jsonify({'error': f'{label}参数不合法'}), 400)
    return year, None


@articles_bp.route('/articles', methods=['GET'])
@login_required
def get_articles():
    db = get_db()
    cursor = db.cursor()
    category = request.args.get('category')
    tag = request.args.get('tag')
    search = request.args.get('search')
    favorite = request.args.get('favorite')
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 5, type=int))

    base_query = 'SELECT id, title, category, tags, created_at, updated_at, views, is_favorite, is_draft FROM articles WHERE user_id = ?'
    count_query = 'SELECT COUNT(*) FROM articles WHERE user_id = ?'
    params = [g.user_id]

    if category:
        base_query += ' AND category = ?'
        count_query += ' AND category = ?'
        params.append(category)
    if tag:
        base_query += ' AND tags LIKE ?'
        count_query += ' AND tags LIKE ?'
        params.append(f'%{tag}%')
    if search:
        base_query += ' AND (title LIKE ? OR content LIKE ?)'
        count_query += ' AND (title LIKE ? OR content LIKE ?)'
        params.extend([f'%{search}%', f'%{search}%'])
    if favorite == 'true':
        base_query += ' AND is_favorite = 1'
        count_query += ' AND is_favorite = 1'

    cursor.execute(count_query, params)
    total = cursor.fetchone()[0]

    offset = (page - 1) * page_size
    base_query += ' ORDER BY updated_at DESC LIMIT ? OFFSET ?'
    params.extend([page_size, offset])

    cursor.execute(base_query, params)
    articles = [dict(row) for row in cursor.fetchall()]

    return jsonify({
        'articles': articles,
        'total': total,
        'page': page,
        'page_size': page_size
    })


@articles_bp.route('/articles/batch-delete', methods=['POST'])
@login_required
def batch_delete_articles():
    data, err = safe_get_json()
    if err:
        return err
    ids = data.get('ids', [])
    if not ids or not isinstance(ids, list):
        return jsonify({'error': '请提供要删除的文章ID列表'}), 400
    if len(ids) > 100:
        return jsonify({'error': '单次删除不能超过100篇文章'}), 400
    db = get_db()
    cursor = db.cursor()
    if not all(isinstance(i, int) for i in ids):
        return jsonify({'error': 'ID列表必须全部为整数'}), 400
    placeholders = ','.join(['?'] * len(ids))
    cursor.execute(f'DELETE FROM articles WHERE id IN ({placeholders}) AND user_id=?', ids + [g.user_id])
    deleted = cursor.rowcount
    err = safe_commit(db)
    if err:
        return err
    invalidate_tags(g.user_id)
    invalidate_stats(g.user_id)
    return jsonify({'message': f'成功删除 {deleted} 条记录', 'deleted': deleted})


@articles_bp.route('/articles/navigate', methods=['GET'])
@login_required
def get_navigate_article():
    current_id = request.args.get('current_id', type=int)
    direction = request.args.get('direction', 'next')
    
    if not current_id:
        return jsonify({'error': '缺少参数'}), 400
    
    user_id = g.user_id
    
    try:
        db = get_db()
        cursor = db.cursor()
        
        if direction == 'prev':
            query = 'SELECT id, title, category, tags, created_at, updated_at, views, is_favorite, is_draft FROM articles WHERE id < ? AND user_id = ? ORDER BY id DESC LIMIT 1'
        else:
            query = 'SELECT id, title, category, tags, created_at, updated_at, views, is_favorite, is_draft FROM articles WHERE id > ? AND user_id = ? ORDER BY id ASC LIMIT 1'
        
        cursor.execute(query, (current_id, user_id))
        article = cursor.fetchone()
        
        if article:
            article_dict = dict(article)
            article_dict['is_top'] = 0
            return jsonify({'article': article_dict})
        else:
            return jsonify({'error': '没有更多文章'}), 404
    except Exception as e:
        return jsonify({'error': '获取导航文章失败'}), 500


@articles_bp.route('/articles/<int:article_id>', methods=['GET'])
@login_required
def get_article(article_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT * FROM articles WHERE id = ? AND user_id = ?', (article_id, g.user_id))
    article = cursor.fetchone()
    if article:
        try:
            db.execute('UPDATE articles SET views = views + 1 WHERE id = ?', (article_id,))
            safe_commit(db)
        except Exception as e:
            logger.warning('views increment failed: %s', e)
        return jsonify(dict(article))
    return jsonify({'error': '文章不存在'}), 404


@articles_bp.route('/articles', methods=['POST'])
@login_required
def create_article():
    data, err = safe_get_json()
    if err:
        return err
    title = data.get('title')
    content = data.get('content')
    if title is None:
        title = ''
    if content is None:
        content = ''
    if not isinstance(title, str) or not isinstance(content, str):
        return jsonify({'error': '标题或内容格式不正确'}), 400
    category = data.get('category', '未分类')
    if category is None:
        category = '未分类'
    if not isinstance(category, str):
        return jsonify({'error': '分类格式不正确'}), 400
    category = category.strip() or '未分类'
    if len(category) > 50:
        return jsonify({'error': '分类名称不能超过50个字符'}), 400
    tags = data.get('tags', '')
    if tags is None:
        tags = ''
    if not isinstance(tags, str):
        return jsonify({'error': '标签格式不正确'}), 400
    is_draft, flag_err = _parse_flag(data.get('is_draft', 0), '草稿标识')
    if flag_err:
        return flag_err

    if not is_draft:
        if not title:
            return jsonify({'error': '标题不能为空'}), 400
        if not content:
            return jsonify({'error': '内容不能为空'}), 400
    if title and len(title) > 200:
        return jsonify({'error': '标题不能超过200个字符'}), 400
    if content and len(content) > 65535:
        return jsonify({'error': '内容不能超过65535个字符'}), 400
    if tags and len(tags) > 500:
        return jsonify({'error': '标签不能超过500个字符'}), 400

    # 校验分类是否存在于用户分类列表中
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT name FROM categories WHERE (user_id = ? OR user_id = 0) AND name = ?', (g.user_id, category))
    if not cursor.fetchone():
        if category == '未分类':
            _ensure_unclassified_category(cursor)
        else:
            return jsonify({'error': f'分类不存在: {category}'}), 400
    cursor.execute('INSERT INTO articles (title, content, category, tags, is_draft, user_id) VALUES (?, ?, ?, ?, ?, ?)',
                  (title, content, category, tags, is_draft, g.user_id))
    article_id = cursor.lastrowid
    err = safe_commit(db)
    if err:
        return err
    invalidate_tags(g.user_id)
    invalidate_stats(g.user_id)
    return jsonify({'id': article_id, 'message': '创建成功'}), 201


@articles_bp.route('/articles/<int:article_id>', methods=['PUT'])
@login_required
def update_article(article_id):
    data, err = safe_get_json()
    if err:
        return err
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT id FROM articles WHERE id = ? AND user_id = ?', (article_id, g.user_id))
    if not cursor.fetchone():
        return jsonify({'error': '文章不存在'}), 404

    if 'title' in data:
        title, field_err = parse_text_field(data, 'title', '标题', max_len=200, strip=False)
        if field_err:
            return field_err
    if 'content' in data:
        content, field_err = parse_text_field(data, 'content', '内容', max_len=65535, strip=False)
        if field_err:
            return field_err
    if 'tags' in data:
        tags, field_err = parse_text_field(data, 'tags', '标签', max_len=500, strip=False)
        if field_err:
            return field_err
    if 'category' in data:
        category, field_err = parse_text_field(data, 'category', '分类', max_len=50)
        if field_err:
            return field_err
        category = category or '未分类'
        cursor.execute('SELECT name FROM categories WHERE (user_id = ? OR user_id = 0) AND name = ?',
                       (g.user_id, category))
        if not cursor.fetchone():
            if category == '未分类':
                _ensure_unclassified_category(cursor)
            else:
                return jsonify({'error': f'分类不存在: {category}'}), 400

    updates = []
    params = []
    if 'title' in data:
        updates.append('title = ?')
        params.append(title)
    if 'content' in data:
        updates.append('content = ?')
        params.append(content)
    if 'category' in data:
        updates.append('category = ?')
        params.append(category)
    if 'tags' in data:
        updates.append('tags = ?')
        params.append(tags)
    if 'is_favorite' in data:
        is_favorite, flag_err = _parse_flag(data['is_favorite'], '收藏标识')
        if flag_err:
            return flag_err
        updates.append('is_favorite = ?')
        params.append(is_favorite)
    if 'is_draft' in data:
        is_draft, flag_err = _parse_flag(data['is_draft'], '草稿标识')
        if flag_err:
            return flag_err
        updates.append('is_draft = ?')
        params.append(is_draft)

    updates.append('updated_at = CURRENT_TIMESTAMP')
    params.append(article_id)
    params.append(g.user_id)

    cursor.execute(f"UPDATE articles SET {', '.join(updates)} WHERE id = ? AND user_id = ?", params)
    err = safe_commit(db)
    if err:
        return err
    invalidate_tags(g.user_id)
    invalidate_stats(g.user_id)
    return jsonify({'message': '更新成功'})


@articles_bp.route('/articles/<int:article_id>', methods=['DELETE'])
@login_required
def delete_article(article_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM articles WHERE id = ? AND user_id = ?', (article_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '文章不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    invalidate_tags(g.user_id)
    invalidate_stats(g.user_id)
    return jsonify({'message': '删除成功'})


@articles_bp.route('/articles/<int:article_id>/favorite', methods=['POST'])
@login_required
def toggle_favorite(article_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('UPDATE articles SET is_favorite = NOT is_favorite WHERE id = ? AND user_id = ? RETURNING is_favorite', (article_id, g.user_id))
    row = cursor.fetchone()
    if row is None:
        return jsonify({'error': '文章不存在'}), 404
    is_favorite = row[0]
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'is_favorite': bool(is_favorite)})


@articles_bp.route('/categories', methods=['GET'])
@login_required
def get_categories():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        SELECT c.*, COUNT(a.id) as article_count
        FROM categories c
        LEFT JOIN articles a ON c.name = a.category AND a.user_id = ?
        WHERE c.user_id = ? OR c.user_id = 0
        GROUP BY c.id
        ORDER BY c.created_at
    ''', (g.user_id, g.user_id))
    categories_by_name = {}
    category_order = []
    for row in cursor.fetchall():
        category = dict(row)
        name = category['name']
        if name not in categories_by_name:
            categories_by_name[name] = category
            category_order.append(name)
        elif category['user_id'] == g.user_id:
            categories_by_name[name] = category

    categories = [categories_by_name[name] for name in category_order]
    return jsonify(categories)


@articles_bp.route('/categories', methods=['POST'])
@login_required
def create_category():
    data, err = safe_get_json()
    if err:
        return err
    name, field_err = parse_text_field(data, 'name', '分类名称', max_len=50, required=True)
    if field_err:
        return field_err
    color = data.get('color', '#667eea')
    if color is None or (isinstance(color, str) and not color.strip()):
        color = '#667eea'
    if not isinstance(color, str) or not _COLOR_RE.fullmatch(color.strip()):
        return jsonify({'error': '分类颜色格式不正确'}), 400
    color = color.strip()
    if re.search(r'[<>"\'&]', name):
        return jsonify({'error': '分类名称不能包含特殊字符'}), 400
    db = get_db()
    cursor = db.cursor()
    try:
        cursor.execute('INSERT INTO categories (name, color, user_id) VALUES (?, ?, ?)', (name, color, g.user_id))
        category_id = cursor.lastrowid
        err = safe_commit(db)
        if err:
            return err
        return jsonify({'id': category_id, 'message': '创建成功'}), 201
    except sqlite3.IntegrityError:
        return jsonify({'error': '分类已存在'}), 400


@articles_bp.route('/categories/<int:category_id>', methods=['DELETE'])
@login_required
def delete_category(category_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT name FROM categories WHERE id = ? AND user_id = ?', (category_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '分类不存在'}), 404
    cat_name = row['name']
    try:
        cursor.execute('DELETE FROM categories WHERE id = ? AND user_id = ?', (category_id, g.user_id))
        cursor.execute("UPDATE articles SET category = '未分类' WHERE category = ? AND user_id = ?", (cat_name, g.user_id))
        _ensure_unclassified_category(cursor)
        err = safe_commit(db)
        if err:
            return err
        return jsonify({'message': '删除成功'})
    except Exception as e:
        logger.warning('delete_category failed: %s', e)
        db.rollback()
        return jsonify({'error': '删除失败'}), 500


@articles_bp.route('/stats', methods=['GET'])
@login_required
def get_stats():
    cache_key = g.user_id
    cached = get_cached(_stats_cache, _stats_cache_time, cache_key)
    if cached is not CACHE_EXPIRED and cached is not None:
        return jsonify(cached)

    cursor = get_db().execute('''
        SELECT
            COUNT(*) AS total_articles,
            COALESCE(SUM(CASE WHEN is_favorite = 1 THEN 1 ELSE 0 END), 0) AS favorites,
            COALESCE(SUM(views), 0) AS total_views,
            COUNT(DISTINCT category) AS categories_used
        FROM articles WHERE user_id = ?
    ''', (g.user_id,))
    row = cursor.fetchone()
    result = {
        'total_articles': row['total_articles'],
        'favorites': row['favorites'],
        'total_views': row['total_views'],
        'categories_used': row['categories_used']
    }
    set_cached(_stats_cache, _stats_cache_time, cache_key, result)
    return jsonify(result)


@articles_bp.route('/tags', methods=['GET'])
@login_required
def get_all_tags():
    cache_key = g.user_id
    cached = get_cached(_tags_cache, _tags_cache_time, cache_key)
    if cached is not CACHE_EXPIRED and cached is not None:
        return jsonify(cached)

    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT tags FROM articles WHERE tags != "" AND user_id = ?', (g.user_id,))
    tag_counts = {}
    for row in cursor.fetchall():
        for tag in row[0].split(','):
            tag = tag.strip()
            if tag:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
    sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)
    result = [{'name': tag, 'count': count} for tag, count in sorted_tags]
    set_cached(_tags_cache, _tags_cache_time, cache_key, result)
    return jsonify(result)


@articles_bp.route('/upload', methods=['POST'])
@login_required
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': '没有文件上传'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': '没有选择文件'}), 400
    if not (file and '.' in file.filename and file.filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS):
        return jsonify({'error': '不支持的文件类型'}), 400
    ext = file.filename.rsplit('.', 1)[1].lower()
    mime = (file.content_type or '').split(';')[0].strip().lower()
    if mime not in ALLOWED_MIME_TYPES:
        return jsonify({'error': '文件内容类型不合法'}), 400
    file.seek(0, os.SEEK_END)
    if file.tell() == 0:
        return jsonify({'error': '文件内容为空'}), 400
    file.seek(0)
    header = file.read(12)
    file.seek(0)
    if header.startswith((b'\x89PNG', b'\xff\xd8\xff', b'GIF8')):
        pass
    elif header[:4] == b'RIFF' and header[8:12] == b'WEBP':
        pass
    else:
        return jsonify({'error': '文件类型校验失败'}), 400
    base_name = file.filename.rsplit('.', 1)[0]
    safe_stem = (secure_filename(base_name) or 'image')[:40]
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    # 中文文件名经 secure_filename 后可能为空/丢失扩展名，这里显式保留扩展名并加入随机后缀防冲突
    filename = f"{timestamp}_{uuid.uuid4().hex[:8]}_{safe_stem}.{ext}"
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    file.save(filepath)
    url = f"/static/uploads/{filename}"
    return jsonify({'url': url, 'filename': filename})


# ── 工作日报：按月统计本月所做事项 ──

def _parse_daily_items(content):
    """把一篇日报内容拆成 [(分组, 事项)]，识别数字/短横线编号行。

    日报内容为自由文本，常见格式：
        1 事项A
        2 事项B
    或
        项目标题：
        1 事项A
    """
    items = []
    group = ''
    for raw_line in (content or '').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # 数字编号：1 xxx / 1. xxx / 1、xxx / 1）xxx
        m = re.match(r'^(\d{1,3})\s*[.、．,，)）]?\s*(\S.*)$', line)
        if m:
            items.append({'group': group, 'text': m.group(2).strip()})
            continue
        # 短横线/星号/圆点编号
        m = re.match(r'^[-*•·]\s+(.+)$', line)
        if m:
            items.append({'group': group, 'text': m.group(1).strip()})
            continue
        # 非编号行：以冒号结尾视为分组标题，否则视为一个独立事项（兼容无编号的纯文本日报）
        if line.endswith((':', '：')):
            group = line.rstrip('：:').strip()
        else:
            items.append({'group': group, 'text': line})
    return items


def _extract_daily_date(title, created_at):
    """从日报标题解析日期（标题形如 2026-12-16 / 2026-12-1），失败则回退 created_at。"""
    m = re.search(r'(\d{4})-(\d{1,2})-(\d{1,2})', title or '')
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return (created_at or '')[:10]


def _collect_monthly_daily(year, month):
    """按年月收集工作日报，返回按日期倒序的 [{date, title, items}]。"""
    start = f'{year:04d}-{month:02d}-01'
    end = f'{year + 1:04d}-01-01' if month == 12 else f'{year:04d}-{month + 1:02d}-01'

    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        SELECT id, title, content, created_at
        FROM articles
        WHERE user_id = ? AND category = '工作日报' AND is_draft = 0
    ''', (g.user_id,))

    daily = []
    for row in cursor.fetchall():
        d = _extract_daily_date(row['title'], row['created_at'])
        if not (start <= d < end):
            continue
        daily.append({
            'date': d,
            'title': row['title'],
            'items': _parse_daily_items(row['content']),
        })
    daily.sort(key=lambda x: x['date'], reverse=True)
    return daily


def _parse_summary_args():
    """解析并校验 year/month 查询参数，返回 (year, month) 或 (None, 错误响应)。"""
    now = datetime.now()
    year, err = _parse_summary_year()
    if err:
        return None, err
    raw_month = request.args.get('month')
    if raw_month is None or not str(raw_month).strip():
        month = now.month
    else:
        text = str(raw_month).strip()
        if not text.isdigit() or not (1 <= int(text) <= 12):
            return None, (jsonify({'error': '年月参数不合法'}), 400)
        month = int(text)
    return (year, month), None


@articles_bp.route('/articles/monthly-summary', methods=['GET'])
@login_required
def monthly_summary():
    """按月汇总工作日报所做事项。"""
    parsed, err = _parse_summary_args()
    if err:
        return err
    year, month = parsed
    daily = _collect_monthly_daily(year, month)

    return jsonify({
        'year': year,
        'month': month,
        'days': len(daily),
        'total_items': sum(len(d['items']) for d in daily),
        'daily': daily,
    })


@articles_bp.route('/articles/monthly-summary/export', methods=['GET'])
@login_required
def export_monthly_summary():
    """按月导出工作日报所做事项为 CSV。"""
    parsed, err = _parse_summary_args()
    if err:
        return err
    year, month = parsed
    daily = _collect_monthly_daily(year, month)

    if not daily:
        return jsonify({'error': '没有数据可导出'}), 404

    try:
        output = io.StringIO()
        writer = csv.writer(output, lineterminator='\n')
        writer.writerow(['序号', '日期', '分组', '事项'])
        idx = 0
        for d in daily:
            for it in d['items']:
                idx += 1
                writer.writerow([
                    idx,
                    sanitize_csv_field(d['date']),
                    sanitize_csv_field(it['group'] or ''),
                    sanitize_csv_field(it['text'] or ''),
                ])

        safe_filename = f"monthly_summary_{year}{month:02d}.csv"
        csv_bytes = encode_gbk(output.getvalue())
        response = Response(csv_bytes, mimetype='text/csv;charset=gbk')
        response.headers['Content-Disposition'] = attachment_content_disposition(
            safe_filename, fallback=safe_filename)
        return response
    except Exception as e:
        logger.warning('export_monthly_summary failed: %s', e)
        return jsonify({'error': '导出月度事项统计失败'}), 500


@articles_bp.route('/articles/yearly-summary', methods=['GET'])
@login_required
def yearly_summary():
    """按年汇总工作日报所做事项。"""
    year, err = _parse_summary_year()
    if err:
        return err

    months = []
    all_daily = []
    for month in range(1, 13):
        daily = _collect_monthly_daily(year, month)
        total_items = sum(len(d['items']) for d in daily)
        months.append({
            'month': month,
            'days': len(daily),
            'total_items': total_items,
        })
        all_daily.extend(daily)

    all_daily.sort(key=lambda x: x['date'], reverse=True)
    return jsonify({
        'year': year,
        'days': len(all_daily),
        'total_items': sum(len(d['items']) for d in all_daily),
        'months': months,
        'daily': all_daily,
    })


@articles_bp.route('/articles/yearly-summary/export', methods=['GET'])
@login_required
def export_yearly_summary():
    """按年导出工作日报所做事项为 GBK CSV。"""
    year, err = _parse_summary_year()
    if err:
        return err

    daily = []
    for month in range(1, 13):
        daily.extend(_collect_monthly_daily(year, month))
    daily.sort(key=lambda x: x['date'], reverse=True)

    if not daily:
        return jsonify({'error': '没有数据可导出'}), 404

    try:
        output = io.StringIO()
        writer = csv.writer(output, lineterminator='\n')
        writer.writerow(['序号', '日期', '分组', '事项'])
        idx = 0
        for d in daily:
            for it in d['items']:
                idx += 1
                writer.writerow([
                    idx,
                    sanitize_csv_field(d['date']),
                    sanitize_csv_field(it['group'] or ''),
                    sanitize_csv_field(it['text'] or ''),
                ])

        safe_filename = f'yearly_summary_{year}.csv'
        csv_bytes = encode_gbk(output.getvalue())
        response = Response(csv_bytes, mimetype='text/csv;charset=gbk')
        response.headers['Content-Disposition'] = attachment_content_disposition(
            safe_filename, fallback=safe_filename)
        return response
    except Exception as e:
        logger.warning('export_yearly_summary failed: %s', e)
        return jsonify({'error': '导出年度事项统计失败'}), 500
