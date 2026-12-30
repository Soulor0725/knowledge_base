#!/bin/bash
# 每秒打印: 时间 | 服务器IP:端口 | ESTABLISHED连接数

CONTAINER="cbs-ibis"          # 容器名
PORT="8760"                   # 监控端口
SERVER_IP=$(hostname -i | awk '{print $1}')   # 本机IP，也可手动指定如 10.43.39.51
INTERVAL=1

printf "%-9s | %-22s | %s\n" "TIME" "SERVER" "COUNT"
echo "------------------------------------------------"

while true; do
    COUNT=$(docker exec $CONTAINER sh -c \
        "netstat -tan | grep ':$PORT' | grep ESTABLISHED | wc -l" 2>/dev/null)
    COUNT=${COUNT:-0}
    printf "%-9s | %-22s | %s\n" \
        "$(date '+%H:%M:%S')" "${SERVER_IP}:${PORT}" "$COUNT"
    sleep $INTERVAL
done
