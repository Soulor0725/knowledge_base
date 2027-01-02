"""配置常量集中管理"""
import os
import threading

# ── 应用版本（单一来源：/api/health、/metrics 与页面徽标共用）──
APP_VERSION = '2.8.0'

# ── 登录频率限制 ──
MAX_LOGIN_ATTEMPT_ENTRIES = 10000
LOGIN_LOCK = threading.Lock()
RATE_LIMIT_WINDOW = 300  # 5分钟窗口
RATE_LIMIT_MAX = 10      # 窗口内最大尝试次数

# ── 缓存配置 ──
CACHE_TTL = 300          # 缓存有效期 5 分钟
CACHE_MAX_SIZE = 1000    # 最多缓存 1000 个用户
CACHE_EXPIRED = object()
cache_lock = threading.Lock()

# ── 密码策略 ──
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
USERNAME_MIN_LENGTH = 3
NAME_MAX_LENGTH = 50
AVATAR_MAX_LENGTH = 2 * 1024 * 1024  # 头像 data URL 最大长度（约 2MB）

# ── 登录尝试记录（IP → [时间戳列表]） ──
login_attempts = {}

# ── 数据库路径 ──
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, 'knowledge_base.db')

# ── 文件上传配置（使用绝对路径，避免启动目录不同导致文件落错位置）──
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_MIME_TYPES = {'image/png', 'image/jpeg', 'image/gif', 'image/webp'}

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ── 记账分类白名单 ──
# 顺序：高频日常 → 水电物业 → 其他
EXPENSE_CATEGORIES = [
    '餐饮',       # 日常饮食/外卖/就餐
    '饮品',       # 饮料/饮品/零食饮品
    '水果',       # 水果
    '菜肉米面油', # 买菜/食材/粮油
    '香烟',       # 烟草
    '交通',       # 公交/打车/单车
    '电费',       # 电费
    '燃气费',     # 燃气费
    '水费',       # 水费
    '话费',       # 手机话费
    '网费',       # 宽带网费
    '暖气费',     # 暖气费
    '物业费',     # 物业/房租/房贷
    '日用品',     # 生活用品
    '零食',       # 零食/小吃
    '快递',       # 快递/物流
    '其他',       # 其他未分类
]

# ── 收入分类白名单 ──
INCOME_CATEGORIES = [
    '工资',       # 工资/薪金
    '奖金',       # 奖金/绩效
    '兼职',       # 兼职/外快
    '投资收益',   # 理财/分红/利息
    '报销',       # 报销到账
    '红包',       # 礼金/红包
    '退款',       # 退款/返现
    '其他',       # 其他收入
]

# ── 收支记录类型 ──
FINANCE_TYPES = ('expense', 'income')

# ── 待办 ──
TODO_PRIORITIES = ('low', 'medium', 'high')
TODO_STATUSES = ('pending', 'completed')
TODO_TITLE_MAX_LENGTH = 200
TODO_DESCRIPTION_MAX_LENGTH = 1000

# ── 预算 ──
BUDGET_MAX_AMOUNT = 1e12

# ── 定期存款与到期提醒 ──
DEPOSIT_DEFAULT_REMIND_DAYS = 7   # 默认提前提醒天数
DEPOSIT_REMIND_DAYS_MAX = 365     # 提前提醒天数上限
DEPOSIT_STATUSES = ('active', 'withdrawn')  # 存续 / 已支取

# ── 备忘模块访问密码 ──
DEPOSIT_PASSWORD_MIN_LENGTH = 4
DEPOSIT_PASSWORD_MAX_LENGTH = 64
DEPOSIT_UNLOCK_MINUTES = 30          # 解锁令牌有效期
DEPOSIT_UNLOCK_MAX_ATTEMPTS = 10     # 窗口内最大尝试次数
