# 智慧管理中心 (Smart Management Center)

一个基于 Flask 和 JavaScript 的综合管理系统，包含个人知识库、猕猴桃销售、收支与预算、定期存款、待办及项目管理功能。


## 当前版本

**v2.8.0**

> 新增收支、预算、定期存款与到期提醒、待办及项目管理；版本历史见 [VERSION.md](VERSION.md)。

## ✨ 功能特性

### 📚 知识库模块
- **Markdown 编辑器**：支持 Markdown 语法，包含预览功能
- **代码高亮**：支持多种编程语言的代码块高亮显示
- **图片上传**：支持在文章中插入图片
- **日报图片直显**：工作日报详情中的 Markdown 图片直接显示，点击可查看大图
- **用户认证**：支持用户注册、登录和个人资料管理
- **分类管理**：支持文章分类，可创建和删除分类
- **文章管理**：支持创建、编辑、删除文章
- **收藏功能**：支持收藏文章
- **搜索功能**：支持文章标题和内容搜索
- **导航功能**：支持上一篇/下一篇文章导航
- **浏览统计**：记录文章浏览次数
- **响应式设计**：适配不同屏幕尺寸
- **工作日报适配**：在「工作日报」分类下，界面文案自动切换为「日报」（v2.2.0）
- **事项统计**：按月或按年汇总工作日报中的事项；新建日报标题默认填充当前系统日期，支持月度/年度导出 CSV（v2.6.14）
- **首页今日概览**：快捷新建日报，查看今日及本月消费金额/笔数
- **首页天气**：使用 Open-Meteo 展示西安市雁塔区当日天气、气温及降水概率
- **个人主页入口**：页头提供博客园、GitHub 和语雀图标链接

### 🍋 猕猴桃销售模块
- **订单管理**：支持创建、编辑、删除销售订单
- **规格选择**：支持5斤装、10斤装规格
- **数量管理**：记录销售数量
- **金额统计**：记录支付金额，保留2位小数
- **状态管理**：支持已发货、未发货状态
- **运单管理**：支持记录运单号码
- **物流查询**：点击运单号直接跳转快递100查询物流信息（v2.5.0）
- **导出功能**：支持导出订单到Excel（CSV格式）
  - 支持多选导出
  - 支持全选导出
  - 无选择时按所选日期/全量导出
  - 编码完美支持Excel（GBK编码）
- **导入功能（v2.6.13）**：支持导入系统导出的订单 CSV 或下载模板填写后导入
  - 提供 GBK 编码模板，可直接使用 Excel 打开
  - 支持 GBK/GB18030、UTF-8 和 UTF-8 BOM
  - 按当前账号追加订单；无效行跳过并报告行号和原因
  - 单文件最大 10MB、每次最多 10000 行
- **批量删除**：支持批量删除订单
- **报表统计**：
  - 按客户分组统计
  - 按规格汇总统计
  - 总数量和总金额统计
  - 按最新接单日期倒序排列（v2.6.7）
  - 分页显示，每页10个客户
- **订单来源**：独立模块，按销售人统计订单来源（v2.6.8）
  - 支持年份筛选
  - 来源数/总数量/总金额统计
  - 按销售人分组展示规格明细

### 📋 消费记录模块
- **记录管理**：支持创建、编辑、删除消费记录（默认当天本地日期，UTC+8 已验证）
- **分类管理**：内置 17 个消费分类白名单（餐饮、饮品、水果、菜肉米面油、香烟、交通、电费、燃气费、水费、话费、网费、暖气费、物业费、日用品、零食、快递、其他）
- **日消费视图**：列表页支持按具体某天筛选，顶部"合计"栏实时展示所选日期金额与笔数（独立聚合接口，无视分页）
- **年份筛选**：消费记录和消费统计支持跨年年份选择（含当年及前后年份），列表导出可按年份筛选（v2.6.14）
- **跨年月份统计**：消费统计支持从某年某月到另一年某月的区间
- **月度统计**：独立"消费统计"侧边栏入口，按分类汇总、饼图、年度月度趋势筛选（与日视图互补）
- **金额统计**：记录消费金额，保留2位小数；所选日期自动汇总
- **日期管理**：记录消费日期
- **导出功能**：支持导出记录到Excel（CSV格式）
  - 支持多选导出
  - 支持全选导出
  - 无选择时按所选日期/全量导出
  - 编码完美支持Excel（GBK编码）
- **导入功能**：支持从 CSV 导入消费记录（v2.6.12）
  - 直接兼容本系统导出的 GBK CSV（`ID,分类,金额,日期,备注`）
  - 兼容 UTF-8 / UTF-8 BOM（Excel 另存常见）及 `2026/8/16` 等斜杠日期、千分位金额
  - 逐行校验分类白名单、金额与日期，非法行跳过并提示行号与原因
  - 单文件最大 10MB、单次最多 10000 条；追加写入，不覆盖已有记录

### 💰 收支与预算
- 收支记录统一管理收入和支出，支持分类、日期筛选、统计及 CSV 导入导出
- 月度预算支持总预算和分类预算，并展示实际支出、收入与结余

### 🏦 定期存款
- 记录定期存款、利率、期限、到期日和预计利息，支持续存状态及支取
- 可设置模块访问密码，并提供到期提醒和站内通知

### ✅ 待办与项目管理
- 待办支持优先级、截止日期、逾期提醒、状态筛选及分页
- 待办可关联项目和项目阶段；项目阶段跟踪案例、脚本、Bug 数及完成进度
- 项目支持年度统计与 CSV 导出，归档项目按归档年份统计

## 🛠️ 技术栈

- **后端**：Python Flask（Blueprint 模块化架构）
- **前端**：HTML5, CSS3, JavaScript（单文件 SPA）
- **数据库**：SQLite（WAL 模式、外键约束、参数化查询）
- **认证**：PyJWT（HS256，7 天有效期 + `token_version` 失效控制）、passlib PBKDF2-SHA256
- **可观测性**：Prometheus（`/metrics`）+ 可选 SkyWalking APM
- **Markdown 解析**：Marked.js（本地）
- **代码高亮**：CodeMirror + highlight.js（本地）
- **图标**：Font Awesome 4.7.0（本地）
- **字体**：Inter（本地，5 weights）
- **知识库**：Obsidian
- **测试**：pytest + Flask test client、Playwright（浏览器 E2E）
- **离线运行**：所有静态资源本地化，无需外网

## 📦 安装步骤

### 1. 克隆仓库

```bash
git clone https://github.com/Soulor0725/knowledge_base.git
cd knowledge_base
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 初始化数据库

运行应用时会自动创建数据库文件。

### 4. 启动服务

#### 方法 1：直接运行

```bash
python app.py
```

> **启动说明（v2.6.9）**：
> - 端口 5001 已被占用时，会提示「Echo 已在运行」并退出，不会重复启动双实例
> - SkyWalking OAP（`127.0.0.1:11800`）未启动时自动跳过 APM 接入，不产生任何报错，业务不受影响
> - `SKYWALKING_ENABLED=0/1` 可强制禁用/启用 APM，`SKYWALKING_BACKEND` 自定义 OAP 地址
> - 启动阶段异常会追加写入 `temp/startup_error.log`，便于排查

#### 方法 2：使用批处理脚本

```bash
# Windows
start.bat

# 或自动启动脚本
auto_start.bat
```

## 🌐 访问方式

- **本地访问**：http://localhost:5001
- **内网访问**：http://[你的IP地址]:5001

## 📝 使用指南

### 知识库模块

#### 1. 用户注册/登录

- 首次访问时，点击右上角的"登录"按钮
- 点击"注册"标签页，填写用户名、密码和中文名字
- 注册成功后自动登录

#### 2. 创建文章

- 点击"+ 新建"按钮
- 填写标题、选择分类、添加标签
- 在编辑器中编写 Markdown 内容
- 点击"保存"按钮保存文章
- 点击"保存草稿"按钮保存为草稿

#### 3. 编辑文章

- 在文章列表中点击文章标题进入详情页
- 点击"编辑"按钮
- 修改内容后点击"保存"按钮

#### 4. 管理分类

- 点击左侧分类区域的"+"按钮添加分类
- 右键点击分类名称删除分类

#### 5. 搜索文章

- 在顶部搜索框输入关键词
- 点击搜索按钮或按回车键

#### 6. 个人资料管理

- 点击右上角的"编辑资料"按钮
- 修改中文名字
- 上传头像
- 点击"保存"按钮

### 猕猴桃销售模块

#### 1. 创建订单

- 在左侧菜单点击"销售订单"
- 点击"+ 新增订单"按钮
- 填写客户名称、运单号码
- 选择规格（5斤装/10斤装）
- 输入数量和支付金额
- 选择发货状态（已发货/未发货）
- 点击"保存"按钮

#### 2. 编辑订单

- 在订单列表中点击"编辑"按钮
- 修改订单信息后点击"保存"

#### 3. 删除订单

- 勾选要删除的订单
- 点击"删除选中"按钮

#### 4. 导出订单

- 点击"导出Excel"按钮
- 系统会自动下载CSV格式的订单文件

#### 5. 导入订单（v2.6.13）

- 点击「下载模板」获取可由 Excel 打开的 GBK CSV 模板，或直接选择系统导出的订单 CSV
- 按模板字段填写客户名、电话、地址和接单日期等信息，再点击「导入订单」选择文件
- 确认后订单追加到当前账号，不会覆盖或自动去重；无效行会提示行号和原因

#### 6. 查看报表

- 点击"销售报表"菜单
- 查看按客户分组的统计数据
- 查看按规格汇总的统计数据
- 使用分页控件浏览更多客户

### 消费记录模块

#### 1. 新增/编辑消费记录

- 进入「消费记录」页面，点击「+ 新增记录」
- 选择分类、填写金额（保留 2 位小数）、日期和备注后保存
- 点击记录右侧的「编辑」可修改

#### 2. 导出 CSV

- 按需要选择日期/分类筛选，或勾选记录
- 点击「导出」下载 GBK 编码的 CSV 文件（可直接用 Excel 打开）

#### 3. 导入 CSV（v2.6.12）

- 点击工具栏「导入」按钮，选择 `.csv` 文件
- 确认后记录追加到当前账号，完成后页面自动清空筛选并刷新列表
- 可直接导入本系统刚导出的文件；也支持 Excel 另存后的 UTF-8 / UTF-8 BOM 文件
- 导入结果会提示成功/跳过条数，无效行会列出行号与原因（分类不在白名单、金额格式错误、日期格式错误等）
- 注意：导入为追加写入，同一文件重复导入会产生重复记录

## 🏗️ 项目架构

### 整体分层

```
┌─────────────────────────────────────────────────────────────┐
│ 前端 SPA（static/index.html，原生 JS，无构建步骤）           │
│ 页面渲染 / 表单交互 / fetch 调用 / localStorage 保存 token   │
└───────────────────────────┬─────────────────────────────────┘
                            │ HTTP JSON / multipart / CSV（JWT Bearer）
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ Flask 应用（app.py，默认端口 5001）                          │
│  CORS 白名单 / Flask-Compress / 安全响应头 / 请求耗时统计     │
│  Prometheus 指标 / 统一错误处理 / /api/health / /metrics      │
├─────────────────────────────────────────────────────────────┤
│ 路由蓝图（routes/，统一挂载 /api，认证蓝图挂载 /api/auth）     │
│  auth.py       注册、登录、个人资料、修改密码                 │
│  articles.py   文章、分类、标签、收藏、图片上传、事项统计      │
│  kiwi_sales.py 销售订单、销售报表、订单来源、CSV 导入导出      │
│  expenses.py   收支记录、多维统计、CSV 导入导出                │
│  deposits.py   定期存款、访问保护、到期与逾期待办通知          │
│  todos.py      待办 CRUD、筛选、分页及项目阶段关联             │
│  budgets.py    月度总预算/分类预算与收支汇总                   │
│  projects.py   项目阶段、进度、年度报表与 CSV 导出             │
├─────────────────────────────────────────────────────────────┤
│ 共享层（被路由复用，无循环依赖）                              │
│  auth_utils.py JWT 生成/校验 + login_required + token_version │
│  utils.py      参数解析、分页、日期校验、安全提交、CSV 清洗    │
│  cache.py      线程安全内存缓存                               │
│  config.py     数据库路径、上传限制、分类白名单等常量          │
│  db.py         get_db()/close_db()/init_db()，sqlite3.Row      │
└───────────────────────────┬─────────────────────────────────┘
                            │ 参数化 SQL（? 占位符）+ WHERE user_id=?
                            ▼
┌─────────────────────────────────────────────────────────────┐
│ 数据层：SQLite WAL（knowledge_base.db）+ static/uploads/      │
│ 用户隔离：users → articles / categories / kiwi_sales /        │
│           expenses / deposits / todos / budgets / projects     │
└─────────────────────────────────────────────────────────────┘
```

### 请求处理链路

1. 前端 `fetchWithTimeout` 携带 `Authorization: Bearer <token>` 调用 `/api/*`。
2. `@login_required` 校验 JWT 签名与有效期，并查询 `users.token_version`，版本不一致立即失效；通过后将用户 ID 写入 `g.user_id`。
3. 路由函数校验参数（日期格式、分页上限、金额有限且为正、分类白名单、上传文件魔数等），所有业务 SQL 都带 `WHERE user_id = ?`。
4. 写操作使用参数化 `INSERT/UPDATE/DELETE`，通过 `safe_commit` 提交（锁冲突自动重试并回滚），最后统一返回 JSON 或 CSV 响应。
5. 请求结束后 `close_db` 释放连接；全局钩子记录慢请求日志并更新 Prometheus 指标。

### 关键架构约定

- **用户数据隔离**：文章、分类、销售、消费记录均归属 `user_id`，接口只能读写当前登录用户的数据。
- **数据库演进**：`init_db()` 负责建表/索引与增量迁移（如分类复合唯一索引、补充列），仅在 `python app.py` 启动时执行，测试导入 `app` 不触发。
- **CSV 约定**：导出采用 GBK 编码保证 Excel 直接打开；消费记录导入兼容 GBK / UTF-8 / UTF-8 BOM，并还原导出时添加的防公式注入单引号。
- **上传安全**：图片限 png/jpg/jpeg/gif/webp，校验扩展名、MIME 与文件魔数；全局请求体上限 16MB（消费导入单文件 10MB）。
- **启动保护**：端口 5001 已被占用时提示「Echo 已在运行」并退出；SkyWalking 仅在 OAP 可达或显式启用时加载；启动异常写入 `temp/startup_error.log`。
- **可观测性**：`/metrics` 暴露 HTTP 请求数/耗时、数据库查询耗时、活跃请求数与应用版本信息；`/api/health` 返回数据库状态与应用版本号，页头 Echo 旁版本徽标从该接口读取（`config.APP_VERSION` 为单一来源）；可选接入 SkyWalking 链路追踪。

## 📁 项目结构

```
knowledge_base/
├── app.py                     # Flask 入口：应用工厂、中间件、指标、启动保护
├── config.py                  # 配置常量：数据库、上传限制、17 个消费分类白名单
├── db.py                      # SQLite 连接管理（g / Row）、建表、索引与增量迁移
├── auth_utils.py              # JWT 生成/解码、token_version、login_required
├── utils.py                   # 分页/日期/JSON/安全提交/CSV 清洗等通用工具
├── cache.py                   # 线程安全内存缓存
├── routes/                    # 路由模块（8 个 Blueprint，挂载到 /api）
│   ├── __init__.py            # 蓝图定义与模块导入
│   ├── auth.py                # 认证：注册/登录/资料/修改密码
│   ├── articles.py            # 文章/分类/标签/收藏/上传/本月事项统计与导出
│   ├── kiwi_sales.py          # 销售订单/报表/订单来源/CSV 导出与导入
│   ├── expenses.py            # 收支记录/多维统计/CSV 导出与导入
│   ├── deposits.py            # 定期存款/访问保护/到期通知
│   ├── todos.py               # 待办/逾期提醒/项目阶段关联
│   ├── budgets.py             # 月度总预算与分类预算
│   └── projects.py            # 项目阶段/年度统计/CSV 导出
├── static/
│   ├── index.html             # 前端单文件 SPA（~6900 行）
│   ├── favicon.ico
│   ├── vendor/                # 本地化静态资源（CSS/JS/字体）
│   │   ├── css/               # easymde、font-awesome、github-dark、inter
│   │   ├── js/                # codemirror、easymde、marked、highlight 等
│   │   └── fonts/             # Font Awesome、Inter 字体
│   └── uploads/               # 用户上传图片（png/jpg/jpeg/gif/webp）
├── tests/                     # pytest 测试套件（临时 SQLite + Flask test client）
│   ├── conftest.py            # 共享 fixture（client/auth/temp_*）
│   ├── test_smoke.py          # P0 API 冒烟与日报/消费统计回归
│   ├── test_kiwi_sales_import.py # 销售 CSV 导入与模板编码回归
│   ├── test_expense_import.py # 消费 CSV 导入回归（导出→删除→导入回环）
│   ├── test_security.py       # 安全测试
│   ├── test_performance.py    # 响应时间基线
│   ├── test_fault_tolerance.py# 容错测试
│   ├── test_utils.py          # 工具函数测试
├── pytest.ini                 # 测试发现范围与 markers
├── docs/                      # 项目文档 / Obsidian 知识库（git 追踪）
│   ├── ARCHITECTURE.md        # 架构说明（分层、模块、安全、部署）
│   ├── modules/               # 模块文档（auth/articles/kiwi-sales/expenses）
│   ├── architecture/          # 架构概览图
│   ├── decisions/             # 架构决策记录 ADR
│   ├── guides/                # 开发/部署指南
│   ├── templates/             # 文档模板
│   ├── PRD.md / INTERACTION_DESIGN.md
│   ├── BUG_FIX_LESSONS.md / AUDIT_REPORT.md
│   ├── ALIYUN_DEPLOY.md / PROMETHEUS_SKYWALKING_SETUP.md
│   └── TEST_*.md / TOKEN_*.md # 测试与 Token 优化系列文档
├── scripts/                   # 辅助脚本（测试 Excel/合并导出等）
├── .github/                   # GitHub 配置、Python 测试与 Playwright workflows
├── grafana/                   # Grafana 监控面板 JSON
├── requirements.txt           # Python 依赖
├── README.md / VERSION.md     # 项目说明与完整版本历史
├── AGENTS.md / CLAUDE.md      # AI 协作与项目约束说明
├── CODE_QUALITY_REPORT.md / PERFORMANCE_AUDIT.md / RELEASE_NOTES.md
├── start.bat / auto_start.bat # Windows 启动脚本
├── deploy.sh / update.sh      # 部署脚本
├── locustfile.py              # Locust 压测脚本
└── knowledge_base.db          # SQLite 数据库（运行时生成，gitignore）
```

## 🔄 自动同步

通过 Obsidian **Git 插件**（obsidian-git v2.38.6）实现知识库自动版本控制：

- **触发**：每 5 分钟自动 commit，每 30 分钟自动 push
- **远端**：`https://github.com/Soulor0725/knowledge_base.git`（master 分支）
- **范围**：整个仓库（代码 + docs/ 文档统一提交）
- **提示**：状态栏图标 + toast 通知（commit/push/pull/冲突）
- **配置**：`.obsidian/plugins/obsidian-git/data.json`

## 📝 版本历史

完整版本历史请查看 [VERSION.md](VERSION.md)（v1.0.0 → v2.8.0）。
近期发布说明见 [RELEASE_NOTES.md](RELEASE_NOTES.md)。

## 🔧 配置说明

### 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| SECRET_KEY | JWT 密钥 | 随机生成 |

### 端口配置

默认端口为 5001，可在 `app.py` 中修改。

### 数据库配置

默认使用 SQLite 数据库，数据库文件为 `knowledge_base.db`，配置在 `config.py` 中。

### 分页配置

各模块分页默认每页5条，可配置在 `config.py` 中。


## 安全修复 (v2.5.5)

2026-07-09 全面安全审计修复 16 项问题：

| 优先级 | 修复内容 |
|--------|---------|
| P0 | 全局缓存并发读写加锁 |
| P0 | batch-delete id 整数类型校验 |
| P0 | CSV 导出 sanitize_csv_field 防注入 |
| P0 | views 自增异常 logger.warning |
| P1 | 前端 3 处 escapeHtml() XSS 遗漏 |
| P1 | 文件上传 magic bytes 校验 |
| P1 | kiwi CSV generator 空行 bug |
| P1 | datetime.now() 改为 UTC 时区 |
| P2 | 抽取 kiwi 重复校验为辅助函数 |

详见 AGENTS.md 的 Bug Fix 经验教训部分。

## 🤝 贡献

欢迎提交 Issue 和 Pull Request！

## 📄 许可证

MIT License

## 📞 联系

- GitHub: [Soulor0725](https://github.com/Soulor0725)

---

**✨ 开始使用你的智慧管理中心吧！** ✨

