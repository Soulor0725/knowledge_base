# 智慧管理中心（Echo）- 项目架构说明

> 对应版本：**v2.8.0**（2027-01-02）
>
> 本文档描述当前代码的真实分层、模块边界、数据流、安全约束与测试体系，作为开发与部署的架构参考。

## 一、系统架构

### 1.1 整体架构

```
┌─────────────────────────────────────────────────────────────┐
│ 浏览器端：单文件 SPA（static/index.html）                    │
│ 原生 JavaScript / Marked / CodeMirror / highlight.js          │
│ token 存于 localStorage（key=token），统一附带 Bearer 头      │
└───────────────────────────┬─────────────────────────────────┘
                            │ HTTP /api/*（JSON、multipart、CSV）
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ Flask 应用（app.py，默认监听 0.0.0.0:5001）                  │
│  Flask-CORS 白名单 / Flask-Compress / 统一 400~500 错误处理   │
│  安全响应头 / 请求耗时日志 / Prometheus 指标 / /api/health     │
├─────────────────────────────────────────────────────────────┤
│ 路由蓝图（routes/，均挂载 /api，auth_bp 挂载 /api/auth）      │
│  auth.py / articles.py / kiwi_sales.py / expenses.py /       │
│  deposits.py / todos.py / budgets.py / projects.py           │
├─────────────────────────────────────────────────────────────┤
│ 共享能力层                                                  │
│  auth_utils.py（JWT + token_version + login_required）        │
│  utils.py（校验、分页、CSV、安全提交）/ cache.py / config.py  │
│  db.py（请求级连接、WAL、sqlite3.Row、建表与迁移）             │
└───────────────────────────┬─────────────────────────────────┘
                            │ 参数化 SQL（? 占位符）+ user_id 隔离
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ 数据持久化                                                  │
│  SQLite 数据库：knowledge_base.db（WAL）                     │
│  本地文件：static/uploads/（只允许图片，gitignore 忽略内容）  │
└─────────────────────────────────────────────────────────────┘

可观测性（旁路）：
  Prometheus 抓取 GET /metrics（HTTP 请求数/耗时、DB 耗时、活跃请求、app_info）
  可选 SkyWalking APM：仅当 OAP 可达或显式启用时加载，不阻塞启动
```

### 1.2 技术栈

| 层级 | 技术 | 说明 |
|------|------|------|
| 前端 | HTML5 / CSS3 / 原生 JavaScript | `static/index.html` 单文件 SPA，无需构建 |
| 前端依赖 | EasyMDE、Marked、CodeMirror、highlight.js、Font Awesome、Inter | 全部位于 `static/vendor/`，离线可用 |
| 后端 | Python + Flask 3.0.0 | 应用工厂 `create_app()` + Blueprint 模块化 |
| 扩展 | Flask-CORS、Flask-Compress | CORS 白名单与响应压缩 |
| 数据库 | SQLite 3（WAL 模式） | 单文件数据库，`sqlite3.Row` 按列名访问 |
| 认证 | PyJWT（HS256）+ passlib（PBKDF2-SHA256） | 7 天有效期，`token_version` 主动失效旧 token |
| 监控 | prometheus_client、apache-skywalking（可选） | `/metrics` 暴露指标；OAP 不可达时跳过 agent |
| 测试 | pytest + Flask test client、Playwright（可选 E2E） | 使用临时 SQLite 数据库隔离测试数据 |

### 1.3 分层与依赖方向

```
config.py ──▶ db.py / utils.py / routes/*
db.py     ──▶ auth_utils.py / routes/*
auth_utils.py ─▶ routes/*
utils.py  ──▶ routes/*
cache.py  ──▶ routes/articles.py
routes/__init__.py 定义 8 个 Blueprint，并导入各路由模块注册端点
app.py    ──▶ 导入蓝图并统一注册，装配中间件、错误处理与指标
```

原则：单向依赖、星型共享工具层，无循环导入。路由模块只负责参数校验与业务 SQL，通用逻辑沉淀到 `utils.py` / `auth_utils.py` / `db.py`。

## 二、模块与接口

所有业务接口均要求 `Authorization: Bearer <token>`（除注册、登录与健康检查）。统一返回 JSON `{"error": "..."}` 表示错误；CSV 导出返回 `text/csv; charset=gbk` 附件。

| 蓝图 | 文件 | 前缀 | 主要接口 |
|------|------|------|----------|
| 认证 | `routes/auth.py` | `/api/auth` | `POST /register`、`POST /login`、`GET/PUT /me`、`POST /change-password` |
| 知识库 | `routes/articles.py` | `/api` | `/articles` CRUD、`/articles/batch-delete`、`/articles/navigate`、`/articles/:id/favorite`、`/categories`、`/tags`、`/stats`、`/upload`、`/articles/monthly-summary`、`/articles/monthly-summary/export` |
| 猕猴桃销售 | `routes/kiwi_sales.py` | `/api` | `/kiwi-sales` CRUD、`/kiwi-sales/batch-delete`、`/kiwi-sales-report`、`/kiwi-order-source`、`/kiwi-sales-region-report`、`/kiwi-sales/export`（GET/POST）、`/kiwi-sales/import-template`（GET）、`/kiwi-sales/import`（POST） |
| 收支记录 | `routes/expenses.py` | `/api` | `/expenses` CRUD、类型筛选、统计汇总、CSV 导入导出 |
| 定期存款与通知 | `routes/deposits.py` | `/api` | `/deposits` CRUD、支取、访问密码、`/notifications` 查询与已读 |
| 待办 | `routes/todos.py` | `/api` | `/todos` CRUD、状态切换、优先级/截止日期筛选、项目阶段关联 |
| 预算 | `routes/budgets.py` | `/api` | `/budgets` CRUD、月度总预算/分类预算与收支汇总 |
| 项目 | `routes/projects.py` | `/api` | `/projects` CRUD、阶段更新、年度报表与 CSV 导出 |

基础设施端点：`GET /`（SPA）、`GET /favicon.ico`、`GET /api/health`（数据库探活 + 应用版本号 `version`）、`GET /metrics`（Prometheus）。

### 2.1 消费记录导入（v2.6.12）

- 接口：`POST /api/expenses/import`，`multipart/form-data` 字段名 `file`，仅接受 `.csv`。
- 编码兼容：后端按 `utf-8-sig` → `gb18030` 顺序解码，覆盖本系统 GBK 导出文件与 Excel 另存的 UTF-8 / UTF-8 BOM 文件。
- 表头识别：必须包含 `分类`、`金额`、`日期`，可选 `备注`；兼容 `ID` 列并忽略原 ID；支持 `category/amount/date/remark` 等英文别名。
- 校验与写入：
  - 分类必须在 `config.EXPENSE_CATEGORIES`（17 个）白名单内；
  - 金额需为有限正数，兼容千分位与货币符号，保留 2 位小数；
  - 日期支持 `YYYY-MM-DD` / `YYYY/M/D` / `YYYY.M.D`，拒绝不存在的日期；
  - 无效行跳过并汇总行号与原因（最多 5 条）；全部无效返回 400；
  - 合法记录使用 `executemany` 追加写入当前用户，`safe_commit` 统一提交，不覆盖已有数据。
- 资源限制：单文件最大 10MB、单次最多 10000 行；全局请求体上限 16MB。

### 2.2 猕猴桃销售订单导入（v2.6.13）

- `GET /api/kiwi-sales/import-template` 返回 GBK 编码 CSV 模板，表头与订单导出一致，可由 Excel 直接打开。
- `POST /api/kiwi-sales/import` 接受 `multipart/form-data` 的 `file` 字段，兼容 GBK/GB18030、UTF-8 与 UTF-8 BOM。
- 必需表头：客户名、电话、地址、接单日期；每条记录还需提供有效支付金额。导出序号忽略，规格映射至 `remark`；订单校验沿用创建接口。
- 逐行验证，合法订单通过参数化 `executemany` 追加到 `g.user_id`；无效行跳过并返回原因，未覆盖或去重已有订单。
- 单文件最大 10MB、每次最多 10000 行。

## 三、核心流程

### 3.1 典型请求链路

1. SPA 通过 `fetchWithTimeout` 调用 `/api/*`，`getAuthHeaders()` 从 `localStorage.token` 组装 `Authorization`。
2. `@login_required` 解码 JWT，校验有效期与 `users.token_version`；通过后写入 `g.user_id`。
3. 路由函数校验输入（类型、范围、日期、`math.isfinite`、白名单、上传魔数等）。
4. 执行参数化 SQL，所有业务查询/更新均带 `WHERE user_id = ?`。
5. 写操作经 `safe_commit(db)` 提交（锁冲突重试并回滚）；读操作返回 JSON 或流式 CSV。
6. 请求结束由 `teardown_appcontext` 调用 `close_db` 释放连接。

### 3.2 CSV 导出/导入闭环

- 导出（消费记录）：列顺序 `ID,分类,金额,日期,备注`，GBK 编码，`\n` 换行；所有文本字段经 `sanitize_csv_field` 处理，对 `= + - @ \t \r` 开头内容加前导单引号防止公式注入。
- 导入（消费记录）：解码后解析 CSV，自动还原上述前导单引号后再校验，因此导出的文件可原样回导且备注保持一致；导入后重新生成 ID 并归属当前用户。
- 无数据时导出返回 404「没有数据可导出」，文件/表头/行数据异常返回 400 并携带中文原因。

## 四、数据层设计

### 4.1 表与关系

| 表 | 说明 | 用户隔离 |
|----|------|----------|
| `users` | 账号、密码哈希、中文名、头像、`token_version` | 主表 |
| `articles` | 文章标题/正文/分类/标签/浏览数/收藏/草稿 | `user_id` |
| `categories` | 用户自定义分类，`(user_id, name)` 复合唯一 | `user_id` |
| `kiwi_sales` | 销售订单（客户、电话、地址、规格、数量、金额、状态、运单号等） | `user_id` |
| `overtime_records` | 加班类型、日期、起止时间、时长、备注，同日唯一 | `user_id` |
| `expenses` | 消费分类、金额、日期、备注 | `user_id` |
| `todos` | 待办标题、描述、优先级、截止时间及项目阶段关联 | `user_id` |
| `budgets` | 月度总预算或分类预算 | `user_id` |
| `deposits` | 定期存款本金、利率、起止日期、状态 | `user_id` |
| `notifications` | 存款到期和待办逾期通知及已读状态 | `user_id` |
| `projects` | 项目基本信息及归档状态 | `user_id` |
| `project_stages` | 项目阶段时间、案例/脚本/Bug 数与完成情况 | `user_id` |

关系：`users 1:N` 所有业务表，外键 `user_id → users(id)`，连接启用 `PRAGMA foreign_keys = ON`。

### 4.2 SQLite 运行参数与迁移

- 连接建立时设置：`journal_mode=WAL`、`busy_timeout=5000`、`wal_autocheckpoint=500`、`synchronous=NORMAL`、`foreign_keys=ON`。
- 连接通过 Flask `g` 复用，`db.py` 包装游标并统计数据库查询耗时。
- `init_db()` 仅由 `python app.py` 的启动路径调用：
  - 使用 `CREATE TABLE IF NOT EXISTS` 初始化表与索引；
  - 通过 `PRAGMA table_info` 对存量表执行 `ALTER TABLE ADD COLUMN` 补充字段；
  - 对旧版 `categories.name` 全局唯一约束执行重建迁移，改为 `(user_id, name)` 复合唯一索引。
- `tests` 导入 `app` 不会触发 `init_db()` 或 SkyWalking agent 启动，避免测试噪声。

## 五、安全设计

| 层面 | 措施 |
|------|------|
| 认证 | JWT HS256，7 天过期；`SECRET_KEY` 从环境变量或 `.secret_key` 读取，缺失时生成并持久化；`token_version` 让改密/踢下线后的旧 token 立即失效 |
| 密码 | PBKDF2-SHA256 哈希存储；注册要求至少 8 位且包含大小写字母和数字；登录按 IP 限制 5 分钟 10 次 |
| 授权 | 全部业务 SQL 强制 `WHERE user_id = ?`，防止跨用户越权 |
| 输入校验 | SQLite 参数化占位符 `?`；日期格式与真实日期校验；金额/数量/时长校验有限数且范围合法；分类白名单 |
| 输出与 XSS | 前端统一 `escapeHtml`；文章正文先整体 HTML 转义再应用 Markdown 变换；头像仅允许 http/https 与 png/jpeg/gif/webp base64 |
| 上传 | 扩展名白名单 png/jpg/jpeg/gif/webp，结合 MIME 与文件魔数校验（WebP 要求 `RIFF....WEBP`） |
| CSV | 导出字段防公式注入；消费记录与销售订单导入均限制 10MB/10000 行并逐行校验，不执行单元格内容 |
| 传输与响应 | CORS 仅允许 localhost/127.0.0.1 的 5001 与 5173；统一响应头 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`；生产建议前置 HTTPS |
| 启动与错误 | 端口已占用时提示 Echo 已在运行并退出；统一 JSON 错误处理不泄露堆栈；启动异常落盘 `temp/startup_error.log` |

## 六、可观测性与部署

### 6.1 监控指标

- `GET /metrics` 暴露：`http_requests_total{method,endpoint,status}`、`http_request_duration_seconds`、`db_query_duration_seconds`、`active_requests`、`app_info{version,environment}`（当前版本 `2.8.0`）；设置 `METRICS_TOKEN` 后需提供 Bearer Token。
- 版本号单一来源：`config.APP_VERSION` 同时供 `/api/health` 的 `version` 字段、Prometheus `app_info` 与前端页头「Echo」旁的版本徽标使用；新增版本只需修改该常量并同步文档。
- 慢请求（>1s）记录 warning 日志；响应头 `X-Response-Time` 返回耗时。
- SkyWalking：`SKYWALKING_ENABLED=0/1` 强制关闭/开启；未设置时先探测 `SKYWALKING_BACKEND`（默认 `127.0.0.1:11800`）是否可达，不可达则静默跳过。

### 6.2 部署形态

- **开发/本地**：`python app.py` 或 `start.bat`，访问 `http://localhost:5001`，SQLite 与上传目录均在项目本地。
- **生产参考**：Nginx 作为反向代理与 HTTPS 终止层，转发到本机 Flask 服务（端口 5001）；SQLite 数据库与 `static/uploads/` 需随实例持久化。部署与监控细节见 `docs/ALIYUN_DEPLOY.md`、`docs/PROMETHEUS_SKYWALKING_SETUP.md`。
- **数据备份**：备份 `knowledge_base.db`（WAL 模式下同时包含 `-wal`/`-shm` 或先做检查点）与 `static/uploads/`；消费记录可通过页面导出 CSV 做业务级备份。

## 七、测试体系

- API 测试使用 Flask test client，不依赖外部运行中的服务；共享 fixture 在 `tests/conftest.py` 使用临时 SQLite 数据库，测试数据不会写入日常数据库。
- 测试发现与标记配置位于根目录 `pytest.ini`：默认仅收集 `tests/test_*.py`，避免弃用的根目录 `smoke_test.py` 在收集阶段执行；标记包含 `p0`、`p1`、`p2`、`smoke`、`regression`、`security`、`performance`、`fault_tolerance`。
- 主要文件：
  - `tests/test_smoke.py`：全模块 P0 冒烟（认证、知识库、销售、消费与跨年统计）；
  - `tests/test_expense_import.py`：消费记录 CSV 导入导出闭环、Excel 格式兼容、非法行跳过、异常输入与鉴权；
  - `tests/test_security.py`、`tests/test_performance.py`、`tests/test_fault_tolerance.py`、`tests/test_utils.py`：专项测试；
  - `.github/workflows/python-tests.yml`：push / pull request 自动运行 pytest；
  - `.github/workflows/playwright.yml`：Playwright E2E 工作流配置。
- 常用命令：

```bash
pytest -m p0 -q
pytest -q
pytest tests/test_expense_import.py -q
pytest tests/test_smoke.py -q
```

## 八、目录结构（核心）

```
knowledge_base/
├── app.py                 # 应用工厂、中间件、指标、启动保护
├── config.py              # 常量：数据库、上传、分类白名单、限流
├── db.py                  # get_db/close_db/init_db、WAL、迁移
├── auth_utils.py          # JWT、token_version、login_required
├── utils.py               # 校验/分页/CSV/JSON/安全提交
├── cache.py               # 线程安全缓存
├── routes/                # 8 个蓝图路由模块
│   ├── __init__.py
│   ├── auth.py
│   ├── articles.py
│   ├── kiwi_sales.py
│   ├── expenses.py
│   ├── deposits.py
│   ├── todos.py
│   ├── budgets.py
│   └── projects.py
├── static/
│   ├── index.html         # 单文件 SPA
│   ├── vendor/            # 本地 CSS/JS/字体
│   └── uploads/           # 用户上传图片
├── tests/                 # pytest 测试套件与 fixtures
├── docs/                  # 架构、模块、ADR、指南、审计等文档
├── scripts/               # 辅助脚本
├── grafana/               # Grafana 面板配置
├── requirements.txt
├── README.md / VERSION.md
└── knowledge_base.db      # 运行时生成
```

## 九、相关文档

- [[architecture/overview]] - 架构概览（简版）
- [[modules/auth]] - 认证模块
- [[modules/articles]] - 文章模块
- [[modules/kiwi-sales]] - 猕猴桃销售模块
- [[modules/expenses]] - 记账模块
- `routes/deposits.py` / `routes/todos.py` / `routes/budgets.py` / `routes/projects.py` - v2.8.0 新增业务模块
- [[decisions/001-use-flask]] - 选择 Flask 框架
- [[decisions/002-sqlite-choice]] - 选择 SQLite
- [[ALIYUN_DEPLOY]] - 阿里云部署指南
- [[PROMETHEUS_SKYWALKING_SETUP]] - 监控与告警配置
- [[BUG_FIX_LESSONS]] - Bug 修复经验
