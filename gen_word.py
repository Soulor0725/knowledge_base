# -*- coding: utf-8 -*-
"""
生成 Nginx 负载均衡与探活配置总结 Word 文档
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
    """添加代码块：等宽字体 + 灰色底纹"""
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.5)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run(text)
    r.font.name = 'Consolas'
    r._element.rPr.rFonts.set(qn('w:eastAsia'), 'Consolas')
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    # 段落底纹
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
    # 表头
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
    # 数据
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
r = title.add_run('Nginx 负载均衡与探活配置总结')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(24)
r.bold = True
r.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)

sub = doc.add_paragraph()
sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = sub.add_run('最小连接数 · stub_status 状态页 · 主动健康检查')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(12)
r.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

meta = doc.add_paragraph()
meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = meta.add_run('2026-10-20')
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
r.font.size = Pt(10)
r.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

doc.add_page_break()

# ==================== 目录（手动列出） ====================
add_heading('目录', 1)
toc_items = [
    '一、Nginx 最少连接数（least_conn）负载均衡',
    '二、stub_status 状态页配置与排查',
    '三、ngx_http_upstream_check_module 主动健康检查模块',
    '四、方案对比与选型建议',
    '五、常见问题速查',
]
for item in toc_items:
    p = doc.add_paragraph(item)
    for run in p.runs:
        run.font.name = '微软雅黑'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        run.font.size = Pt(11)

doc.add_page_break()

# ==================== 第一章 ====================
add_heading('一、Nginx 最少连接数（least_conn）负载均衡', 1)

add_para('核心作用：把请求优先转发给当前活跃连接数最少的后端服务器，适合后端请求耗时差异较大的场景。', bold=True)

add_heading('1.1 基础配置', 2)
add_code("""upstream backend_server {
    least_conn;            # 启用最少连接算法
    server 192.168.1.10:8001 weight=5 max_fails=3 fail_timeout=30s;
    server 192.168.1.11:8001 weight=5 max_fails=3 fail_timeout=30s;
    server 192.168.1.12:8001 backup;   # 备用节点
    keepalive 32;               # 长连接池，强烈推荐
}

server {
    listen 80;
    server_name example.com;

    location / {
        proxy_pass http://backend_server;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}""")

add_para('配置完成后执行校验与重载：', bold=False)
add_code("nginx -t && nginx -s reload")

add_heading('1.2 upstream 关键参数', 2)
add_table(
    ['参数', '含义', '默认值'],
    [
        ['weight', '权重，值越高分配越多流量', '1'],
        ['max_fails', '判定失败的最大请求数', '1'],
        ['fail_timeout', '失败保护期（同时是重试间隔）', '10s'],
        ['backup', '仅当所有主节点不可用时才转发', '-'],
        ['down', '手动下线该节点', '-'],
        ['keepalive', '每个 worker 到 upstream 的空闲长连接数', '0'],
    ]
)

add_heading('1.3 各负载均衡算法对比', 2)
add_table(
    ['算法', '指令', '特点'],
    [
        ['轮询', '默认', '平均分配，简单'],
        ['最少连接', 'least_conn', '适合请求耗时不一的场景'],
        ['最少响应时间', 'least_time（1.9.0+）', '连接数 + 平均响应时间'],
        ['一致性哈希', 'hash $ip', '同一 IP 命中同一后端'],
        ['加权最少连接', 'least_conn + weight', '结合权重'],
    ]
)

add_para('推荐组合：least_conn + keepalive，长连接下性能最好。', bold=True)

add_heading('1.4 常见坑', 2)
add_bullet('proxy_http_version 必须为 1.1，否则 keepalive 不生效')
add_bullet('Connection 头必须清空：proxy_set_header Connection "";')
add_bullet('worker_connections 要够，否则 keepalive 池没用上')
add_bullet('least_conn 只统计单机连接数，多 worker 或多 nginx 实例时可能分配不均')

# ==================== 第二章 ====================
add_heading('二、stub_status 状态页配置与排查', 1)

add_para('stub_status 是 Nginx 官方内置模块，用于查看当前连接状态。由 ngx_http_stub_status_module 提供。', bold=True)

add_heading('2.1 确认模块是否已编译', 2)
add_code("nginx -V 2>&1 | grep -o -- '--with-http_stub_status_module'")
add_para('有输出表示已编译；无输出则需要重新编译或使用官方发行版。')

add_heading('2.2 标准配置', 2)
add_code("""server {
    listen 80;
    server_name status.example.com;

    location /stub_status {
        stub_status;                                # 核心指令，必须存在
        access_log off;                             # 建议关闭访问日志
        allow 127.0.0.1;                            # 只允许本机
        allow 10.0.0.0/8;                           # 允许内网
        allow 192.168.0.0/16;
        deny all;                                   # 其他 IP 一律拒绝
    }
}""")

add_heading('2.3 默认输出示例', 2)
add_code("""Active connections: 2
Reading: 0   Writing: 1   Waiting: 1""")

add_heading('2.4 curl 报 "Connection refused" 排查', 2)
add_para('Connection refused 说明没有进程在监听该端口（不是权限问题）。排查顺序：')

add_para('步骤 1：确认 Nginx 是否在跑', bold=True)
add_code("""ps -ef | grep -v grep | grep nginx
systemctl status nginx""")

add_para('步骤 2：确认监听端口', bold=True)
add_code("ss -lntp | grep nginx")

add_table(
    ['监听地址', '含义', '能否 curl 127.0.0.1'],
    [
        ['0.0.0.0:80 或 *:80', '所有网卡都监听', '✅ 能'],
        [':::80', '监听 IPv6', '❌ 需用 curl -6 http://[::1]'],
        ['10.0.0.5:80', '只监听内网某 IP', '❌ 连不上'],
        ['localhost:8080', '监听的是 8080', '❌ 端口错误'],
        ['无输出', 'nginx 未启动', '❌ 需启动'],
    ]
)

add_para('常见错误日志关键词 → 原因：', bold=True)
add_table(
    ['日志关键字', '原因'],
    [
        ['bind() to 0.0.0.0:80 failed (98: Address already in use)', '端口被占'],
        ['Permission denied', '非 root 启动或系统用户无权限'],
        ['unknown directive "stub_status"', '模块没编译进去'],
        ['test failed / emergency shutdown', '语法错误'],
        ['no such file or directory', '引用了不存在的证书或日志路径'],
        ['SELinux is preventing...', 'SELinux 拦截'],
    ]
)

add_para('三步定位法（贴终端即可）：', bold=True)
add_code("""echo "=== 进程 ==="; ps -ef | grep -v grep | grep nginx
echo "=== 端口监听 ==="; ss -lntp | grep -E ':(80|8080|443) '
echo "=== 配置测试 ==="; sudo nginx -t 2>&1""")

# ==================== 第三章 ====================
doc.add_page_break()
add_heading('三、ngx_http_upstream_check_module 主动健康检查模块', 1)

add_para('社区版 Nginx 默认不显示每个 upstream 端口是否存活，需要借助此第三方模块实现。', bold=True)

add_heading('3.1 模块来源', 2)
add_bullet('主仓库：https://github.com/yaowux/ngx_http_upstream_check_module（推荐）')
add_bullet('OpenResty 分支：https://github.com/openresty/ngx_http_upstream_check_module（较老）')
add_bullet('原版提案：https://github.com/nginx/nginx/issues/193（未合并主线）')

add_heading('3.2 完整安装流程', 2)

add_para('步骤 1：准备源码', bold=True)
add_code("""cd /usr/local/src
wget https://nginx.org/download/nginx-1.30.4.tar.gz
tar -zxvf nginx-1.30.4.tar.gz

wget https://github.com/yaowux/ngx_http_upstream_check_module/archive/master.zip
unzip master.zip && mv ngx_http_upstream_check_module-master upstream_check""")

add_para('步骤 2：记录当前 nginx 编译参数（关键，否则丢失原有模块）', bold=True)
add_code("nginx -V 2>&1")
add_para('把 configure arguments: 后面所有 --with-*、--add-module-* 参数完整拷贝下来。')

add_para('步骤 3：重新配置 + 编译（不要用 make install）', bold=True)
add_code("""cd nginx-1.30.4
./configure \\
    --prefix=/usr/local/nginx \\
    --with-http_stub_status_module \\
    --with-http_v2_module \\
    --with-http_ssl_module \\
    --with-http_dav_module \\
    --with-http_realip_module \\
    --with-http_gzip_static_module \\
    --add-module=/usr/local/src/upstream_check

make -j$(nproc)""")

add_para('步骤 4：备份并替换二进制', bold=True)
add_code("""sudo systemctl stop nginx
sudo cp /usr/local/nginx/sbin/nginx /usr/local/nginx/sbin/nginx.bak.$(date +%Y%m%d)
sudo cp /usr/local/src/nginx-1.30.4/objs/nginx /usr/local/nginx/sbin/nginx
sudo systemctl start nginx
sudo nginx -t""")

add_para('⚠ 不要用 make install，会覆盖线上配置。', bold=True)

add_heading('3.3 配置用法', 2)
add_code("""upstream backend {
    least_conn;
    keepalive 32;

    server 10.0.0.11:8080 max_fails=3 fail_timeout=30s;
    server 10.0.0.12:8080 max_fails=3 fail_timeout=30s;
    server 10.0.0.13:8080 max_fails=3 fail_timeout=30s;

    # 主动健康检查（模块新增指令）
    check interval=5000 rise=2 fall=3 timeout=3000 type=tcp;

    # HTTP 检查示例：
    # check interval=3000 rise=2 fall=2 timeout=2000 type=http;
    # check_http_send "HEAD /health HTTP/1.0\\r\\n\\r\\n";
    # check_http_expect_alive http_2xx http_3xx;

    check_status;          # 启用状态查询页
    check_status_zone;     # 状态共享到内存区
}

server {
    listen 80;
    server_name app.example.com;

    location / {
        proxy_pass http://backend;
    }

    location /check_status {
        check_status;
        access_log off;
        allow 127.0.0.1;
        allow 10.0.0.0/8;
        deny all;
    }
}""")

add_heading('3.4 访问验证', 2)
add_para('模块专属状态页（可以看到每个端口存活）：')
add_code("curl http://127.0.0.1/check_status")

add_para('输出示例：')
add_code("""upstream: backend
10.0.0.11:8080  last_status: 200  code: 200   fail count: 0
10.0.0.12:8080  last_status: -    code: -     fail count: 2
10.0.0.13:8080  last_status: -    code: -     fail count: -""")

add_heading('3.5 关键指令速查', 2)
add_table(
    ['指令', '含义'],
    [
        ['check interval=<ms>', '探测间隔（毫秒）'],
        ['rise=<n>', '连续成功 n 次判定为存活'],
        ['fall=<n>', '连续失败 n 次判定为死亡'],
        ['timeout=<ms>', '单次探测超时'],
        ['type=tcp/http', '探测方式'],
        ['check_http_send', 'HTTP 探测时发送的请求'],
        ['check_http_expect_alive', '期望的 HTTP 状态码范围'],
        ['check_status', '启用状态查询页'],
        ['check_status_zone', '状态共享（多 worker 生效）'],
        ['max_fails=0', '关闭被动检查，只用主动'],
    ]
)

add_heading('3.6 TCP vs HTTP 检查', 2)
add_code("""# 场景 1：TCP 端口探测（最简单）
check interval=5000 rise=2 fall=3 timeout=3000 type=tcp;

# 场景 2：HTTP 业务探测（推荐）
check interval=3000 rise=2 fall=2 timeout=2000 type=http;
check_http_send "HEAD /health HTTP/1.0\\r\\nHost: $host\\r\\n\\r\\n";
check_http_expect_alive http_2xx http_3xx;""")

# ==================== 第四章 ====================
add_heading('四、方案对比与选型建议', 1)
add_table(
    ['方案', '优点', '缺点'],
    [
        ['Nginx Plus（商业）', '官方健康检查，最稳定', '要付费'],
        ['ngx_http_upstream_check_module', '免费，功能贴近 Plus', '需自己编译，版本兼容'],
        ['OpenResty', '已内置所有常用模块，直接装', '需学习 OpenResty'],
        ['Prometheus + Blackbox Exporter', '无需改 Nginx，标准化监控', '独立组件，运维复杂度略高'],
    ]
)

add_para('生产环境推荐组合：Nginx 被动检查 + Prometheus/Blackbox Exporter 做主动探测，解耦更好。', bold=True)

# ==================== 第五章 ====================
add_heading('五、常见问题速查', 1)

add_heading('5.1 配置相关', 2)
add_bullet('nginx -t 报 unknown directive "stub_status"：模块未编译，重新编译时加上 --with-http_stub_status_module')
add_bullet('配置 reload 不生效：确认改的是 nginx 实际加载的 conf（用 nginx -T 查看）')
add_bullet('keepalive 不生效：必须设置 proxy_http_version 1.1 且清空 Connection 头')

add_heading('5.2 访问相关', 2)
add_bullet('curl 报 Connection refused：没有进程监听该端口，检查 systemctl status nginx')
add_bullet('curl 报 403：ACL 拦截，检查 allow/deny 配置')
add_bullet('curl 报 404：location 路径拼写错误')

add_heading('5.3 探活相关', 2)
add_bullet('编译后 nginx -t 报 unknown directive "check"：模块未加进去，检查 --add-module 路径')
add_bullet('状态页面 404：check_status 必须单独放在一个 location 块')
add_bullet('多 worker 只有一台探测：需要在 http/upstream 块加 check_status_zone')

add_heading('5.4 版本兼容', 2)
add_table(
    ['Nginx 版本', '建议模块版本'],
    [
        ['1.20.x', 'yaowux 最新 master'],
        ['1.24.x', 'yaowux 最新 master'],
        ['1.30.x', 'yaowux 最新 master（OpenResty 分支不兼容）'],
    ]
)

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
out_path = r'E:\trae_projects\knowledge_base\Nginx负载均衡与探活配置总结.docx'
doc.save(out_path)
print(f'✅ 文档已生成：{out_path}')
