# 猕猴桃销售模块

## 概述
管理猕猴桃销售订单，包括 CRUD、报表统计和数据导出。

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/kiwi-sales` | 获取订单列表 |
| POST | `/api/kiwi-sales` | 创建订单 |
| PUT | `/api/kiwi-sales/:id` | 更新订单 |
| DELETE | `/api/kiwi-sales/:id` | 删除订单 |
| POST | `/api/kiwi-sales/batch-delete` | 批量删除 |
| GET | `/api/kiwi-sales-report` | 报表统计 |
| GET | `/api/kiwi-order-source` | 订单来源统计 |
| GET | `/api/kiwi-sales-region-report` | 订单分布（按省/市统计） |
| GET | `/api/kiwi-sales/export` | 导出 CSV |
| GET | `/api/kiwi-sales/import-template` | 下载 GBK 编码导入模板 |
| POST | `/api/kiwi-sales/import` | 导入 CSV 订单 |

## 请求/响应示例

### 创建订单
**请求**
```json
POST /api/kiwi-sales
{
  "customer_name": "张三",
  "phone": "13800138000",
  "address": "北京市朝阳区xxx",
  "order_date": "2026-07-11",
  "quantity": 10,
  "payment_amount": 500.00,
  "status": "未发货",
  "remark": "红心猕猴桃"
}
```
**响应** (201)
```json
{
  "message": "添加成功",
  "id": 1
}
```

### 报表统计
**请求**
```
GET /api/kiwi-sales-report?page=1&page_size=10&year=2026
```
**响应** (200)
```json
{
  "report": [
    {
      "customer_name": "张三",
      "remark": "红心",
      "total_quantity": 50,
      "total_amount": 2500.00
    }
  ],
  "page": 1,
  "page_size": 10,
  "total_customers": 20,
  "total_pages": 2,
  "summary": {
    "红心": {"quantity": 100, "amount": 5000.00},
    "黄心": {"quantity": 80, "amount": 3200.00},
    "total_quantity": 180,
    "total_amount": 8200.00
  }
}
```

### 订单来源统计
**请求**
```
GET /api/kiwi-order-source?year=2026
```
**响应** (200)
```json
{
  "salesperson_summary": {
    "张三": {
      "total_quantity": 50,
      "order_count": 8,
      "total_amount": 2500.00,
      "specs": {
        "5斤装": {"quantity": 30, "amount": 1500.00},
        "10斤装": {"quantity": 20, "amount": 1000.00}
      }
    },
    "李四": {
      "total_quantity": 30,
      "order_count": 5,
      "total_amount": 1200.00,
      "specs": {
        "5斤装": {"quantity": 20, "amount": 800.00},
        "10斤装": {"quantity": 10, "amount": 400.00}
      }
    }
  }
}
```

### 订单分布统计（v2.6.17）
**请求**
```
GET /api/kiwi-sales-region-report?year=2026
```
**响应** (200)
```json
{
  "year": "2026",
  "total_quantity": 124,
  "total_orders": 124,
  "provinces": [
    {
      "province": "江苏省",
      "quantity": 25,
      "order_count": 25,
      "percentage": 20.16,
      "cities": [
        {"city": "南京市", "quantity": 10, "order_count": 10, "percentage": 40.0}
      ]
    }
  ],
  "pie_data": [
    {"name": "江苏省", "value": 25, "percentage": 20.16}
  ]
}
```

## 业务规则

### 订单校验
| 字段 | 规则 |
|------|------|
| customer_name | 必填，最多 50 字符 |
| phone | 必填，11 位手机号（纯数字） |
| address | 必填，最多 200 字符 |
| order_date | 必填，YYYY-MM-DD 格式 |
| quantity | 非负整数 |
| payment_amount | 非负数，保留 2 位小数 |
| status | "已发货" 或 "未发货" |
| tracking_number | 可选，最多 50 字符 |
| remark | 可选，最多 50 字符 |

### 报表
- 按客户名 + 规格分组统计
- 支持年份筛选
- 分页显示（按客户分组）
- 汇总：按规格统计数量和金额

### 订单来源
- 按销售人分组统计订单数量、订单数与金额
- 支持年份筛选
- 返回每个销售人的规格明细（`specs`）及 `order_count`
- 页面按销售人列表展示：销售人 / 数量 / 5斤装 / 10斤装 / 总金额，分页每页 5 人

### 订单分布（v2.6.17）
- `GET /api/kiwi-sales-region-report` 按地址解析省/市，汇总当年各省、各城市的 `quantity`（数量）、`order_count`（订单数）与占比
- 地址解析规则：省全称/简称、直辖市、港澳台优先匹配；无省前缀时通过常见城市反推省份；城市名统一为带「市」后缀（如 `西安市`）
- 返回 `provinces`（按数量倒序，含嵌套 `cities`）与 `pie_data`；列表按省分页每页 5 条
- 订单列表支持 `province`/`city` 筛选用于下钻查看该省/市订单

### 导出
- CSV 格式（GBK 编码，支持 Excel 打开）
- 支持按客户、电话、年份筛选
- 最多导出 10000 条

### CSV 导入（v2.6.13）
- `GET /api/kiwi-sales/import-template` 下载与导出字段相同的 GBK CSV 模板，可直接用 Excel 打开。
- `POST /api/kiwi-sales/import` 使用 `multipart/form-data` 上传 `.csv` 文件，字段名为 `file`；需要登录。
- 支持 GBK/GB18030、UTF-8、UTF-8 BOM。必须包含客户名、电话、地址、接单日期和有效支付金额；状态、运单号、规格、数量、销售人可选。
- 数量列缺失或留空时按 0 导入；状态留空时默认为「未发货」。
- 导出序号会被忽略；「规格」映射到订单的 `remark` 字段；日期支持 `YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`。
- 订单追加到当前用户，不覆盖、不自动去重；无效行跳过，响应包含 `inserted`、`skipped` 和最多 10 条行号/原因明细。所有行无效时返回 400。
- 文件最大 10MB，每次最多 10000 行。字段校验与手工创建订单一致。

## 查询参数

### GET /api/kiwi-sales
| 参数 | 类型 | 说明 |
|------|------|------|
| page | int | 页码 |
| page_size | int | 每页数量 |
| customer | string | 客户名模糊搜索 |
| phone | string | 电话模糊搜索 |
| tracking | string | 运单号模糊搜索 |
| address | string | 地址模糊搜索（v2.6.17） |
| province | string | 省筛选（与订单分布解析规则一致，v2.6.17） |
| city | string | 市筛选（v2.6.17） |
| year | string | 年份筛选 |
| status | string | 状态筛选（未发货/已发货） |

### GET /api/kiwi-sales-report
| 参数 | 类型 | 说明 |
|------|------|------|
| page | int | 页码 |
| page_size | int | 每页数量 |
| year | string | 年份筛选 |

### GET /api/kiwi-order-source
| 参数 | 类型 | 说明 |
|------|------|------|
| year | string | 年份筛选 |

### GET /api/kiwi-sales-region-report
| 参数 | 类型 | 说明 |
|------|------|------|
| year | string | 年份筛选 |

### GET /api/kiwi-sales/export
| 参数 | 类型 | 说明 |
|------|------|------|
| customer | string | 客户名筛选 |
| phone | string | 电话筛选 |
| year | string | 年份筛选 |

## 数据模型

```sql
CREATE TABLE kiwi_sales (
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    user_id INTEGER,
    FOREIGN KEY (user_id) REFERENCES users (id)
);
```

## 索引
```sql
CREATE INDEX idx_kiwi_sales_user_id ON kiwi_sales(user_id);
CREATE INDEX idx_kiwi_sales_user_created ON kiwi_sales(user_id, created_at DESC);
```

## 导出字段

| 列名 | 说明 |
|------|------|
| 序号 | 自增序号 |
| 客户名 | customer_name |
| 电话 | phone |
| 地址 | address |
| 接单日期 | order_date |
| 状态 | status |
| 运单号 | tracking_number |
| 规格 | remark |
| 数量 | quantity |
| 支付金额 | payment_amount |
| 销售人 | salesperson |

## 订单复制

订单列表每行有「复制」按钮（绿色复制图标），点击后：
- 自动填充原订单的客户名、电话、地址、规格（remark）、数量、金额
- 接单日期重置为今天
- 运单号清空、状态重置为「未发货」
- 弹窗标题显示「复制新增订单」，提交后新增一条记录

适用场景：同一客户重复下单时，无需重新填写全部信息。

## 相关文件
- `routes/kiwi_sales.py` - 销售订单、报表、导出与导入路由

## 相关链接
- [[architecture/overview]] - 系统架构总览
- [[modules/auth]] - 认证模块（用户隔离）
- [[modules/articles]] - 文章模块
- [[modules/overtime]] - 加班记录模块
- [[modules/expenses]] - 记账模块
- [[BUG_FIX_LESSONS]] - Bug 修复经验（含猕猴桃相关）
- [[guides/coding-standards]] - 编码规范
