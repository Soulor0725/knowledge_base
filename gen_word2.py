# -*- coding: utf-8 -*-
"""
生成华为云 ELB + Nginx 优雅停机方案 Word 文档
"""
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

doc = Document()

# ---- 全局字体 ----
style = doc.styles['Normal']
style.font.name = '微软雅黑'
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')


def set_cell_bg(cell, color_hex):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), color_hex)
    tc_pr.append(shd)


def add_heading(text, level=1):
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.name = '微软雅黑'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
    return h


def add_para(text, bold=False, size=10.5):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.name = '微软雅黑'
    r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
    r.font.size = Pt(size)
    r.bold = bold
    return p


def add_code(text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.5)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run(text)
    r.font.name = 'Consolas'
    r._element.rPr.rFonts.set(qn('w:eastAsia'), 'Consolas')
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), 'F2F2F2')
    pPr.append(shd)
    return p


def add_bullet(text, level=0):
    style_name = 'List Bullet' if level == 0 else 'List Bullet 2'
    p = doc.add_paragraph(text, style=style_name)
    for run in p.runs:
        run.font.name = '微软雅黑'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        run.font.size = Pt(10.5)
    return p


def add_table(headers, rows):
    t = doc.add_table(rows=1 + len(rows), cols=len(headers))
    t.style = 'Light Grid Accent 1'
    t.autofit = True
    for i, h in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ''
        p = cell.paragraphs[0]
        r = p.add_run(h)
        r.bold = True
        r.font.name = '微软雅黑'
        r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        r.font.size = Pt(10)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        set_cell_bg(cell, '1F3A5F')
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    for row_idx, row in enumerate(rows):
        for col_idx, val in enumerate(row):
            cell = t.rows[row_idx + 1].cells[col_idx]
            cell.text = ''
            p = cell.paragraphs[0]
            r = p.add_run(str(val))
            r.font.name = '微软雅黑'
            r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
            r.font.size = Pt(9.5)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    return t


# ==================== 封面 ====================
title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = title.add_run('华为云 ELB + Nginx 优雅停机方案')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(24)
r.bold = True
r.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)

sub = doc.add_paragraph()
sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = sub.add_run('架构：华为云 ELB → Nginx → 应用集群')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(13)
r.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

meta = doc.add_paragraph()
meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = meta.add_run('运维手册 · 2026-10-20')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(10)
r.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

doc.add_page_break()

# ==================== 目录 ====================
add_heading('目录', 1)
toc_items = [
    '一、架构与停机报错原理',
    '二、ELB 健康检查机制详解',
    '三、让 ELB 快速感知 Nginx 下线（调参）',
    '四、Nginx 侧配合配置',
    '五、正确停机流程（推荐操作）',
    '六、上线流程（反向顺序）',
    '七、健康检查异常排查清单',
    '八、推荐参数速查表',
    '九、一键停机脚本',
]
for item in toc_items:
    p = doc.add_paragraph(item)
    for run in p.runs:
        run.font.name = '微软雅黑'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        run.font.size = Pt(11)

doc.add_page_break()

# ==================== 第一章 ====================
add_heading('一、架构与停机报错原理', 1)

add_para('生产架构：华为云 ELB → Nginx → 3 台应用', bold=True)

add_code("""
        ┌──────────────────┐
   用户 → │  华为云 ELB      │
          └──────────────────┘
                   │
                   ↓
          ┌──────────────────┐
          │  Nginx  (待维护)  │
          └──────────────────┘
                   │
         ┌─────────┼─────────┐
         ↓         ↓         ↓
      应用1      应用2      应用3
""")

add_heading('1.1 停机报错的根因', 2)
add_para('当你直接停 Nginx 时：')
add_bullet('Nginx 进程已退出，无法接收新连接')
add_bullet('但 ELB 的健康检查还没检测到失败（默认 15 秒才下线）')
add_bullet('ELB 继续把新流量转发到已死的 Nginx')
add_bullet('客户端收到 502 Bad Gateway 或 504 Gateway Time-out')
add_bullet('重试又加重故障，形成雪崩')

add_para('核心矛盾：停机瞬间 vs ELB 健康检查收敛时间', bold=True)

# ==================== 第二章 ====================
add_heading('二、ELB 健康检查机制详解', 1)

add_para('ELB 通过"健康检查"自动感知后端 Nginx 存活状态，无需人工干预。', bold=True)

add_heading('2.1 健康检查工作原理', 2)
add_code("""
ELB 每 N 秒向后端 Nginx 发起探测请求
       ↓
   探测成功？ ──── 是 ──→ 累计成功次数
       │                    ↓
       │              达到"正常阈值" → 状态 = 正常 → 转发流量
       │
       └── 否 ──→ 累计失败次数
                     ↓
              达到"异常阈值" → 状态 = 异常 → 停止转发
""")

add_heading('2.2 5 个关键参数', 2)
add_table(
    ['参数', '默认值', '作用', '取值范围'],
    [
        ['检查间隔', '5 秒', '两次探测的时间间隔', '1-50 秒'],
        ['超时时间', '3 秒', '单次探测的最长等待时间', '1-50 秒'],
        ['正常阈值', '3 次', '连续成功几次判健康', '1-10 次'],
        ['异常阈值', '3 次', '连续失败几次判下线', '1-10 次'],
        ['检查端口/路径', '同业务端口', '探测的端口和 URL', '-'],
    ]
)

add_para('停机报错等待时间 = 检查间隔 × 异常阈值 = 5s × 3 = 15 秒', bold=True)

add_heading('2.3 健康状态含义', 2)
add_table(
    ['状态码', '中文', '含义'],
    [
        ['ONLINE', '正常', 'Nginx 健康，ELB 正在转发流量'],
        ['OFFLINE', '异常', 'Nginx 已下线，ELB 不再转发'],
        ['INITIAL', '初始化中', '刚开启健康检查，还没数据'],
        ['UNKNOWN', '未知', '没关联监听器或未关联 ECS'],
        ['NO_MONITOR', '未监控', '没开启健康检查'],
    ]
)

# ==================== 第三章 ====================
add_heading('三、让 ELB 快速感知 Nginx 下线', 1)

add_heading('3.1 方案 1：缩短健康检查参数（推荐）', 2)
add_para('在控制台 → 弹性负载均衡 → 后端服务器组 → 配置健康检查，调整为：')
add_table(
    ['参数', '原值', '建议值', '效果'],
    [
        ['检查间隔', '5 秒', '3 秒', '探测更频繁'],
        ['超时时间', '3 秒', '2 秒', '失败判定更快'],
        ['异常阈值', '3 次', '2 次', '下线判定更快'],
        ['正常阈值', '3 次', '3 次', '保持不变'],
    ]
)

add_para('下线检测时间 = 3s × 2 = 6 秒（原 15 秒，提速 60%）', bold=True)

add_para('⚠ 注意：阈值太敏感会造成"抖动"，网络波动一次就被误摘。生产环境建议异常阈值 ≥ 2。', bold=False)

add_heading('3.2 方案 2：使用 TCP 健康检查（最简单）', 2)
add_code("""协议：TCP
端口：80（Nginx 监听端口）
检查路径：-（TCP 不需要）
返回码：-（TCP 不需要）""")

add_bullet('只探测端口是否活着，不请求业务')
add_bullet('最快、开销最小')
add_bullet('不会因为业务超时误判')
add_bullet('缺点：无法感知 Nginx 内部业务是否可用')

add_heading('3.3 方案 3：HTTP + 独立健康端点（推荐业务检测）', 2)
add_para('配置专门的轻量级健康端点，不依赖上游应用：')
add_code("""ELB 配置：
  协议：HTTP
  端口：80
  路径：/nginx-health
  方法：GET（或 HEAD）
  返回码：200""")

# ==================== 第四章 ====================
add_heading('四、Nginx 侧配合配置', 1)

add_para('关键：提供独立的健康端点，不走 upstream，不依赖应用集群。', bold=True)

add_code("""server {
    listen 80;
    server_name _;

    # ELB 健康检查专用（轻量，不依赖上游）
    location = /nginx-health {
        access_log off;
        default_type text/plain;
        return 200 "nginx alive\\n";
    }

    # 业务流量
    location / {
        proxy_pass http://backend;
        proxy_connect_timeout 3s;
        proxy_read_timeout 30s;
        proxy_send_timeout 30s;
    }
}

upstream backend {
    least_conn;
    keepalive 32;
    keepalive_timeout 30s;
    keepalive_requests 100;
    server 10.0.0.11:8080 max_fails=3 fail_timeout=30s;
    server 10.0.0.12:8080 max_fails=3 fail_timeout=30s;
    server 10.0.0.13:8080 max_fails=3 fail_timeout=30s;

    connect_timeout 3s;
    read_timeout 30s;
}""")

add_heading('4.1 stub_status 用于观察连接数', 2)
add_code("""location /stub_status {
    stub_status;
    access_log off;
    allow 127.0.0.1;
    deny all;
}""")

add_para('停机前用 `curl http://127.0.0.1/stub_status` 观察 Active connections 归零。')

# ==================== 第五章 ====================
add_heading('五、正确停机流程（推荐操作）', 1)

add_para('先摘 ELB → 等收敛 → 优雅停止 Nginx → 停应用', bold=True)

add_heading('5.1 手动停机流程（生产推荐）', 2)

add_para('Step 1：从 ELB 手动摘除 Nginx 节点', bold=True)
add_code("""华为云控制台 → 弹性负载均衡 → 实例列表
  → 找到 ELB 实例 → 后端服务器组
    → 后端服务器列表 → 找到目标 Nginx
      → 编辑 → 权重改为 0
      （或直接移除该后端服务器）""")

add_para('Step 2：等待 ELB 收敛', bold=True)
add_code("""sleep 30   # 等待 30 秒（或健康检查间隔 × 3）

# 或者观察 Nginx 活跃连接归零
watch -n1 "curl -s http://127.0.0.1/stub_status"
# 看到 Active connections: 0 再继续""")

add_para('Step 3：优雅停止 Nginx', bold=True)
add_code("""nginx -s quit     # 优雅停止，等待现有请求处理完

# 观察日志确认停止
tail -f /var/log/nginx/error.log
# 看到 "signal 17 (SIGCHLD) received" 即为正常退出""")

add_para('Step 4：停止应用', bold=True)
add_code("""systemctl stop your-app""")

add_heading('5.2 停机时序图', 2)
add_code("""
时间轴 →
────┬────┬────┬────┬────┬────┬────
   T0   T1   T2   T3   T4   T5

T0: 从 ELB 摘除 Nginx（权重改 0）
T1: 等 30 秒（ELB 健康检查收敛）
T2: 观察 stub_status，Active connections 归零
T3: nginx -s quit 优雅停止
T4: 确认 Nginx 进程已退出
T5: 停止应用
""")

# ==================== 第六章 ====================
add_heading('六、上线流程（反向顺序）', 1)

add_code("""Step 1: 启动应用
  systemctl start your-app

Step 2: 验证应用健康
  curl http://127.0.0.1:8080/health

Step 3: 启动 Nginx
  nginx

Step 4: 验证 Nginx 健康
  curl http://127.0.0.1:80/nginx-health
  ss -lntp | grep nginx

Step 5: 加回 ELB（权重改回 100）
  控制台 → ELB → 后端服务器 → 编辑 → 权重 100

Step 6: 等待健康检查通过，ELB 自动接入流量
  控制台查看健康状态变为正常状态
""")

# ==================== 第七章 ====================
add_heading('七、健康检查异常排查清单', 1)

add_para('如果 ELB 一直显示"异常"或"未知"，按顺序排查：', bold=True)

add_table(
    ['#', '排查项', '命令/操作'],
    [
        ['1', '安全组是否放行 100.125.0.0/16', '检查 ECS 安全组入方向规则'],
        ['2', 'Nginx 是否监听健康检查端口', 'ss -lntp | grep :80'],
        ['3', '健康检查路径是否返回 200', 'curl -I http://127.0.0.1:80/nginx-health'],
        ['4', '默认路由是否指向网关', 'ip route 查看默认路由'],
        ['5', '/etc/hosts.deny 是否屏蔽 100.125.0.0/16', 'cat /etc/hosts.deny'],
        ['6', 'iptables 是否放通', 'iptables -L -n | grep 100.125'],
        ['7', '后端服务器组是否关联监听器', '控制台 → 监听器 → 后端服务器组'],
        ['8', 'Nginx 机器负载是否过高', '云监控 → CPU/内存/连接数'],
    ]
)

add_para('特别注意：共享型 ELB 转发的流量源 IP 会被转换为 100.125.0.0/16，后端安全组必须放通此网段。', bold=True)

# ==================== 第八章 ====================
add_heading('八、推荐参数速查表', 1)

add_table(
    ['场景', '检查间隔', '超时', '异常阈值', '下线时间', '适用'],
    [
        ['生产稳定', '5s', '3s', '3 次', '15s', '业务波动大'],
        ['生产快速摘除', '3s', '2s', '2 次', '6s', '⭐ 推荐'],
        ['测试环境', '5s', '3s', '2 次', '10s', '开发调试'],
        ['抖动敏感', '10s', '5s', '3 次', '30s', '网络不稳定'],
    ]
)

add_para('推荐配置：检查间隔 3s + 超时 2s + 异常阈值 2 次 = 6 秒下线', bold=True)

# ==================== 第九章 ====================
add_heading('九、一键停机脚本', 1)

add_para('参考脚本（需替换实际 ID 和路径）：', bold=True)
add_code("""#!/bin/bash
# graceful_stop.sh - 华为云 ELB + Nginx 优雅停机
# 使用前请替换下方变量

set -e

# ===== 配置区 =====
ELB_ID="lb-xxxxxxxx"             # ELB 实例 ID
POOL_ID="pool-xxxxxxxx"          # 后端服务器组 ID
MEMBER_ID="member-xxxxxxxx"      # 要停机的 Nginx 成员 ID
NGINX_BIN="/usr/local/nginx/sbin/nginx"
NGINX_STUB="http://127.0.0.1/stub_status"
DRAIN_WAIT=30                    # 等待 ELB 收敛秒数

# ===== Step 1: 从 ELB 摘除节点 =====
echo "[Step 1/4] 从 ELB 摘除节点..."
huaweicloudcli elb update-member \\
  --project-id <你的项目ID> \\
  --member-id $MEMBER_ID \\
  --weight 0

# ===== Step 2: 等待 ELB 收敛 =====
echo "[Step 2/4] 等待 ELB 健康检查收敛 (${DRAIN_WAIT}秒)..."
sleep $DRAIN_WAIT

# ===== Step 3: 检查 Nginx 连接数 =====
echo "[Step 3/4] 检查 Nginx 活跃连接数..."
while true; do
    active=$(curl -s $NGINX_STUB | grep "Active connections" | awk '{print $3}')
    echo "  当前活跃连接: $active"
    if [ "$active" -le 1 ] 2>/dev/null; then
        echo "  ✅ 连接已清空，可以停止"
        break
    fi
    sleep 3
done

# ===== Step 4: 优雅停止 Nginx =====
echo "[Step 4/4] 优雅停止 Nginx..."
$NGINX_BIN -s quit

# ===== 确认停止 =====
for i in {1..10}; do
    if ! pgrep -x nginx > /dev/null; then
        echo "✅ Nginx 已停止"
        break
    fi
    sleep 1
done

echo "================================"
echo "停机完成，可继续停止应用"
echo "================================""")

# 结尾
doc.add_paragraph()
end = doc.add_paragraph()
end.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = end.add_run('— 完 —')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(11)
r.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

# 保存
out_path = r'E:\trae_projects\knowledge_base\华为云ELB_Nginx优雅停机方案.docx'
doc.save(out_path)
print(f'Done: {out_path}')
