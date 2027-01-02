"""项目管理与测试周期统计路由"""
import codecs
import csv
import io
import re
from datetime import date, datetime

from flask import Response, g, jsonify, request

from auth_utils import login_required
from db import get_db
from routes import projects_bp
from utils import (
    attachment_content_disposition,
    encode_gbk,
    safe_commit,
    safe_get_json,
    sanitize_csv_field,
)

PROJECT_STAGES = (
    ('requirements_research', '需求调研'),
    ('solution_writing', '方案编写'),
    ('environment_validation', '环境验证'),
    ('test_case_writing', '测试案例编写'),
    ('script_development', '脚本开发'),
    ('test_execution', '测试执行'),
    ('test_results_collection', '测试结果收集'),
    ('test_report_writing', '测试报告编写'),
    ('review', '测试报告评审'),
    ('svn_archive', 'SVN归档物整理'),
)
CASE_STAGE_KEY = 'test_case_writing'
SCRIPT_STAGE_KEY = 'script_development'
BUG_STAGE_KEY = 'test_results_collection'
RESEARCH_STAGE_KEY = 'requirements_research'
ARCHIVE_STAGE_KEY = 'svn_archive'
MAX_ITEM_COUNT = 2_147_483_647


def _err(message, status=400):
    return jsonify({'error': message}), status


def _parse_text(data, key, label, max_length, required=False, default=''):
    value = data.get(key, default)
    if value is None:
        value = ''
    if not isinstance(value, str):
        return None, _err(f'{label}格式不正确')
    value = value.strip()
    if required and not value:
        return None, _err(f'请输入{label}')
    if len(value) > max_length:
        return None, _err(f'{label}长度不能超过 {max_length} 个字符')
    return value, None


def _parse_timestamp(value, label):
    if value is None or value == '':
        return None, None
    if not isinstance(value, str):
        return None, _err(f'{label}格式错误，请使用 YYYY-MM-DD')
    value = value.strip()
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            parsed_date = date.fromisoformat(value)
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?', value):
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return None, _err(f'{label}请使用本地日期，不要包含时区')
            parsed_date = parsed.date()
        else:
            return None, _err(f'{label}格式错误，请使用 YYYY-MM-DD')
    except ValueError:
        return None, _err(f'{label}日期不合法')
    return parsed_date.isoformat(), None


def _get_project(cursor, project_id, user_id):
    cursor.execute(
        'SELECT id, name, code, description, created_at, updated_at '
        'FROM projects WHERE id = ? AND user_id = ?',
        (project_id, user_id))
    row = cursor.fetchone()
    return dict(row) if row else None


def _get_stages(cursor, project_id, user_id):
    cursor.execute(
        'SELECT stage_key, stage_name, sort_order, actual_start_at, actual_end_at, '
        'case_count, script_count, bug_count, remark FROM project_stages '
        'WHERE project_id = ? AND user_id = ? ORDER BY sort_order',
        (project_id, user_id))
    return [dict(row) for row in cursor.fetchall()]


def _project_summary(project, stages):
    by_key = {stage['stage_key']: stage for stage in stages}
    started = sum(1 for stage in stages if stage['actual_start_at'])
    completed = sum(1 for stage in stages if stage['actual_end_at'])
    archive = by_key.get(ARCHIVE_STAGE_KEY, {})
    research = by_key.get(RESEARCH_STAGE_KEY, {})
    case_stage = by_key.get(CASE_STAGE_KEY, {})
    script_stage = by_key.get(SCRIPT_STAGE_KEY, {})
    bug_stage = by_key.get(BUG_STAGE_KEY, {})
    current = next((stage['stage_name'] for stage in stages
                    if not stage['actual_end_at']), '已归档')
    archived = bool(archive.get('actual_end_at'))
    if archived:
        status = '已归档'
    elif started:
        status = '进行中'
    else:
        status = '未开始'
    return {
        **project,
        'status': status,
        'stage_count': len(stages),
        'completed_stage_count': completed,
        'progress': 100 if archived else (round(completed * 100 / len(stages)) if stages else 0),
        'current_stage': current,
        'case_count': int(case_stage.get('case_count') or 0),
        'script_count': int(script_stage.get('script_count') or 0),
        'bug_count': int(bug_stage.get('bug_count') or 0),
        'start_at': research.get('actual_start_at'),
        'end_at': archive.get('actual_end_at'),
    }


def _project_with_stages(project_id, user_id):
    db = get_db()
    cursor = db.cursor()
    project = _get_project(cursor, project_id, user_id)
    if not project:
        return None
    stages = _get_stages(cursor, project_id, user_id)
    cursor.execute(
        'SELECT id, title, priority, status, due_date, project_stage_key '
        'FROM todos WHERE user_id = ? AND project_id = ? '
        'ORDER BY project_stage_key, status, due_date, id DESC',
        (user_id, project_id))
    todos = []
    today = date.today().isoformat()
    for row in cursor.fetchall():
        todo = dict(row)
        due_date = todo.get('due_date')
        todo['is_overdue'] = bool(
            todo['status'] == 'pending' and due_date and due_date < today)
        todos.append(todo)
    return {**_project_summary(project, stages), 'stages': stages, 'todos': todos}


@projects_bp.route('/projects/options', methods=['GET'])
@login_required
def project_options():
    cursor = get_db().cursor()
    cursor.execute(
        'SELECT id, name FROM projects WHERE user_id = ? ORDER BY name',
        (g.user_id,))
    stages = [{'stage_key': key, 'stage_name': label}
              for key, label in PROJECT_STAGES]
    return jsonify({
        'items': [
            {'id': row['id'], 'name': row['name'], 'stages': stages}
            for row in cursor.fetchall()
        ]
    })


@projects_bp.route('/projects', methods=['GET'])
@login_required
def list_projects():
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'SELECT p.id, p.name, p.code, p.description, p.created_at, p.updated_at, '
        's.stage_key, s.stage_name, s.sort_order, s.actual_start_at, s.actual_end_at, '
        's.case_count, s.script_count, s.bug_count, s.remark '
        'FROM projects p LEFT JOIN project_stages s '
        'ON s.project_id = p.id AND s.user_id = p.user_id '
        'WHERE p.user_id = ? ORDER BY p.updated_at DESC, s.sort_order',
        (g.user_id,))
    grouped = {}
    for row in cursor.fetchall():
        data = dict(row)
        project_id = data['id']
        project = grouped.setdefault(project_id, {
            key: data[key] for key in (
                'id', 'name', 'code', 'description', 'created_at', 'updated_at')
        })
        if data['stage_key']:
            project.setdefault('_stages', []).append({
                key: data[key] for key in (
                    'stage_key', 'stage_name', 'sort_order', 'actual_start_at',
                    'actual_end_at', 'case_count', 'script_count', 'bug_count', 'remark')
            })
    items = []
    for project in grouped.values():
        stages = project.pop('_stages', [])
        items.append(_project_summary(project, stages))
    return jsonify({'items': items, 'total': len(items)})


@projects_bp.route('/projects/<int:project_id>', methods=['GET'])
@login_required
def get_project(project_id):
    project = _project_with_stages(project_id, g.user_id)
    if not project:
        return _err('项目不存在', 404)
    return jsonify(project)


@projects_bp.route('/projects', methods=['POST'])
@login_required
def create_project():
    data, err = safe_get_json()
    if err:
        return err
    name, err = _parse_text(data, 'name', '项目名称', 100, required=True)
    if err:
        return err
    code, err = _parse_text(data, 'code', '项目编号', 50)
    if err:
        return err
    description, err = _parse_text(data, 'description', '项目描述', 1000)
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'INSERT INTO projects (user_id, name, code, description) VALUES (?, ?, ?, ?)',
        (g.user_id, name, code, description))
    project_id = cursor.lastrowid
    cursor.executemany(
        'INSERT INTO project_stages (user_id, project_id, stage_key, stage_name, sort_order) '
        'VALUES (?, ?, ?, ?, ?)',
        [(g.user_id, project_id, key, label, index)
         for index, (key, label) in enumerate(PROJECT_STAGES, start=1)])
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '项目创建成功', 'id': project_id}), 201


@projects_bp.route('/projects/<int:project_id>', methods=['PUT'])
@login_required
def update_project(project_id):
    data, err = safe_get_json()
    if err:
        return err
    db = get_db()
    cursor = db.cursor()
    project = _get_project(cursor, project_id, g.user_id)
    if not project:
        return _err('项目不存在', 404)

    name, err = _parse_text(
        data, 'name', '项目名称', 100, required=True, default=project['name'])
    if err:
        return err
    code, err = _parse_text(data, 'code', '项目编号', 50, default=project['code'] or '')
    if err:
        return err
    description, err = _parse_text(
        data, 'description', '项目描述', 1000, default=project['description'] or '')
    if err:
        return err
    cursor.execute(
        'UPDATE projects SET name = ?, code = ?, description = ?, '
        'updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?',
        (name, code, description, project_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '项目更新成功'})


@projects_bp.route('/projects/<int:project_id>', methods=['DELETE'])
@login_required
def delete_project(project_id):
    db = get_db()
    cursor = db.cursor()
    if not _get_project(cursor, project_id, g.user_id):
        return _err('项目不存在', 404)
    cursor.execute(
        'UPDATE todos SET project_id = NULL, project_stage_key = NULL, '
        'updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND project_id = ?',
        (g.user_id, project_id))
    cursor.execute(
        'DELETE FROM project_stages WHERE project_id = ? AND user_id = ?',
        (project_id, g.user_id))
    cursor.execute(
        'DELETE FROM projects WHERE id = ? AND user_id = ?',
        (project_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    return jsonify({'message': '项目删除成功'})


@projects_bp.route('/projects/<int:project_id>/stages/<stage_key>', methods=['PUT'])
@login_required
def update_project_stage(project_id, stage_key):
    stage_names = dict(PROJECT_STAGES)
    if stage_key not in stage_names:
        return _err('阶段不存在')
    data, err = safe_get_json()
    if err:
        return err

    db = get_db()
    cursor = db.cursor()
    if not _get_project(cursor, project_id, g.user_id):
        return _err('项目不存在', 404)
    cursor.execute(
        'SELECT actual_start_at, actual_end_at, case_count, script_count, bug_count, remark '
        'FROM project_stages WHERE project_id = ? AND user_id = ? AND stage_key = ?',
        (project_id, g.user_id, stage_key))
    row = cursor.fetchone()
    if not row:
        return _err('项目阶段不存在', 404)

    start_at = row['actual_start_at']
    end_at = row['actual_end_at']
    if 'actual_start_at' in data:
        start_at, err = _parse_timestamp(data.get('actual_start_at'), '实际开始时间')
        if err:
            return err
    if 'actual_end_at' in data:
        end_at, err = _parse_timestamp(data.get('actual_end_at'), '实际结束时间')
        if err:
            return err
    if end_at and not start_at:
        return _err('填写结束时间前，请先填写开始时间')
    if start_at and end_at and end_at[:10] < start_at[:10]:
        return _err('结束时间不能早于开始时间')

    case_count = int(row['case_count'] or 0)
    script_count = int(row['script_count'] or 0)
    bug_count = int(row['bug_count'] or 0)
    if 'case_count' in data:
        if stage_key != CASE_STAGE_KEY:
            return _err('只有“测试案例编写”阶段可以填写案例条数')
        value = data.get('case_count')
        if (isinstance(value, bool) or not isinstance(value, int)
                or value < 0 or value > MAX_ITEM_COUNT):
            return _err(f'案例条数必须为 0 到 {MAX_ITEM_COUNT} 之间的整数')
        case_count = value
    if 'script_count' in data:
        if stage_key != SCRIPT_STAGE_KEY:
            return _err('只有“脚本开发”阶段可以填写脚本数量')
        value = data.get('script_count')
        if (isinstance(value, bool) or not isinstance(value, int)
                or value < 0 or value > MAX_ITEM_COUNT):
            return _err(f'脚本数量必须为 0 到 {MAX_ITEM_COUNT} 之间的整数')
        script_count = value
    if 'bug_count' in data:
        if stage_key != BUG_STAGE_KEY:
            return _err('只有“测试结果收集”阶段可以填写 Bug 数量')
        value = data.get('bug_count')
        if (isinstance(value, bool) or not isinstance(value, int)
                or value < 0 or value > MAX_ITEM_COUNT):
            return _err(f'Bug 数量必须为 0 到 {MAX_ITEM_COUNT} 之间的整数')
        bug_count = value
    remark, err = _parse_text(
        data, 'remark', '备注', 1000, default=row['remark'] or '')
    if err:
        return err

    cursor.execute(
        'UPDATE project_stages SET actual_start_at = ?, actual_end_at = ?, '
        'case_count = ?, script_count = ?, bug_count = ?, remark = ?, '
        'updated_at = CURRENT_TIMESTAMP '
        'WHERE project_id = ? AND user_id = ? AND stage_key = ?',
        (start_at, end_at, case_count, script_count, bug_count, remark,
         project_id, g.user_id, stage_key))
    cursor.execute(
        'UPDATE projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?',
        (project_id, g.user_id))
    err = safe_commit(db)
    if err:
        return err
    project = _project_with_stages(project_id, g.user_id)
    return jsonify({'message': '阶段更新成功', 'project': project})


@projects_bp.route('/projects/reports', methods=['GET'])
@login_required
def project_reports():
    period = (request.args.get('period') or 'month').strip().lower()
    value = (request.args.get('value') or '').strip()
    report, err = _build_project_report(period, value, g.user_id)
    if err:
        return err
    return jsonify(report)


@projects_bp.route('/projects/reports/export', methods=['GET'])
@login_required
def export_project_report():
    period = (request.args.get('period') or 'year').strip().lower()
    value = (request.args.get('value') or '').strip()
    if period != 'year':
        return _err('仅支持导出年度项目统计')
    report, err = _build_project_report(period, value, g.user_id)
    if err:
        return err
    if not report['items']:
        return _err('所选年度暂无已归档项目可导出', 404)

    output = io.StringIO()
    writer = csv.writer(output, lineterminator='\n')
    summary = report['summary']
    writer.writerow([
        '年度项目测试统计', '归档系统数', '案例总数', '脚本总数',
        'Bug总数', '周期开始', '周期结束',
    ])
    writer.writerow([
        sanitize_csv_field(report['value']),
        summary['project_count'],
        summary['case_count'],
        summary['script_count'],
        summary['bug_count'],
        summary['start_at'] or '',
        summary['end_at'] or '',
    ])
    writer.writerow([])
    writer.writerow(['项目明细'])
    writer.writerow([
        '系统 / 项目', '案例条数', '脚本数量', 'Bug数量',
        '需求调研开始', 'SVN归档完成',
    ])
    for item in report['items']:
        writer.writerow([
            sanitize_csv_field(item['name']),
            int(item['case_count'] or 0),
            int(item['script_count'] or 0),
            int(item['bug_count'] or 0),
            item['start_at'] or '',
            item['end_at'] or '',
        ])

    filename = f'project_statistics_{report["value"]}.csv'
    response = Response(
        codecs.BOM_UTF8 + encode_gbk(output.getvalue()),
        content_type='text/csv; charset=gbk')
    response.headers['Content-Disposition'] = attachment_content_disposition(
        filename, fallback=filename)
    return response


def _build_project_report(period, value, user_id):
    today = datetime.now()
    if period == 'month':
        value = value or today.strftime('%Y-%m')
        if not re.fullmatch(r'\d{4}-\d{2}', value):
            return None, _err('月份格式错误，请使用 YYYY-MM')
        try:
            start = datetime.strptime(value, '%Y-%m')
        except ValueError:
            return None, _err('月份不合法')
        year, month = start.year, start.month
        if year > 9998:
            return None, _err('月份超出有效范围')
        end = datetime(year + (month == 12), 1 if month == 12 else month + 1, 1)
    elif period == 'year':
        value = value or today.strftime('%Y')
        if not re.fullmatch(r'\d{4}', value):
            return None, _err('年份格式错误，请使用 YYYY')
        year = int(value)
        if year < 1900 or year > 9998:
            return None, _err('年份超出有效范围')
        start = datetime(year, 1, 1)
        end = datetime(year + 1, 1, 1)
    else:
        return None, _err('统计周期仅支持 month 或 year')

    start_text = start.strftime('%Y-%m-%d')
    end_text = end.strftime('%Y-%m-%d')
    db = get_db()
    cursor = db.cursor()
    cursor.execute(
        'SELECT p.id, p.name, p.code, '
        'MAX(CASE WHEN s.stage_key = ? THEN s.actual_start_at END) AS start_at, '
        'MAX(CASE WHEN s.stage_key = ? THEN s.actual_end_at END) AS end_at, '
        'MAX(CASE WHEN s.stage_key = ? THEN s.case_count ELSE 0 END) AS case_count, '
        'MAX(CASE WHEN s.stage_key = ? THEN s.script_count ELSE 0 END) AS script_count, '
        'MAX(CASE WHEN s.stage_key = ? THEN s.bug_count ELSE 0 END) AS bug_count '
        'FROM projects p JOIN project_stages s '
        'ON s.project_id = p.id AND s.user_id = p.user_id '
        'WHERE p.user_id = ? AND s.user_id = ? GROUP BY p.id '
        'HAVING MAX(CASE WHEN s.stage_key = ? THEN s.actual_end_at END) >= ? '
        'AND MAX(CASE WHEN s.stage_key = ? THEN s.actual_end_at END) < ? '
        'ORDER BY end_at DESC, p.name',
        (RESEARCH_STAGE_KEY, ARCHIVE_STAGE_KEY, CASE_STAGE_KEY, SCRIPT_STAGE_KEY,
         BUG_STAGE_KEY,
         user_id, user_id, ARCHIVE_STAGE_KEY, start_text,
         ARCHIVE_STAGE_KEY, end_text))
    items = [dict(row) for row in cursor.fetchall()]
    for item in items:
        item['start_at'] = item['start_at'][:10] if item['start_at'] else None
        item['end_at'] = item['end_at'][:10] if item['end_at'] else None
    starts = [item['start_at'] for item in items if item['start_at']]
    ends = [item['end_at'] for item in items if item['end_at']]
    summary = {
        'project_count': len(items),
        'case_count': sum(int(item['case_count'] or 0) for item in items),
        'script_count': sum(int(item['script_count'] or 0) for item in items),
        'bug_count': sum(int(item['bug_count'] or 0) for item in items),
        'start_at': min(starts) if starts else None,
        'end_at': max(ends) if ends else None,
    }
    return {
        'period': period,
        'value': value,
        'summary': summary,
        'items': items,
    }, None
