# 记账模块

## 概述
个人消费记录管理，支持分类统计、月度分析和 CSV 导出/导入。

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/expenses` | 获取记录列表 |
| POST | `/api/expenses` | 添加记录 |
| PUT | `/api/expenses/:id` | 更新记录 |
| DELETE | `/api/expenses/:id` | 删除记录 |
| POST | `/api/expenses/batch-delete` | 批量删除 |
| GET | `/api/expenses/stats` | 分类统计 |
| GET | `/api/expenses/today` | 指定日期合计 |
| GET | `/api/expenses/stats/monthly` | 月度统计 |
| GET | `/api/expenses/stats/monthly-by-category` | 分类月度趋势 |
| GET | `/api/expenses/stats/daily` | 日趋势统计 |
| GET | `/api/expenses/stats/category-trend` | 分类趋势统计 |
| GET/POST | `/api/expenses/export` | 导出 CSV |
| POST | `/api/expenses/import` | 导入 CSV（v2.6.12） |

列表查询支持 `year=YYYY`，按完整自然年筛选；未指定年份时保持原有筛选行为。消费统计接口支持 `start_year`、`start_month`、`end_year`、`end_month`，可查询跨年月份区间。

首页今日概览通过今日合计数据展示当天消费金额和记录笔数；消费记录新增、编辑、删除或导入后刷新摘要。

## 请求/响应示例

### 添加记录
**请求**
```json
POST /api/expenses
{
  "category": "电费",
  "amount": 150.50,
  "remark": "7月电费",
  "date": "2026-07-11"
}
```
**响应** (201)
```json
{
  "message": "添加成功",
  "id": 1
}
```

### 分类统计
**请求**
```
GET /api/expenses/stats?year=2026
```
**响应** (200)
```json
{
  "categories": [
    {"category": "电费", "amount": 800.00, "percentage": 35.2},
    {"category": "话费", "amount": 500.00, "percentage": 22.0}
  ],
  "grand_total": 2275.50
}
```

### 今日合计
**请求**
```
GET /api/expenses/today?date=2026-07-11
```
**响应** (200)
```json
{
  "date": "2026-07-11",
  "count": 3,
  "total": 285.50
}
```

### 月度统计
**请求**
```
GET /api/expenses/stats/monthly?year=2026
```
**响应** (200)
```json
{
  "months": [
    {"month": 1, "total": 1200.00},
    {"month": 2, "total": 980.50}
  ]
}
```

## 业务规则

### 分类白名单
```
餐饮、饮品、水果、菜肉米面油、香烟、交通、电费、燃气费、水费、话费、网费、暖气费、物业费、日用品、零食、快递、其他
```

### 字段校验
| 字段 | 规则 |
|------|------|
| category | 必填，必须在白名单内 |
| amount | 必填，有限正数，保留 2 位小数 |
| date | 必填，YYYY-MM-DD 格式（必须为真实存在的日期） |
| remark | 可选，无长度限制 |

### 统计规则
- **分类统计**：按分类汇总金额，计算占比
- **月度统计**：按月份汇总，返回 1-12 月数据
- **今日合计**：指定日期（默认当天）的消费总额和笔数
- 支持按年份、月份范围筛选

### 导出规则
- CSV 格式（GBK 编码，支持 Excel 打开），列顺序 `ID,分类,金额,日期,备注`
- GET：按日期、分类筛选
- POST：指定 ID 列表导出（`{"ids": [...]}`）
- 最多导出 10000 条；无数据返回 404
- 文本字段经 `sanitize_csv_field` 处理，防止 Excel 公式注入

### 导入规则（v2.6.12）
- 请求：`multipart/form-data`，字段 `file` 为 `.csv` 文件，需登录
- 编码：按 `utf-8-sig` → `gb18030` 依次尝试，兼容本系统 GBK 导出与 Excel UTF-8 / UTF-8 BOM
- 表头：需包含 分类、金额、日期（备注可选，ID 列忽略并重新生成）
- 行校验：分类必须在 17 个白名单内；金额为有限正数（支持千分位/货币符号）；日期接受 `YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`
- 无效行跳过，`details` 列出行号与原因（最多 5 条）；全部无效返回 400
- 限制：单文件 10MB、单次最多 10000 行；追加写入当前用户，不覆盖已有记录
- 成功响应示例：`{"message": "导入完成：成功 3 条，跳过 0 条", "inserted": 3, "skipped": 0, "details": []}`

## 查询参数

### GET /api/expenses
| 参数 | 类型 | 说明 |
|------|------|------|
| page | int | 页码 |
| page_size | int | 每页数量 |
| date | string | 日期筛选 YYYY-MM-DD |
| year | string | 年份筛选 YYYY |
| category | string | 分类筛选 |

### GET /api/expenses/stats
| 参数 | 类型 | 说明 |
|------|------|------|
| year | string | 年份筛选 |
| month | string | 月份筛选 YYYY-MM |
| start_month | string | 起始月份（MM） |
| end_month | string | 结束月份（MM） |

### GET /api/expenses/today
| 参数 | 类型 | 说明 |
|------|------|------|
| date | string | 日期 YYYY-MM-DD（默认当天） |

### GET /api/expenses/stats/monthly
| 参数 | 类型 | 说明 |
|------|------|------|
| year | string | 年份筛选 |
| start_month | string | 起始月份 |
| end_month | string | 结束月份 |

### GET /api/expenses/export
| 参数 | 类型 | 说明 |
|------|------|------|
| date | string | 日期筛选 |
| year | string | 年份筛选 |
| category | string | 分类筛选 |

## 数据模型

```sql
CREATE TABLE expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    amount REAL NOT NULL,
    remark TEXT DEFAULT '',
    date TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_id INTEGER,
    FOREIGN KEY (user_id) REFERENCES users (id)
);
```

## 索引
```sql
CREATE INDEX idx_expenses_user_id ON expenses(user_id);
CREATE INDEX idx_expenses_date ON expenses(date);
CREATE INDEX idx_expenses_category ON expenses(category);
CREATE INDEX idx_expenses_user_date ON expenses(user_id, date);
CREATE INDEX idx_expenses_user_yearmonth ON expenses(user_id, substr(date, 1, 7));
CREATE INDEX idx_expenses_user_month ON expenses(user_id, substr(date, 6, 2));
```

## 导出字段

| 列名 | 说明 |
|------|------|
| ID | 记录 ID |
| 分类 | category |
| 金额 | amount |
| 日期 | date |
| 备注 | remark |

## 相关文件
- `routes/expenses.py` - 路由实现（591 行，含导出/导入）
- `config.py` - `EXPENSE_CATEGORIES` 常量（17 个分类）
- `tests/test_expense_import.py` - CSV 导入回归测试

## 相关链接
- [[architecture/overview]] - 系统架构总览
- [[modules/auth]] - 认证模块（用户隔离）
- [[modules/articles]] - 文章模块
- [[modules/kiwi-sales]] - 猕猴桃销售模块
- [[modules/overtime]] - 加班记录模块
- [[BUG_FIX_LESSONS]] - Bug 修复经验（含记账相关）
- [[guides/coding-standards]] - 编码规范
