# 系统架构

> 对应版本：v2.8.0（2027-01-02），详细说明见 [[ARCHITECTURE]]。

## 整体架构

```
┌─────────────────────────────────────────────────────────┐
│                    Frontend (SPA)                        │
│              static/index.html (单文件 SPA)              │
│         Vanilla JS + EasyMDE + highlight.js              │
└─────────────────────────────────────────────────────────┘
                           │
                           │ REST API (JSON)
                           ▼
┌─────────────────────────────────────────────────────────┐
│                    Backend (Flask)                        │
│         app.py (入口) + routes/ (路由模块)                │
├─────────────────────────────────────────────────────────┤
│  routes/auth.py      │ 认证模块                          │
│  routes/articles.py  │ 知识库、分类、统计与上传          │
│  routes/kiwi_sales.py│ 猕猴桃销售与区域报表              │
│  routes/expenses.py  │ 收支记录与导入导出                │
│  routes/deposits.py  │ 定期存款与到期通知                │
│  routes/todos.py     │ 待办与逾期提醒                    │
│  routes/budgets.py   │ 月度预算                          │
│  routes/projects.py  │ 项目阶段与年度统计                │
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
├── app.py              # Flask 应用工厂、指标与启动保护
├── config.py           # 配置常量
├── db.py               # 数据库连接、初始化与迁移
├── auth_utils.py       # 认证工具
├── utils.py            # 通用工具函数
├── cache.py            # 缓存系统
├── routes/
│   ├── __init__.py     # 蓝图定义
│   ├── auth.py         # 认证路由
│   ├── articles.py     # 文章路由
│   ├── kiwi_sales.py   # 猕猴桃销售路由
│   ├── expenses.py     # 收支路由（含 CSV 导出/导入）
│   ├── deposits.py     # 定期存款与通知
│   ├── todos.py        # 待办与项目阶段关联
│   ├── budgets.py      # 预算
│   └── projects.py     # 项目管理与年度报表
├── static/
│   └── index.html      # 前端 SPA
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
│                     业务表                             │
├───────────────────────────────────────────────────────┤
│ articles / categories / kiwi_sales / expenses          │
│ deposits / notifications / todos / budgets             │
│ projects / project_stages                              │
│ 所有业务数据均以 user_id 隔离                          │
└───────────────────────────────────────────────────────┘
```

### 索引策略

| 表 | 索引 | 用途 |
|----|------|------|
| articles | user_id, updated_at, (user_id,category) | 列表查询优化 |
| kiwi_sales | user_id, (user_id,created_at) | 列表查询优化 |
| expenses | user_id, date, category | 筛选和统计优化 |
| todos | user_id, due_date, status | 用户待办与到期查询 |
| projects / project_stages | user_id, project_id, stage_key | 项目阶段查询 |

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

## v2.8.0 管理模块

- 收支记录同时支持收入/支出、筛选、汇总及 CSV 导入导出；预算按月统计总预算和分类预算。
- 定期存款支持访问密码、预计利息、支取与到期提醒；待办支持逾期提醒及项目/阶段关联。
- 项目阶段可跟踪案例、脚本、Bug 数和进度，并提供年度统计导出。

## 测试与持续集成（v2.8.0）

- pytest 使用临时 SQLite 数据库和 Flask test client，默认不要求运行本地服务
- `.github/workflows/python-tests.yml` 在 push 和 pull request 时运行全量 pytest
- 测试使用临时 SQLite 数据库，不读写本地日常数据库。

## 相关文档
- [[decisions/001-use-flask]] - 选择 Flask
- [[decisions/002-sqlite-choice]] - 选择 SQLite
- [[modules/auth]] - 认证模块
- [[modules/articles]] - 文章模块
