"""待办事项路由模块"""
from datetime import date, datetime, timezone
from flask import request, jsonify, g
from routes import todos_bp
from config import (TODO_PRIORITIES, TODO_STATUSES,
                    TODO_TITLE_MAX_LENGTH, TODO_DESCRIPTION_MAX_LENGTH)
from db import get_db
from utils import safe_get_json, safe_commit, clamp_pagination, validate_date, parse_text_field
from auth_utils import login_required

_TODO_FIELDS = (
    't.id, t.title, t.description, t.priority, t.status, t.due_date, '
    't.completed_at, t.created_at, t.updated_at, t.project_id, '
    't.project_stage_key, p.name AS project_name, ps.stage_name AS project_stage_name'
)
_TODO_FROM = (
    'FROM todos t '
    'LEFT JOIN projects p ON p.id = t.project_id AND p.user_id = t.user_id '
    'LEFT JOIN project_stages ps ON ps.project_id = t.project_id '
    'AND ps.user_id = t.user_id AND ps.stage_key = t.project_stage_key'
)


def _err(message):
    return jsonify({'error': message}), 400


def _now_text():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _serialize_todo(row, today=None):
    item = dict(row)
    item.pop('user_id', None)
    today = today or date.today().isoformat()
    due = item.get('due_date') or None
    item['due_date'] = due
    item['is_overdue'] = bool(item.get('status') == 'pending' and due and due < today)
    return item


def _parse_priority(value, default='medium'):
    if value is None or value == '':
        return default, None
    if not isinstance(value, str):
        return None, _err('优先级不合法')
    text = value.strip().lower()
    if text not in TODO_PRIORITIES:
        return None, _err('优先级不合法，可选 low/medium/high')
    return text, None


def _parse_status(value, default='pending'):
    if value is None or value == '':
        return default, None
    if not isinstance(value, str):
        return None, _err('状态不合法')
    text = value.strip().lower()
    if text not in TODO_STATUSES:
        return None, _err('状态不合法，可选 pending/completed')
    return text, None


def _parse_due_date(value):
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, _err('截止日期格式错误，请使用YYYY-MM-DD')
    text = value.strip()
    if not text:
        return None, None
    err = validate_date(text, '截止日期')
    if err:
        return None, err
    return text, None


def _parse_project_link(cursor, user_id, project_id_value, stage_key_value):
    project_id = None
    if project_id_value not in (None, ''):
        if (isinstance(project_id_value, bool) or not isinstance(project_id_value, int)
                or project_id_value < 1):
            return None, None, _err('关联项目不合法')
        project_id = project_id_value
        cursor.execute(
            'SELECT 1 FROM projects WHERE id = ? AND user_id = ?',
            (project_id, user_id))
        if not cursor.fetchone():
            return None, None, _err('关联项目不存在')

    if stage_key_value is None:
        stage_key = None
    elif not isinstance(stage_key_value, str):
        return None, None, _err('关联阶段不合法')
    else:
        stage_key = stage_key_value.strip() or None

    if stage_key:
        if project_id is None:
            return None, None, _err('选择关联阶段前，请先选择项目')
        cursor.execute(
            'SELECT 1 FROM project_stages '
            'WHERE user_id = ? AND project_id = ? AND stage_key = ?',
            (user_id, project_id, stage_key))
        if not cursor.fetchone():
            return None, None, _err('关联阶段不属于该项目')
    return project_id, stage_key, None


def _todo_stats(cursor, user_id, today):
    cursor.execute(
        "SELECT "
        "COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending, "
        "COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0) AS completed, "
        "COALESCE(SUM(CASE WHEN status = 'pending' AND due_date IS NOT NULL "
        "AND due_date != '' AND due_date < ? THEN 1 ELSE 0 END), 0) AS overdue, "
        "COALESCE(SUM(CASE WHEN status = 'pending' AND due_date = ? THEN 1 ELSE 0 END), 0) AS due_today "
        "FROM todos WHERE user_id = ?",
        (today, today, user_id))
    row = cursor.fetchone()
    return {
        'total': int(row['total'] or 0),
        'pending': int(row['pending'] or 0),
        'completed': int(row['completed'] or 0),
        'overdue': int(row['overdue'] or 0),
        'due_today': int(row['due_today'] or 0),
    }


@todos_bp.route('/todos', methods=['GET'])
@login_required
def list_todos():
    page, page_size = clamp_pagination(
        request.args.get('page', 1, type=int),
        request.args.get('page_size', 15, type=int))

    status = (request.args.get('status') or '').strip().lower()
    if status in ('', 'all'):
        status_value = None
    elif status in TODO_STATUSES:
        status_value = status
    else:
        return _err('状态参数不合法')

    priority = (request.args.get('priority') or '').strip().lower()
    if priority in ('', 'all'):
        priority_value = None
    elif priority in TODO_PRIORITIES:
        priority_value = priority
    else:
        return _err('优先级参数不合法')

    q = (request.args.get('q') or '').strip()[:100]

    conditions = ['t.user_id = ?']
    params = [g.user_id]
    if status_value:
        conditions.append('t.status = ?')
        params.append(status_value)
    if priority_value:
        conditions.append('t.priority = ?')
        params.append(priority_value)
    if q:
        escaped = q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        like = f'%{escaped}%'
        conditions.append("(t.title LIKE ? ESCAPE '\\' OR t.description LIKE ? ESCAPE '\\')")
        params.extend([like, like])
    where_clause = ' AND '.join(conditions)

    db = get_db()
    cursor = db.cursor()
    cursor.execute(f'SELECT COUNT(*) FROM todos t WHERE {where_clause}', params)
    total = cursor.fetchone()[0]
    offset = (page - 1) * page_size
    cursor.execute(
        f"SELECT {_TODO_FIELDS} {_TODO_FROM} WHERE {where_clause} "
        "ORDER BY CASE WHEN t.status = 'pending' THEN 0 ELSE 1 END, "
        "CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, "
        "CASE WHEN t.due_date IS NULL OR t.due_date = '' THEN 1 ELSE 0 END, "
        "t.due_date ASC, t.id DESC LIMIT ? OFFSET ?",
        params + [page_size, offset])
    today = date.today().isoformat()
    items = [_serialize_todo(row, today) for row in cursor.fetchall()]
    stats = _todo_stats(cursor, g.user_id, today)
    return jsonify({
        'items': items,
        'total': total,
        'page': page,
        'page_size': page_size,
        'stats': stats,
    })


@todos_bp.route('/todos/<int:todo_id>', methods=['GET'])
@login_required
def get_todo(todo_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        f'SELECT {_TODO_FIELDS} {_TODO_FROM} WHERE t.id = ? AND t.user_id = ?',
        (todo_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '待办不存在'}), 404
    return jsonify(_serialize_todo(row))


@todos_bp.route('/todos', methods=['POST'])
@login_required
def create_todo():
    data, err = safe_get_json()
    if err:
        return err
    title, err = parse_text_field(data, 'title', '标题',
                                  max_len=TODO_TITLE_MAX_LENGTH, required=True)
    if err:
        return err
    description, err = parse_text_field(data, 'description', '描述',
                                        max_len=TODO_DESCRIPTION_MAX_LENGTH)
    if err:
        return err
    priority, err = _parse_priority(data.get('priority'), 'medium')
    if err:
        return err
    status, err = _parse_status(data.get('status'), 'pending')
    if err:
        return err
    due_date, err = _parse_due_date(data.get('due_date'))
    if err:
        return err
    completed_at = _now_text() if status == 'completed' else None

    db = get_db()
    cursor = db.cursor()
    project_id, project_stage_key, err = _parse_project_link(
        cursor, g.user_id, data.get('project_id'), data.get('project_stage_key'))
    if err:
        return err
    cursor.execute(
        'INSERT INTO todos (user_id, title, description, priority, status, '
        'due_date, completed_at, project_id, project_stage_key) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (g.user_id, title, description, priority, status, due_date,
         completed_at, project_id, project_stage_key))
    new_id = cursor.lastrowid
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '添加成功', 'id': new_id, 'status': status}), 201


@todos_bp.route('/todos/<int:todo_id>', methods=['PUT'])
@login_required
def update_todo(todo_id):
    data, err = safe_get_json()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'SELECT title, description, priority, status, due_date, completed_at, '
        'project_id, project_stage_key '
        'FROM todos WHERE id = ? AND user_id = ?',
        (todo_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '待办不存在'}), 404

    title = row['title']
    description = row['description'] or ''
    priority = row['priority'] or 'medium'
    status = row['status'] or 'pending'
    due_date = row['due_date']
    completed_at = row['completed_at']

    if 'title' in data:
        title, err = parse_text_field(data, 'title', '标题',
                                      max_len=TODO_TITLE_MAX_LENGTH, required=True)
        if err:
            return err
    if 'description' in data:
        description, err = parse_text_field(data, 'description', '描述',
                                            max_len=TODO_DESCRIPTION_MAX_LENGTH)
        if err:
            return err
    if 'priority' in data:
        priority, err = _parse_priority(data.get('priority'), priority)
        if err:
            return err
    if 'status' in data:
        status, err = _parse_status(data.get('status'), status)
        if err:
            return err
    if 'due_date' in data:
        due_date, err = _parse_due_date(data.get('due_date'))
        if err:
            return err

    project_id_value = data.get('project_id', row['project_id'])
    project_stage_key_value = data.get('project_stage_key', row['project_stage_key'])
    if ('project_id' in data and 'project_stage_key' not in data
            and (data.get('project_id') is None or data.get('project_id') == '')):
        project_stage_key_value = None
    project_id, project_stage_key, err = _parse_project_link(
        cursor, g.user_id, project_id_value, project_stage_key_value)
    if err:
        return err

    if status == 'completed':
        if row['status'] != 'completed' or not completed_at:
            completed_at = _now_text()
    else:
        completed_at = None

    cursor.execute(
        'UPDATE todos SET title = ?, description = ?, priority = ?, status = ?, '
        'due_date = ?, completed_at = ?, project_id = ?, project_stage_key = ?, '
        'updated_at = CURRENT_TIMESTAMP '
        'WHERE id = ? AND user_id = ?',
        (title, description, priority, status, due_date, completed_at,
         project_id, project_stage_key,
         todo_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '更新成功', 'status': status})


@todos_bp.route('/todos/<int:todo_id>/toggle', methods=['POST'])
@login_required
def toggle_todo(todo_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('SELECT status FROM todos WHERE id = ? AND user_id = ?',
                   (todo_id, g.user_id))
    row = cursor.fetchone()
    if not row:
        return jsonify({'error': '待办不存在'}), 404

    if row['status'] == 'completed':
        new_status = 'pending'
        completed_at = None
        message = '已恢复待办'
    else:
        new_status = 'completed'
        completed_at = _now_text()
        message = '已完成'
    cursor.execute(
        'UPDATE todos SET status = ?, completed_at = ?, updated_at = CURRENT_TIMESTAMP '
        'WHERE id = ? AND user_id = ?',
        (new_status, completed_at, todo_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({
        'message': message,
        'id': todo_id,
        'status': new_status,
        'completed_at': completed_at,
    })


@todos_bp.route('/todos/<int:todo_id>', methods=['DELETE'])
@login_required
def delete_todo(todo_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute('DELETE FROM todos WHERE id = ? AND user_id = ?',
                   (todo_id, g.user_id))
    if cursor.rowcount == 0:
        return jsonify({'error': '待办不存在'}), 404
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '删除成功'})
