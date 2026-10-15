# Prometheus 监控 + SkyWalking APM 搭建与告警配置

> 两套体系的定位分工（避免用错工具）：
>

| 维度 | Prometheus + Grafana | SkyWalking |
|---|---|---|
| 类型 | 指标监控（Metrics），黑盒采集 | 应用链路追踪（Tracing/APM），白盒探针 |
| 擅长 | 基础设施（CPU/内存/磁盘/网络）、通用指标、告警 | 单请求完整链路、调用拓扑、服务依赖、慢方法定位 |
| 数据 | 时序指标（counter/gauge/histogram） | Trace、Segment、Span + 派生指标 + 日志 |
| 部署 | Prometheus + exporters + Alertmanager + Grafana | OAP Server + Agent（Java/Python/Go/Node.js）+ UI |
| 典型用户 | SRE、运维、DBA | 开发、运维、性能分析 |

**结论**：生产环境两套都上——Prometheus 管"机器还活着吗"，SkyWalking 管"请求到底卡在哪"。
本仓库的 Echo 项目（Flask + SQLite）重点用 **SkyWalking Python Agent + Prometheus + node_exporter** 即可玩通全流程。

---

## 一、Prometheus 监控搭建

### 1.1 架构组件

```
┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│  exporters   │   │  Prometheus  │   │ Alertmanager │
│ node/mysql/  │──▶│    Server    │──▶│(分组/静默/抑制)│──▶ 邮件/钉钉/企微
│ blackbox     │   │ TSDB+Scraper │   └──────────────┘
└──────────────┘   └──────┬───────┘
                          │ rules 评估 + PromQL 查询
                          ▼
                  Grafana (可视化)
```

| 组件 | 作用 | 默认端口 |
|---|---|---|
| Prometheus Server | 定时抓取（scrape）指标、存储、PromQL 查询、规则评估 | 9090 |
| exporter | 把系统/软件指标转成 Prometheus 格式 | node 9100 / mysqld 9104 |
| Alertmanager | 接收告警，分组、抑制、静默、转发渠道 | 9093 |
| Grafana | 可视化面板、对接数据源 | 3000 |
| Pushgateway（可选） | 短任务/批任务指标推送 | 9091 |

### 1.2 安装 Prometheus Server

**Linux（服务器）**：

```bash
# 版本号以官网最新稳定版为准（2.x / 3.x 配置向下兼容）
wget https://github.com/prometheus/prometheus/releases/download/v2.53.0/prometheus-2.53.0.linux-amd64.tar.gz
tar zxvf prometheus-*.tar.gz && cd prometheus-*
./prometheus --config.file=prometheus.yml
```

**Windows（本地开发机，你的环境）**：

```powershell
# 下载 prometheus-*.windows-amd64.zip 解压后：
prometheus.exe --config.file=prometheus.yml --web.listen-address=0.0.0.0:9090
```

**Docker（生产推荐）**：

```bash
docker run -d --name prometheus -p 9090:9090 \
  -v /path/to/prometheus.yml:/etc/prometheus/prometheus.yml \
  prom/prometheus
```

访问 `http://localhost:9090` 看到 Graph 页面即成功。

### 1.3 主配置 prometheus.yml（核心概念：global / rule_files / alerting / scrape_configs）

```yaml
global:
  scrape_interval: 15s        # 全局抓取间隔
  evaluation_interval: 15s    # 规则评估间隔（告警检测频率）
  external_labels:
    monitor: 'prod'           # 多集群区分时加

rule_files:                   # 告警规则文件（第 2 章详述）
  - 'rules/*.yml'

alerting:
  alertmanagers:
    - static_configs:
        - targets: ['localhost:9093']

scrape_configs:
  - job_name: 'prometheus'                # 自监控
    static_configs:
      - targets: ['localhost:9090']

  - job_name: 'node'                       # 服务器基础指标（每台机器一个 exporter）
    static_configs:
      - targets: ['192.168.1.10:9100', '192.168.1.11:9100']
        labels:
          env: 'prod'                      # 给目标打标签，方便分组/过滤

  - job_name: 'mysql'
    static_configs:
      - targets: ['192.168.1.10:9104']

  - job_name: 'blackbox-http'             # 黑盒探测（URL 可达性/证书过期）
    metrics_path: /probe
    params:
      module: [http_2xx]
    static_configs:
      - targets:
          - 'http://example.com/api/health'
    relabel_configs:                       # 把探测目标写入 instance 标签
      - source_labels: [__address__]
        target_label: __param_target
      - source_labels: [__param_target]
        target_label: instance
      - target_label: __address__
        replacement: 127.0.0.1:9115        # blackbox_exporter 地址
```

**注意**：任何 exporter 挂了，Prometheus 只是停止采集，不会自己告警——必须在 rules 里对 `up == 0` 建规则。

### 1.4 常用 exporter 部署

| exporter | 作用 | 二进制/镜像 | Windows 可用 |
|---|---|---|---|
| node_exporter | CPU/内存/磁盘/网络/IO | prom/node-exporter | ✅（有 windows 版） |
| mysqld_exporter | MySQL 指标 | prom/mysqld-exporter | ✅ |
| postgres_exporter | PostgreSQL | prometheus-community 维护 | ✅ |
| blackbox_exporter | URL/TCP/ICMP 探测 | prom/blackbox-exporter | ✅ |
| cadvisor | 容器指标 | gcr.io/cadvisor | ❌（Linux 容器） |

```bash
# node_exporter（Linux）
wget https://github.com/prometheus/node_exporter/releases/download/v1.8.2/node_exporter-1.8.2.linux-amd64.tar.gz
tar zxvf node_exporter-* && cd node_exporter-*
./node_exporter            # 默认 :9100，curl http://localhost:9100/metrics 验证

# Windows node_exporter
node_exporter.exe --telemetry.addr=:9100
```

**验证**：`curl http://localhost:9100/metrics | head` 能看到一堆 `node_` 开头的指标即成功；随后去 Prometheus `Targets` 页面确认 `State=UP`。

### 1.5 PromQL 速查手册（监控必会，告警/看板全靠它）

| 需求 | PromQL |
|---|---|
| 节点是否采集正常 | `up{job="node"}` （0=挂，1=正常） |
| CPU 使用率 % | `100 - (avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)` |
| 内存使用率 % | `(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100` |
| 磁盘使用率 %（按盘） | `(node_filesystem_avail_bytes / node_filesystem_size_bytes) * 100` |
| 磁盘 IO 读写速率 | `rate(node_disk_read_bytes_total[5m])` / `rate(node_disk_written_bytes_total[5m])` |
| 网络收/发速率 B/s | `rate(node_network_receive_bytes_total[5m])` / `rate(node_network_transmit_bytes_total[5m])` |
| 负载/核数 | `node_load1` ；核数 `count(node_cpu_seconds_total{mode="system"})` |
| 请求 QPS（应用层） | `sum(rate(http_requests_total[1m]))` |
| 响应时间 P99 | `histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))` |
| 错误率 | `sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))` |

**三个核心函数**：`rate()`（每秒变化率）、`increase()`（区间增量，用于 count 类计数报警）、`histogram_quantile()`（分位数）。

### 1.6 Grafana 可视化

```bash
docker run -d --name grafana -p 3000:3000 --restart=always grafana/grafana
# 默认账号 admin / admin（首登强制改密）
```

配置步骤：

1. **Configuration → Data sources → Add**：选 Prometheus，URL 填 `http://localhost:9090`，Save & Test
2. **导入现成 Dashboard**（比从零画面板高效 10 倍）：Dashboards → Import → 输入官方社区 ID
   - `1860` Node Exporter Full（Linux 服务器全指标）
   - `8919` Node Exporter Full（备选）
   - `7362` MySQL Overview（DB 指标）
3. **画自己的面板**：Panel → Metrics 里写 PromQL → 选图表类型 → Variables 里加实例下拉框（`label_values(node_cpu_seconds_total, instance)`）
4. **看板时间轴对齐压测**：右上角时间选择器勾选 refresh，压测时直接观察曲线的"肩部"变化

### 1.7 常见坑速查

- 指标没有值 → 先 `curl exporter:port/metrics` 看进程是否活着，再查 Targets 页
- 端口不通 → Windows 防火墙放行 9090/9100/3000；服务器安全组放行
- 时间戳不齐 → NTP 同步！监控数据乱序是最大的隐性坑
- 告警不触发 but 面板有值 → 检查 `evaluation_interval` 和 `for` 持续时间设置

---

## 二、Prometheus 告警设置

### 2.1 告警规则文件 rules/node.yml（rule_files 引用的就是它）

```yaml
groups:
  - name: node-alerts
    rules:
      - alert: NodeDown
        expr: up{job="node"} == 0
        for: 1m                    # 持续 1 分钟才触发，过滤瞬时抖动
        labels:
          severity: critical
        annotations:
          summary: "节点 {{ $labels.instance }} 不可达"
          description: "节点 {{ $labels.instance }} 已超过 1 分钟无法采集，请检查进程/网络/防火墙"

      - alert: NodeHighCpu
        expr: 100 - (avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100) > 85
        for: 5m                    # 持续 5 分钟，避免部署瞬间误报
        labels:
          severity: warning
        annotations:
          summary: "{{ $labels.instance }} CPU 使用率过高"
          description: "当前 {{ $value | humanizePercentage }}，持续超过 85% 达 5 分钟"

      - alert: NodeHighMemory
        expr: (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100 > 85
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "{{ $labels.instance }} 内存使用率过高"
          description: "当前 {{ $value | humanizePercentage }}，逼近 OOM 风险，检查是否有泄漏"

      - alert: NodeDiskAlmostFull
        expr: (node_filesystem_avail_bytes{mountpoint!~"/boot.*|/run.*"} / node_filesystem_size_bytes{mountpoint!~"/boot.*|/run.*"}) * 100 < 10
        for: 10m
        labels:
          severity: critical
        annotations:
          summary: "{{ $labels.instance }} {{ $labels.mountpoint }} 剩余空间不足 10%"
          description: "磁盘将满会导致写入失败，请清理或扩容"

      - alert: NodeLoad5High
        expr: node_load5 > count(node_cpu_seconds_total{mode="system"}) * 0.8
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "{{ $labels.instance }} 负载过高"
          description: "5 分钟负载 {{ $value }}，超过核数的 80%"
```

**规则要素**：`expr`（触发条件表达式） + `for`（持续多久才算）+ `labels`（带进告警的分级/环境标签） + `annotations`（`{{ $labels }}` / `{{ $value }}` 模板变量）。

**验证规则**：`curl 'http://localhost:9090/api/v1/rules'` 或 UI → Status → Rules 看规则是否加载、是否有触发状态。

### 2.2 Alertmanager 配置 alertmanager.yml（路由分组 + 渠道）

```yaml
global:
  smtp_smarthost: 'smtp.example.com:587'
  smtp_from: 'alert@example.com'
  smtp_auth_username: 'alert@example.com'
  smtp_auth_password: 'xxxxxx'
  smtp_require_tls: true

route:                                    # 根路由：从下往上匹配优先
  group_by: ['alertname', 'instance']     # 告警分组键（相同键放一条通知里）
  group_wait: 30s                         # 分组后等待，收集同类告警
  group_interval: 5m                      # 同一组重复评估间隔
  repeat_interval: 4h                     # 已通知过的告警，最少隔多久再通知
  receiver: 'email'                       # 默认接收者
  routes:                                 # 子路由按 severity 分渠道
    - matchers:
        - severity=critical
      receiver: 'webhook-dingtalk'        # 严重告警走钉钉（带人 @）
    - matchers:
        - severity=warning
      receiver: 'email'

receivers:
  - name: 'email'
    email_configs:
      - to: 'ops@example.com'
  - name: 'webhook-dingtalk'
    webhook_configs:
      - url: 'http://127.0.0.1:8060/dingtalk/ops/send'   # prometheus-webhook-dingtalk 转发器
        send_resolved: true               # 恢复时也通知，闭环
```

```bash
# Alertmanager 启动
./alertmanager --config.file=alertmanager.yml
# 校验配置
./promtool check config prometheus.yml
./amtool check-config alertmanager.yml
```

### 2.3 告警渠道：邮件 / 钉钉 / 企业微信 / 飞书

Alertmanager 原生只内置 `email`、`webhook`、`slack`、`pagerduty` 等。国内即时通知的通用套路：

> **Alertmanager → webhook → 转发器 → 钉钉/企微机器人**

开源转发器：`prometheus-webhook-dingtalk`（钉钉）、`alertmanager-webhook-workwx`（企微）。配置钉钉群机器人后拿到 webhook 地址，转发器抛几个环境变量即可：

```bash
# 钉钉自定义机器人 webhook（群里 设置→机器人→自定义→加签/关键词）
REGISTERED_DINGTALK=ops_alert=https://oapi.dingtalk.com/robot/send?access_token=xxxx \
  prometheus-webhook-dingtalk \
  --ding.profile=ops_alert --ding.template=default
```

（若不想引入额外进程：写一个 20 行的 Flask/Python webhook 接收 Alertmanager JSON，转成钉钉/企微消息格式 POST 出去即可，道理一样。）

### 2.4 一键全栈 docker-compose（Prometheus + Alertmanager + Grafana + node_exporter）

```yaml
version: '3.8'
services:
  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    volumes:
      - ./prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./rules:/etc/prometheus/rules:ro
      - prom-data:/prometheus
    ports: ['9090:9090']

  alertmanager:
    image: prom/alertmanager:latest
    container_name: alertmanager
    volumes:
      - ./alertmanager.yml:/etc/alertmanager/alertmanager.yml:ro
    ports: ['9093:9093']

  node-exporter:
    image: prom/node-exporter:latest
    container_name: node-exporter
    network_mode: host          # 采集宿主机指标必需 host 网络
    # Windows 下用二进制 node_exporter.exe 代替本服务

  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    ports: ['3000:3000']
    volumes:
      - grafana-data:/var/lib/grafana

volumes:
  prom-data:
  grafana-data:
```

```bash
docker compose up -d
```

---

## 三、SkyWalking 搭建（APM 链路监控）

### 3.1 架构

```
┌───────────┐  gRPC 11800   ┌─────────────┐  ┌──────────┐
│ Agent 探针 │──────────────▶│ OAP Server  │──▶│  存储     │ H2(演示)/ES/MySQL
│ Java/Python│  指标+追踪     │ (分析/聚合)   │  └──────────┘
└───────────┘               └──────┬──────┘
            REST 12800（查询/告警）  │
                                   ▼
                             SkyWalking UI :8080
```

| 组件 | 作用 | 端口 |
|---|---|---|
| Agent | 打入应用进程，自动采集 Trace/指标（无侵入字节码/钩子） | — |
| OAP Server | 接收、聚合、分析、报警规则评估 | gRPC 11800，HTTP 12800 |
| UI | 拓扑图、链路、看板、告警页 | 8080 |
| 存储 | 默认 H2（演示）；生产 ES / MySQL | — |

SkyWalking **指标免埋点**：只要运行 SkyWalking Python/Java 等官方 Agent，HTTP 请求、DB 操作、Redis 调用、异常自动被记录成 Trace 和 Service Metrics，无需一行业务代码改动。

### 3.2 Docker Compose 安装（OAP + UI）

**演示环境（H2 内存存储，重启丢数据）**：

```yaml
version: '3.8'
services:
  oap:
    image: apache/skywalking-oap-server:9.7.0     # 版本以官方最新为准
    container_name: skywalking-oap
    ports:
      - "11800:11800"    # Agent gRPC 接入
      - "12800:12800"    # UI/告警查询
    environment:
      SW_STORAGE: h2
      SW_STORAGE_H2_URL: jdbc:h2:mem:skywalking-oap-db;DB_CLOSE_DELAY=-1
    restart: always

  ui:
    image: apache/skywalking-ui:9.7.0
    container_name: skywalking-ui
    ports:
      - "8080:8080"
    environment:
      SW_OAP_ADDRESS: http://oap:12800
    depends_on:
      - oap
    restart: always
```

**生产环境存储换成 MySQL**（OAP 停止后再迁移，数据不丢）：

```yaml
    environment:
      SW_STORAGE: mysql
      SW_JDBC_URL: jdbc:mysql://your-mysql:3306/skywalking?useUnicode=true&characterEncoding=UTF-8
      SW_DATA_SOURCE_USER: root
      SW_DATA_SOURCE_PASSWORD: 'yourpass'
```

```bash
docker compose up -d
# 访问 http://localhost:8080 出现 SkyWalking UI 即成功
```

### 3.3 Java Agent 接入（一行参数，适用于 Java 服务）

```bash
wget https://dlcdn.apache.org/skywalking/java-agent/latest/apache-skywalking-java-agent-*.tgz
tar zxvf apache-skywalking-java-agent-*.tgz   # 解压出 skywalking-agent 目录

# 启动时挂载 agent
java -javaagent:/path/to/skywalking-agent.jar \
     -Dskywalking.agent.service_name=order-service \
     -Dskywalking.collector.backend_service=127.0.0.1:11800 \
     -jar app.jar
```

### 3.4 Python Agent 接入（Echo 项目实际实现 → Flask）

SkyWalking Python Agent（sw-python）pip 一行安装：

```bash
pip install apache-skywalking    # requirements.txt 已锁定 apache-skywalking==1.3.0
# Flask 场景装带插件的完整版：
pip install 'apache-skywalking[flask]'
```

Echo 的 `app.py` 自 v2.6.9 起在 `if __name__ == '__main__':` 内采用**条件加载**：
先探测 OAP 是否在线，collector 未运行时**根本不加载 agent**，避免后台线程
`Connection refused` 错误刷屏、看起来像「启动失败」：

```python
# 位于 if __name__ == '__main__': 内、init_db()/create_app()（即 Flask app 创建）之前
# 1) 端口保护：5001 已被监听 → 提示「Echo 已在运行」并退出
# 2) 探测 OAP（默认 127.0.0.1:11800，可用 SKYWALKING_BACKEND 覆盖）
# 3) 仅当强制启用或 OAP 可达时才启动 agent：
from skywalking import agent, config
config.init(
    agent_collector_backend_services='127.0.0.1:11800',  # OAP gRPC 地址
    agent_name='echo-knowledge-base',                     # 拓扑图里的服务名
    agent_instance_name='echo-5001',
)
agent.start()          # 此时 Flask app 尚未创建，插件可正常插桩
# OAP 不在线 → 跳过以上代码，业务零影响、控制台零报错
```

**环境变量开关**：

| 变量 | 说明 |
|---|---|
| `SKYWALKING_ENABLED=0` | 强制禁用（不加载 agent） |
| `SKYWALKING_ENABLED=1` | 强制启用（跳过探测） |
| `SKYWALKING_BACKEND` | OAP gRPC 地址，默认 `127.0.0.1:11800` |

开启后无需改任何业务代码，SkyWalking 会自动记录：每条 HTTP 请求的完整链路、SQLite/SQL 执行耗时、Redis 调用、未捕获异常、响应时间/吞吐/成功率看板。

**填坑提示**：agent.start() 必须在 Flask app 创建之前（Echo 放在 `__main__` 开头，`pytest` 导入 `app` 模块不受影响）；OAP 未启动时 Echo 直接不加载 agent（而不是加载后报错）；启动阶段异常会追加写入 `temp/startup_error.log`；采集端口 gRPC 11800 用 TCP，UI 端口 8080 用 TCP，别被防火墙挡住。

### 3.5 UI 使用（看什么、怎么定位慢请求）

| 页面 | 用途 |
|---|---|
| **General → Service** 拓扑图 | 一眼看出服务间依赖，谁在给谁发请求、谁最热 |
| **Trace 追踪** | 按耗时/关键字查单条请求的完整链路；慢请求点进去看 **每个 Span 的耗时 + DB 语句**，直接定位"时间花在哪个 SQL" |
| **Dashboard 服务看板** | 服务级 P50/P95/P99 响应时间、成功率和吞吐（内置 cpm / Apdex / SLA 指标） |
| **Database 指标** | 每条 SQL 的调用次数与耗时排行榜，找慢 SQL 比手撸 EXPLAIN 快捷 |
| **Alarm** 页 | 已触发的告警记录 |

**日常排障动作**：拓扑图点慢服务 → Trace 过滤 `duration > 1000` → 展开最慢的 Span 看 SQL → 回代码改索引/缓存 → 重测对比 P99。

---

## 四、SkyWalking 告警设置

### 4.1 告警规则配置文件（OAP 挂载 `config/alarm-settings.yml`）

```yaml
rules:
  # 服务响应时间：最近 10 分钟内，超过 1000ms 的次数 ≥ 3 次 → 告警
  service_resp_time_rule:
    metrics-name: service_resp_time
    op: ">="
    threshold: 1000
    period: 10          # 统计窗口分钟数
    count: 3            # 窗口内命中次数
    silence-period: 5   # 触发后静默 5 分钟（防刷屏）
    message: 服务 [{name}] 响应时间最近 {period} 分钟内有 {count} 次超过 {threshold}ms

  # 服务可用性 SLA：最近 10 分钟内低于 80% 达 2 次 → 告警
  service_sla_rule:
    metrics-name: service_sla
    op: "<="
    threshold: 8000      # SLA 指标单位是万分比，8000 = 80%
    period: 10
    count: 2
    silence-period: 5
    message: 服务 [{name}] 最近 {period} 分钟可用性低于 80%

  # 服务成功率：低于 60% 时告警（5 分钟内 1 次就告）
  service_success_rate_rule:
    metrics-name: service_success_rate
    op: "<"
    threshold: 6000      # 万分比
    period: 5
    count: 1
    message: 服务 [{name}] 成功率低于 60%，请立即排查

  # 慢 SQL：单条 SQL 平均耗时 > 200ms 告警
  database_access_sla_rule:
    metrics-name: database_access_sla
    op: "<="
    threshold: 9900
    period: 5
    count: 3
    message: 数据库访问 [database] SLA 低于 99%，疑似慢 SQL

webhooks:                # 告警推送地址（可以多个）
  - http://127.0.0.1:5050/alert
  - http://your-alertcenter.example.com/skywalking
```

挂载方式（Docker）：

```yaml
  oap:
    volumes:
      - ./alarm-settings.yml:/skywalking/config/alarm-settings.yml:ro
```

修改后重启 OAP 生效；右上角 UI 的 **Alarm** 页能看到规则与触发历史。

### 4.2 告警 webhook 集成（SkyWalking → 钉钉/企微/自有系统）

SkyWalking 触发告警后向 `webhooks` 里的每个 URL POST 如下 JSON（原样透传，你只需做格式转换）：

```json
{
  "scopeId": 1,
  "scope": "SERVICE",
  "name": "echo-app",
  "id0": "xxx.xxx.xxx",
  "id1": "",
  "ruleName": "service_resp_time_rule",
  "alarmMessage": "服务 [echo-app] 响应时间最近 10 分钟内有 3 次超过 1000ms",
  "startTime": 1600000000000,
  "tags": []
}
```

对接钉钉群机器人的最小转发器（Flask，约 30 行）：

```python
# dingtalk_alert.py — 接收 SkyWalking 告警 → 转发钉钉机器人
from flask import Flask, request
import requests

app = Flask(__name__)
DINGTALK_URL = "https://oapi.dingtalk.com/robot/send?access_token=你的TOKEN"

@app.post("/alert")
def alert():
    body = request.get_json()
    msg = f"**[SkyWalking 告警]** {body.get('scope')} / {body.get('name')}\n" \
          f"> 规则: {body.get('ruleName')}\n> 内容: {body.get('alarmMessage')}\n" \
          f"> 时间: {body.get('startTime', '')}"
    requests.post(DINGTALK_URL, json={
        "msgtype": "markdown",
        "markdown": {"title": "SkyWalking 告警", "text": msg},
    })
    return {"code": 0}

if __name__ == "__main__":
    app.run(port=5050)   # 与 alarm-settings.yml 的 webhook 地址对应
```

---

## 五、两套系统联动与分工总结

```
Prometheus（黑盒·基础设施）                 SkyWalking（白盒·应用链路）
────────────────────────                  ────────────────────────
NodeDown / CPU / 内存 / 磁盘 /            服务响应时间 / SLA / 成功率 /
网络带宽 / MySQL exporter / 黑盒 URL     慢 SQL / 异常 / 调用拓扑
        │                                         │
    Alertmanager ◀── webhook ────  自定义转发器 ──▶ 钉钉/企业微信/飞书
```

- **一个故障的完整故事**：Prometheus 先报"节点 CPU 95%" → 登录 SkyWalking 看拓扑和 Trace，发现是订单服务某接口 P99 飙到 5s → 点开 Trace 定位到一次慢 SQL → 修索引 → 重启 agent 采集，P99 回落，两边曲线同时验证效果。
- **告警分级建议**：`critical`（宕机/磁盘满/成功率低 → 电话+钉钉+邮件）与 `warning`（CPU/内存/容量预警告 → 钉钉+邮件）分开路由，避免告警疲劳。

---

## 六、在 Echo 项目（Flask + SQLite）的落地清单

- [ ] Prometheus + node_exporter 起来，`up` 与 CPU/内存面板正常
- [ ] prometheus.yml 加 `rules/node.yml`，Alertmanager 配好钉钉 webhook，手动 kill 一个 exporter 验证告警真的到达手机
- [ ] `pip install 'apache-skywalking[flask]'`，按 3.4 接入 agent，重启 `python app.py`
- [ ] UI :8080 的 Service 页出现 `echo-app`，拓扑/链路/Dashboard 有数据
- [ ] 用 `ab -n 2000 -c 100 http://127.0.0.1:5001/api/...` 压一把，看 UI 里 P99 和 CPU 曲线的联动
- [ ] alarm-settings.yml 配响应时间/SLA 两条规则，压出一次告警，验证钉钉收到
- [ ] 沉淀结论到性能学习路线文档的"定制实践线"，闭环

---

## 参考

- Prometheus 官方文档：https://prometheus.io/docs
- Prometheus 告警最佳实践：https://prometheus.io/docs/alerting/latest/alerting_rules/
- Alertmanager 配置：https://prometheus.io/docs/alerting/latest/configuration/
- Grafana Dashboards 市场（搜 1860/7362/8919 ID）：https://grafana.com/grafana/dashboards
- SkyWalking 官方文档：https://skywalking.apache.org/docs/
- sw-python（Python Agent）：https://github.com/apache/skywalking-python
- 中文社区：skywalking 中文官方文档仓库 / 官方公众号