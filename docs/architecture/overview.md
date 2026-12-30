# 系统架构

> 对应版本：v2.6.17（2026-12-31），详细说明见 [[ARCHITECTURE]]。

## 整体架构

```
┌─────────────────────────────────────────────────────────┐
│                    Frontend (SPA)                        │
│              static/index.html (6900+ 行)                │
│         Vanilla JS + EasyMDE + highlight.js              │
└─────────────────────────────────────────────────────────┘
                           │
                           │ REST API (JSON)
                           ▼
┌─────────────────────────────────────────────────────────┐
│                    Backend (Flask)                        │
│         app.py (入口) + routes/ (路由模块)                │
├─────────────────────────────────────────────────────────┤
│  routes/auth.py      │ 认证模块 (169行)                  │
│  routes/articles.py  │ 文章+分类+统计+上传 (500行)        │
│  routes/kiwi_sales.py│ 猕猴桃销售 (512行)                │
│  routes/overtime.py  │ 加班记录 (309行)                  │
│  routes/expenses.py  │ 记账模块含导入导出 (591行)         │
├─────────────────────────────────────────────────────────┤
│  auth_utils.py       │ JWT token 管理 (63行)             │
│  utils.py            │ 通用工具函数 (99行)               │
│  db.py               │ 数据库管理/迁移 (255行)            │
│  cache.py            │ 缓存系统 (37行)                   │
│  config.py           │ 配置常量 (47行)                   │
│  app.py              │ Flask 入口/指标/启动保护 (213行)   │
└─────────────────────────────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│                    SQLite Database                        │
│              knowledge_base.db                           │
│         WAL 模式 + 外键约束 + 索引优化                     │
└─────────────────────────────────────────────────────────┘
```

## 模块依赖关系

```
config.py      ← db.py, utils.py, routes/*
db.py          ← routes/*, auth_utils.py
auth_utils.py  ← routes/*
utils.py       ← routes/*
cache.py       ← routes/articles.py
```

**设计原则**：星型拓扑，所有模块 → 共享工具层，无循环依赖。

## 目录结构

```
knowledge_base/
├── app.py              # 入口 (213行)
├── config.py           # 配置常量
├── db.py               # 数据库管理 (255行)
├── auth_utils.py       # 认证工具
├── utils.py            # 通用工具函数
├── cache.py            # 缓存系统
├── routes/
│   ├── __init__.py     # 蓝图定义
│   ├── auth.py         # 认证路由
│   ├── articles.py     # 文章路由
│   ├── kiwi_sales.py   # 猕猴桃销售路由
│   ├── overtime.py     # 加班记录路由
│   └── expenses.py     # 记账路由（含 CSV 导出/导入）
├── static/
│   └── index.html      # 前端 SPA（6900+ 行）
├── docs/               # 项目文档 / Obsidian 知识库
├── tests/              # 测试文件（含 test_expense_import.py）
└── requirements.txt    # 依赖
```

## 数据库设计

### ER 图

```
┌─────────────┐
│    users     │
├─────────────┤
│ id (PK)      │
│ username      │
│ password      │
│ name          │
│ avatar        │
│ token_version │
│ created_at    │
└──────┬──────┘
       │
       │ 1:N
       ▼
┌──────────────────────────────────────────────────────┐
│                    业务表                              │
├──────────────┬──────────────┬──────────────┬─────────┤
│   articles   │  kiwi_sales  │   overtime   │ expenses│
├──────────────┼──────────────┼──────────────┼─────────┤
│ id (PK)      │ id (PK)      │ id (PK)      │ id (PK) │
│ title         │ customer_name│ overtime_type│ category│
│ content       │ phone        │ date         │ amount  │
│ category      │ address      │ start_time   │ remark  │
│ tags          │ order_date   │ end_time     │ date    │
│ views         │ status       │ duration     │         │
│ is_favorite   │ tracking_no  │ remark       │         │
│ is_draft      │ remark       │              │         │
│ user_id (FK)  │ quantity     │ user_id (FK) │user_id  │
│               │ payment_amt  │              │(FK)     │
│               │ user_id (FK) │              │         │
└──────────────┴──────────────┴──────────────┴─────────┘
```

### 索引策略

| 表 | 索引 | 用途 |
|----|------|------|
| articles | user_id, updated_at, (user_id,category) | 列表查询优化 |
| kiwi_sales | user_id, (user_id,created_at) | 列表查询优化 |
| overtime | user_id, date, UNIQUE(user_id,date) | 唯一性约束 |
| expenses | user_id, date, category | 筛选和统计优化 |

## 技术栈

### 后端
- **框架**: Flask 3.0.0
- **数据库**: SQLite 3 (WAL 模式)
- **认证**: JWT (PyJWT 2.9.0+)
- **密码**: pbkdf2-sha256 (passlib)
- **压缩**: flask-compress
- **跨域**: flask-cors

### 前端
- **框架**: Vanilla JavaScript (SPA)
- **编辑器**: EasyMDE (Markdown)
- **高亮**: highlight.js
- **图标**: Font Awesome
- **首页概览**: 快捷写日报、今日/本月消费摘要，以及 Open-Meteo 雁塔区天气卡片
- **个人主页链接**: 页头提供博客园、GitHub 与语雀外链入口

## 安全特性

- JWT token + token_version 防重放
- 登录频率限制 (5分钟/10次/IP)
- 密码 pbkdf2-sha256 哈希
- SQL 参数化查询与全链路 user_id 隔离
- XSS 防护 (escapeHtml，文章正文先转义再渲染 Markdown)
- 文件上传 magic bytes 校验（WebP 要求 RIFF....WEBP）
- 数值字段有限性校验（拒绝 Infinity/NaN）
- CSV 公式注入清洗；消费记录与销售订单导入均限制 10MB/10000 行并逐行校验
- CORS 白名单
- 安全响应头 (nosniff, DENY)

## 消费记录 CSV 导入（v2.6.12）

- `POST /api/expenses/import`：追加导入当前用户的消费记录
- 解码顺序 `utf-8-sig` → `gb18030`，兼容本系统 GBK 导出与 Excel UTF-8 BOM
- 表头需含 分类/金额/日期（备注可选），忽略原 ID，兼容斜杠日期与千分位金额
- 非法行跳过并在 `details` 返回行号与原因；全部无效返回 400
- 单文件 10MB、单次 10000 行，整批 `executemany` 后 `safe_commit` 提交

## 猕猴桃销售订单 CSV 导入（v2.6.13）

- `GET /api/kiwi-sales/import-template` 提供 GBK 模板，字段与订单导出一致，可直接用 Excel 打开
- `POST /api/kiwi-sales/import` 支持 GBK/GB18030、UTF-8 与 UTF-8 BOM 的订单 CSV
- 必须提供客户名、电话、地址、接单日期及有效支付金额；订单按当前用户追加，无效行跳过并返回行号与原因
- 限制单文件 10MB、每次最多 10000 行；导出序号忽略，规格列对应 `remark`

## 测试与持续集成（v2.6.17）

- pytest 使用临时 SQLite 数据库和 Flask test client，默认不要求运行本地服务
- `.github/workflows/python-tests.yml` 在 push 和 pull request 时运行全量 pytest
- 最近全量验证：105 项通过

## 相关文档
- [[decisions/001-use-flask]] - 选择 Flask
- [[decisions/002-sqlite-choice]] - 选择 SQLite
- [[modules/auth]] - 认证模块
- [[modules/articles]] - 文章模块
