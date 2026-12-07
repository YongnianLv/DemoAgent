# ============================================================
# 游龙 Agent · 股票 AI 助手 — 生产镜像
# Python 3.11 + gunicorn；额外集成 Node.js（问财/数据中心 hexin-v 签名依赖）
# ============================================================

# --- 阶段 1：取 Node.js 运行时（避免在构建时联网安装 Node） ---
FROM node:20-slim AS nodejs

# --- 阶段 2：应用镜像 ---
FROM python:3.11-slim

WORKDIR /app

# 系统依赖：时区 + 健康检查 curl + Node 运行所需运行库
# 先用腾讯云镜像替换 Debian 官方源（国内构建加速，避免 deb.debian.org 卡死）；
# 兼容 Debian 12+ 的 DEB822 格式（/etc/apt/sources.list.d/debian.sources）与旧式 sources.list
RUN set -eux; \
    for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do \
        if [ -f "$f" ]; then \
            sed -i 's|deb.debian.org|mirrors.cloud.tencent.com|g; s|security.debian.org|mirrors.cloud.tencent.com|g' "$f"; \
        fi; \
    done; \
    apt-get update && apt-get install -y --no-install-recommends \
        tzdata curl ca-certificates libstdc++6 \
    && ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && rm -rf /var/lib/apt/lists/*

# 集成 Node.js（assets/hexin-v.bundle.js 为自包含 bundle，仅需 node 二进制）
COPY --from=nodejs /usr/local/bin/node /usr/local/bin/node
RUN node --version

# Python 依赖（腾讯云 PyPI 镜像加速）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn \
        -i https://mirrors.cloud.tencent.com/pypi/simple

# 应用代码（.env / data / dist / build 等由 .dockerignore 排除）
COPY . .

# 运行时数据目录
RUN mkdir -p /app/data

ENV APP_HOST=0.0.0.0 \
    APP_PORT=8777 \
    PYTHONUNBUFFERED=1 \
    NODE_BIN=/usr/local/bin/node

EXPOSE 8777

# 生产使用 gunicorn。
# 单 worker 的取舍（保持不变）：本项目大量使用进程内 TTL 缓存（行情/ETF/K线/
# 数据中心/情绪），且后台调度器为单例 —— 多 worker 会造成缓存分裂、外部接口
# 调用翻倍、同一请求两次拿到不同数据。
# 但本项目是纯 IO 密集型（等东财/新浪/问财的网络响应），worker 内必须给足线程：
# 原 --threads 8 在并发请求（尤其市场概览 6 指数 + 涨停池 + 板块 并行子任务、
# 资金流向多标的轮询）下会排队。32 线程下每个请求平均可得 4 个并发槽位。
CMD ["gunicorn", "--workers", "1", "--threads", "32", "--bind", "0.0.0.0:8777", "--timeout", "120", "--access-logfile", "-", "app:app"]
