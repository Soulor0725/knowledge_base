"""数据库管理模块"""
import atexit
import sqlite3
import threading
import time
import sys
from flask import g
from config import DATABASE

# 保持一个常驻只读连接，避免每次请求关闭最后一个 WAL 连接触发昂贵的 checkpoint/重建
_wal_keeper_lock = threading.Lock()
_wal_keeper_conn = None
_wal_keeper_path = None


def _close_wal_keeper():
    global _wal_keeper_conn, _wal_keeper_path
    conn = _wal_keeper_conn
    _wal_keeper_conn = None
    _wal_keeper_path = None
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def close_db_keeper():
    """关闭常驻 WAL 连接（测试环境切换数据库或进程退出时调用）。"""
    with _wal_keeper_lock:
        _close_wal_keeper()


def _ensure_wal_keeper():
    global _wal_keeper_conn, _wal_keeper_path
    current = DATABASE
    with _wal_keeper_lock:
        if _wal_keeper_conn is not None and _wal_keeper_path == current:
            return
        _close_wal_keeper()
        try:
            conn = sqlite3.connect(current, check_same_thread=False, isolation_level=None)
            conn.execute('PRAGMA journal_mode = WAL')
            conn.execute('PRAGMA synchronous = NORMAL')
            _wal_keeper_conn = conn
            _wal_keeper_path = current
        except sqlite3.Error:
            _close_wal_keeper()


atexit.register(close_db_keeper)


def _get_db_metrics():
    """延迟加载 Prometheus 指标"""
    # 从已加载的 app 模块中获取，避免循环导入
    # 注意: 直接运行 python app.py 时模块名为 __main__
    for name in ('app', '__main__'):
        mod = sys.modules.get(name)
        if mod and hasattr(mod, 'DB_QUERY_DURATION'):
            return mod.DB_QUERY_DURATION
    # fallback: 返回一个空操作对象
    class _NullMetrics:
        def labels(self, **kwargs):
            return self
        def observe(self, value):
            pass
    return _NullMetrics()


class MonitoredCursor:
    """自动记录耗时的 Cursor 包装器"""
    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, operation, parameters=()):
        # 排除 PRAGMA 等初始化语句
        if operation.strip().upper().startswith(('PRAGMA', 'BEGIN', 'COMMIT', 'ROLLBACK')):
            return self._cursor.execute(operation, parameters)

        start = time.perf_counter()
        try:
            return self._cursor.execute(operation, parameters)
        finally:
            elapsed = time.perf_counter() - start
            operation_type = operation.strip().split()[0].upper()
            _get_db_metrics().labels(operation=operation_type).observe(elapsed)

    def executemany(self, operation, seq_of_parameters):
        start = time.perf_counter()
        try:
            return self._cursor.executemany(operation, seq_of_parameters)
        finally:
            elapsed = time.perf_counter() - start
            operation_type = operation.strip().split()[0].upper()
            _get_db_metrics().labels(operation=operation_type).observe(elapsed)

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class MonitoredConnection:
    """自动监控 Cursor 的 Connection 包装器"""
    def __init__(self, conn):
        self._conn = conn

    def execute(self, operation, parameters=()):
        start = time.perf_counter()
        try:
            return self._conn.execute(operation, parameters)
        finally:
            elapsed = time.perf_counter() - start
            operation_type = operation.strip().split()[0].upper()
            _get_db_metrics().labels(operation=operation_type).observe(elapsed)

    def cursor(self):
        return MonitoredCursor(self._conn.cursor())

    def commit(self):
        return self._conn.commit()

    def close(self):
        return self._conn.close()

    def __getattr__(self, name):
        return getattr(self._conn, name)


def get_db():
    """获取数据库连接"""
    if 'db' not in g:
        _ensure_wal_keeper()
        raw_conn = sqlite3.connect(DATABASE, check_same_thread=False)
        raw_conn.row_factory = sqlite3.Row
        raw_conn.execute("PRAGMA foreign_keys = ON")
        raw_conn.execute("PRAGMA busy_timeout = 5000")
        raw_conn.execute("PRAGMA wal_autocheckpoint = 500")
        raw_conn.execute("PRAGMA synchronous = NORMAL")
        g.db = MonitoredConnection(raw_conn)
    return g.db


def close_db(e=None):
    """关闭数据库连接"""
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    """初始化数据库"""
    conn = sqlite3.connect(DATABASE)
    try:
        cursor = conn.cursor()

        # 创建用户表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                name TEXT DEFAULT '',
                avatar TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 创建文章表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                category TEXT DEFAULT '未分类',
                tags TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                views INTEGER DEFAULT 0,
                is_favorite INTEGER DEFAULT 0,
                is_draft INTEGER DEFAULT 0,
                user_id INTEGER,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 创建分类表（name 按用户唯一，而非全局唯一）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                color TEXT DEFAULT '#667eea',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                user_id INTEGER
            )
        ''')

        # 迁移：旧版 categories.name 是全局唯一约束，重建为 (user_id, name) 复合唯一
        # 检测是否存在仅作用于 name 的唯一索引（旧 schema 的自动索引）
        _has_global_unique_name = False
        cursor.execute("PRAGMA index_list(categories)")
        for _idx in cursor.fetchall():
            if _idx[2] == 1:  # unique == 1
                cursor.execute(f"PRAGMA index_info({_idx[1]})")
                _idx_cols = [c[2] for c in cursor.fetchall()]
                if _idx_cols == ['name']:
                    _has_global_unique_name = True
                    break
        if _has_global_unique_name:
            cursor.execute("ALTER TABLE categories RENAME TO categories_old")
            cursor.execute('''
                CREATE TABLE categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    color TEXT DEFAULT '#667eea',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    user_id INTEGER
                )
            ''')
            cursor.execute(
                "INSERT INTO categories (id, name, color, created_at, user_id) "
                "SELECT id, name, color, created_at, user_id FROM categories_old"
            )
            cursor.execute("DROP TABLE categories_old")

        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_categories_user_name ON categories(user_id, name)")

        # 创建猕猴桃销售表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS kiwi_sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                order_date TEXT NOT NULL,
                status TEXT DEFAULT '未发货',
                tracking_number TEXT,
                remark TEXT,
                quantity INTEGER DEFAULT 0,
                payment_amount REAL DEFAULT 0.00,
                salesperson TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                user_id INTEGER,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 检查并添加remark列（用于已存在的表）
        cursor.execute("PRAGMA table_info(kiwi_sales)")
        columns = [col[1] for col in cursor.fetchall()]
        if 'remark' not in columns:
            cursor.execute("ALTER TABLE kiwi_sales ADD COLUMN remark TEXT")

        # 检查并添加quantity列
        if 'quantity' not in columns:
            cursor.execute("ALTER TABLE kiwi_sales ADD COLUMN quantity INTEGER DEFAULT 0")

        # 检查并添加payment_amount列
        if 'payment_amount' not in columns:
            cursor.execute("ALTER TABLE kiwi_sales ADD COLUMN payment_amount REAL DEFAULT 0.00")

        # 检查并添加status列（替换ship_date）
        if 'status' not in columns:
            cursor.execute("ALTER TABLE kiwi_sales ADD COLUMN status TEXT DEFAULT '未发货'")

        # 检查并添加salesperson列（销售人）
        if 'salesperson' not in columns:
            cursor.execute("ALTER TABLE kiwi_sales ADD COLUMN salesperson TEXT DEFAULT ''")

        # 检查并添加 token_version 列（用于踢掉旧登录）
        cursor.execute("PRAGMA table_info(users)")
        user_columns = [col[1] for col in cursor.fetchall()]
        if 'token_version' not in user_columns:
            cursor.execute("ALTER TABLE users ADD COLUMN token_version INTEGER DEFAULT 0")

        # 创建记账表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                remark TEXT DEFAULT '',
                date TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                user_id INTEGER,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 迁移：记账表增加收支类型（expense 支出 / income 收入），旧记录默认按支出处理
        cursor.execute("PRAGMA table_info(expenses)")
        expense_columns = [col[1] for col in cursor.fetchall()]
        if 'type' not in expense_columns:
            cursor.execute("ALTER TABLE expenses ADD COLUMN type TEXT DEFAULT 'expense'")

        # 创建待办表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                priority TEXT DEFAULT 'medium',
                status TEXT DEFAULT 'pending',
                due_date TEXT DEFAULT NULL,
                completed_at TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 创建预算表（category 为空字符串表示月度总预算）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                amount REAL NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, month, category),
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 创建项目与阶段表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                code TEXT DEFAULT '',
                description TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS project_stages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                project_id INTEGER NOT NULL,
                stage_key TEXT NOT NULL,
                stage_name TEXT NOT NULL,
                sort_order INTEGER NOT NULL,
                actual_start_at TEXT DEFAULT NULL,
                actual_end_at TEXT DEFAULT NULL,
                case_count INTEGER NOT NULL DEFAULT 0 CHECK (case_count >= 0),
                remark TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, project_id, stage_key),
                CHECK (actual_end_at IS NULL OR
                       (actual_start_at IS NOT NULL AND actual_end_at >= actual_start_at)),
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (project_id) REFERENCES projects (id) ON DELETE CASCADE
            )
        ''')
        cursor.execute("PRAGMA table_info(project_stages)")
        project_stage_columns = [column[1] for column in cursor.fetchall()]
        if 'script_count' not in project_stage_columns:
            cursor.execute(
                'ALTER TABLE project_stages ADD COLUMN script_count INTEGER NOT NULL DEFAULT 0')
        if 'bug_count' not in project_stage_columns:
            cursor.execute(
                'ALTER TABLE project_stages ADD COLUMN bug_count INTEGER NOT NULL DEFAULT 0')
        cursor.execute("PRAGMA table_info(todos)")
        todo_columns = [column[1] for column in cursor.fetchall()]
        if 'project_id' not in todo_columns:
            cursor.execute('ALTER TABLE todos ADD COLUMN project_id INTEGER DEFAULT NULL')
        if 'project_stage_key' not in todo_columns:
            cursor.execute(
                'ALTER TABLE todos ADD COLUMN project_stage_key TEXT DEFAULT NULL')

        # 创建定期存款表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS deposits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                bank_name TEXT NOT NULL DEFAULT '',
                account_name TEXT DEFAULT '',
                principal REAL NOT NULL DEFAULT 0,
                interest_rate REAL DEFAULT 0,
                start_date TEXT NOT NULL,
                maturity_date TEXT NOT NULL,
                term_months INTEGER DEFAULT 0,
                auto_renew INTEGER DEFAULT 0,
                remind_days INTEGER DEFAULT 7,
                status TEXT DEFAULT 'active',
                remark TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                withdrawn_at TEXT DEFAULT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 创建系统通知表（站内提醒）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                ref_id INTEGER,
                dedupe_key TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT DEFAULT '',
                due_date TEXT,
                level TEXT DEFAULT 'info',
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, dedupe_key)
            )
        ''')

        # 创建备忘模块访问密码表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS deposit_security (
                user_id INTEGER PRIMARY KEY,
                password_hash TEXT NOT NULL,
                token_version INTEGER DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            )
        ''')

        # 建索引（放在所有 CREATE TABLE 之后）
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_user_id ON articles(user_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_updated_at ON articles(updated_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_kiwi_sales_user_id ON kiwi_sales(user_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_user_id ON expenses(user_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(date)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses(category)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_user_category ON articles(user_id, category)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_user_updated ON articles(user_id, updated_at DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_kiwi_sales_user_created ON kiwi_sales(user_id, created_at DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_user_date_cat ON expenses(user_id, date)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_user_yearmonth ON expenses(user_id, substr(date, 1, 7))")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_user_month ON expenses(user_id, substr(date, 6, 2))")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_expenses_user_type_date ON expenses(user_id, type, date)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_todos_user_status_due ON todos(user_id, status, due_date, id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_todos_user_project_stage ON todos(user_id, project_id, project_stage_key)")
        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_budgets_user_month_category ON budgets(user_id, month, category)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_projects_user_updated ON projects(user_id, updated_at DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_project_stages_user_project_order ON project_stages(user_id, project_id, sort_order)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_project_stages_user_archive ON project_stages(user_id, stage_key, actual_end_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_deposits_user_maturity ON deposits(user_id, maturity_date)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_deposits_user_status ON deposits(user_id, status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user_read ON notifications(user_id, is_read, id DESC)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user_type_ref ON notifications(user_id, type, ref_id)")

        # 检查是否已有分类，如果没有则插入默认分类
        cursor.execute('SELECT COUNT(*) FROM categories')
        count = cursor.fetchone()[0]
        if count == 0:
            # 只在数据库为空时插入默认分类
            cursor.execute("INSERT INTO categories (name, color, user_id) VALUES ('技术', '#667eea', 0)")
            cursor.execute("INSERT INTO categories (name, color, user_id) VALUES ('生活', '#764ba2', 0)")
            cursor.execute("INSERT INTO categories (name, color, user_id) VALUES ('学习', '#f093fb', 0)")
            cursor.execute("INSERT INTO categories (name, color, user_id) VALUES ('工作', '#4facfe', 0)")

        conn.commit()
    finally:
        conn.close()
