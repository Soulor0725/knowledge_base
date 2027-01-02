"""通用工具函数模块"""
import sqlite3
import time
from datetime import datetime
from urllib.parse import quote
from flask import request, jsonify


def sanitize_csv_field(value):
    """清洗 CSV 字段，防止公式注入（含前导空白绕过）"""
    if value and isinstance(value, str):
        stripped = value.lstrip(' \t\r\n')
        if stripped and stripped[0] in ('=', '+', '-', '@', '\t', '\r', '\n'):
            return "'" + value
    return value


def verify_password(password, hashed):
    """安全校验密码哈希，畸形/损坏哈希一律视为校验失败。"""
    if not isinstance(password, str) or not isinstance(hashed, str) or not hashed:
        return False
    from passlib.hash import pbkdf2_sha256
    try:
        return pbkdf2_sha256.verify(password, hashed)
    except (ValueError, TypeError):
        return False


def safe_get_json():
    """安全解析请求JSON，返回 (data, error_tuple_or_None)"""
    try:
        data = request.get_json(silent=True)
        if data is None:
            if not request.data or request.data.strip() == b'':
                return {}, None
            return None, (jsonify({'error': '请求体必须是合法JSON'}), 400)
        if not isinstance(data, dict):
            return None, (jsonify({'error': '请求体必须是JSON对象'}), 400)
        return data, None
    except Exception:
        return None, (jsonify({'error': '请求体解析失败'}), 400)


def parse_text_field(data, key, label, default='', max_len=None, required=False, strip=True):
    """从 JSON 请求体安全读取文本字段，非字符串统一返回 400，避免 .strip() 崩溃。"""
    value = data.get(key, default)
    if value is None:
        value = ''
    if not isinstance(value, str):
        return None, (jsonify({'error': f'{label}格式不正确'}), 400)
    if strip:
        value = value.strip()
    if required and not value:
        return None, (jsonify({'error': f'{label}不能为空'}), 400)
    if max_len is not None and len(value) > max_len:
        return None, (jsonify({'error': f'{label}不能超过{max_len}个字符'}), 400)
    return value, None


def safe_commit(db, max_retries=2):
    """安全提交，失败时回滚并返回 (error_tuple_or_None)。暂时性锁冲突自动重试。"""
    for attempt in range(max_retries + 1):
        try:
            db.commit()
            return None
        except sqlite3.OperationalError as e:
            if "locked" in str(e) and attempt < max_retries:
                time.sleep(0.03 * (attempt + 1))
                continue
            try:
                db.rollback()
            except Exception:
                pass
            return (jsonify({'error': '数据库操作失败'}), 500)
        except sqlite3.Error:
            try:
                db.rollback()
            except Exception:
                pass
            return (jsonify({'error': '数据库操作失败'}), 500)
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
            return (jsonify({'error': '服务器内部错误'}), 500)


def validate_date(date_str, field='日期'):
    """验证 YYYY-MM-DD 格式"""
    if not date_str:
        return None
    try:
        parsed_date = datetime.strptime(date_str, '%Y-%m-%d')
        if parsed_date.strftime('%Y-%m-%d') != date_str:
            raise ValueError('日期格式不规范')
        return None
    except (ValueError, TypeError):
        return (jsonify({'error': f'{field}格式错误，请使用YYYY-MM-DD'}), 400)


def clamp_pagination(page, page_size):
    """安全化分页参数，每页条数限制为 5/10/15 三档"""
    CHOICES = (5, 10, 15)
    try:
        page = max(1, int(page))
    except (ValueError, TypeError):
        page = 1
    try:
        ps = int(page_size)
    except (ValueError, TypeError):
        ps = 5
    if ps in CHOICES:
        page_size = ps
    else:
        page_size = min(CHOICES, key=lambda c: abs(c - ps))
        if page_size < 1:
            page_size = 5
    return page, page_size


def month_to_range(month_str):
    """将 YYYY-MM 转换为日期范围（严格校验格式，避免 2026-1 等被误当成合法月份）"""
    if not isinstance(month_str, str):
        return None, None
    text = month_str.strip()
    if len(text) != 7 or text[4] != '-':
        return None, None
    year_part, month_part = text[:4], text[5:]
    if not (year_part.isdigit() and month_part.isdigit()):
        return None, None
    y, m = int(year_part), int(month_part)
    # 上限 9998，避免 9999-12 计算下月时溢出为 5 位年份
    if not (1 <= y <= 9998) or not (1 <= m <= 12):
        return None, None
    start = f'{y:04d}-{m:02d}-01'
    end = f'{y+1:04d}-01-01' if m == 12 else f'{y:04d}-{m+1:02d}-01'
    return start, end


def year_to_range(year_str):
    """将 YYYY 转换为日期范围（严格 4 位年份）"""
    if not isinstance(year_str, str):
        return None, None
    text = year_str.strip()
    if len(text) != 4 or not text.isdigit():
        return None, None
    y = int(text)
    if not (1 <= y <= 9998):
        return None, None
    return f'{y:04d}-01-01', f'{y+1:04d}-01-01'


def encode_gbk(text):
    """GBK 导出编码：无法编码的字符（如 emoji）用 ? 替换，避免导出中途崩溃。"""
    return (text or '').encode('gbk', errors='replace')


def attachment_content_disposition(filename, fallback='download.csv'):
    """生成安全的附件下载头：ASCII 回退名 + RFC 5987 UTF-8 文件名。"""
    safe_fallback = ''.join(ch for ch in (fallback or 'download.csv')
                            if ch.isascii() and ch not in '"\\\r\n') or 'download.csv'
    cleaned = ''.join(ch for ch in str(filename or '') if ch not in '\r\n"\\')
    encoded = quote(cleaned, safe='')
    return f"attachment; filename=\"{safe_fallback}\"; filename*=UTF-8''{encoded}"


def fetchall_dicts(cursor):
    """将 cursor 结果转为字典列表"""
    cols = [d[0] for d in cursor.description] if cursor.description else []
    return [dict(zip(cols, row)) for row in cursor.fetchall()]
