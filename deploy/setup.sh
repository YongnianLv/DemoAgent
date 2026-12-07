#!/usr/bin/env bash
# ============================================================
# 游龙 Agent · 腾讯云 / Ubuntu 一键部署脚本
#
#  用法：
#    sudo bash deploy/setup.sh              # 仅部署应用（Docker + MySQL + App）
#    sudo bash deploy/setup.sh --with-tunnel# 额外安装 cloudflared 并起临时隧道
#
#  特性：
#    - 自动安装 Docker（腾讯云镜像源加速）
#    - 自动配置 Docker Registry 镜像（腾讯云内网优先）
#    - 自动生成 .env（随机 AUTH_SECRET_KEY / MySQL 密码），不覆盖已有配置
#    - MySQL 仅在容器内网，8777 只绑 127.0.0.1，公网无法直连
#    - 幂等：可重复执行
# ============================================================
set -euo pipefail

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; BLUE='\033[0;34m'; NC='\033[0m'
log()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
err()  { echo -e "${RED}[ERR ]${NC} $*" >&2; }
step() { echo -e "\n${BLUE}==>${NC} $*"; }

WITH_TUNNEL=0
for arg in "$@"; do
  case "$arg" in
    --with-tunnel) WITH_TUNNEL=1 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) warn "未知参数：$arg" ;;
  esac
done

# ---------- 0. 权限与目录 ----------
if [ "$(id -u)" -ne 0 ]; then
  warn "需要 root 权限，尝试通过 sudo 重新执行 ..."
  exec sudo -E bash "$0" "$@"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"
log "项目目录：$PROJECT_DIR"

if [ ! -f "$PROJECT_DIR/docker-compose.yml" ] || [ ! -f "$PROJECT_DIR/Dockerfile" ]; then
  err "未找到 docker-compose.yml / Dockerfile，请确认项目已完整上传。"
  exit 1
fi

# ---------- 1. 基础依赖 ----------
step "1/7 安装基础依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl ca-certificates gnupg openssl lsb-release >/dev/null
log "基础依赖就绪"

# ---------- 2. 安装 Docker ----------
step "2/7 安装 / 检查 Docker"
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  log "Docker 已安装：$(docker --version)"
else
  if command -v docker >/dev/null 2>&1; then
    log "Docker 已存在但缺 compose 插件，补装中 ..."
  fi
  CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME:-jammy}")"
  log "使用腾讯云软件源安装 Docker CE（$CODENAME）"
  install -m 0755 -d /usr/share/keyrings
  if curl -fsSL --max-time 30 https://mirrors.cloud.tencent.com/docker-ce/linux/ubuntu/gpg \
       | gpg --dearmor -o /usr/share/keyrings/docker.gpg; then
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker.gpg] https://mirrors.cloud.tencent.com/docker-ce/linux/ubuntu $CODENAME stable" \
      > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    if apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null; then
      log "Docker CE 安装完成"
    else
      warn "Docker CE 安装失败，回退到发行版 docker.io"
      apt-get install -y -qq docker.io docker-compose-v2 2>/dev/null \
        || apt-get install -y -qq docker.io docker-compose >/dev/null
    fi
  else
    warn "腾讯云源不可达，回退到发行版 docker.io"
    apt-get install -y -qq docker.io docker-compose-v2 2>/dev/null \
      || apt-get install -y -qq docker.io docker-compose >/dev/null
  fi
fi

# 确保 compose 命令可用（兼容 docker-compose v1 命名）
COMPOSE="docker compose"
if ! docker compose version >/dev/null 2>&1; then
  if command -v docker-compose >/dev/null 2>&1; then COMPOSE="docker-compose"; else
    err "docker compose 不可用，请手动安装 docker-compose-plugin"; exit 1
  fi
fi
systemctl enable --now docker >/dev/null 2>&1 || true
log "Compose 命令：$COMPOSE"

# ---------- 3. 配置镜像加速 ----------
step "3/7 配置 Docker Registry 镜像加速"
if [ ! -f /etc/docker/daemon.json ]; then
  mkdir -p /etc/docker
  if getent hosts mirror.ccs.tencentyun.com >/dev/null 2>&1; then
    MIRROR="https://mirror.ccs.tencentyun.com"
    log "检测到腾讯云内网，使用内网加速镜像"
  else
    MIRROR="https://docker.m.daocloud.io"
    warn "非腾讯云内网环境，使用公共加速镜像"
  fi
  cat > /etc/docker/daemon.json <<EOF
{
  "registry-mirrors": ["$MIRROR"],
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
EOF
  systemctl restart docker
  log "镜像加速已配置：$MIRROR"
else
  log "/etc/docker/daemon.json 已存在，跳过（如需加速请手动合并 registry-mirrors）"
fi

# ---------- 4. 生成 .env ----------
step "4/7 生成生产配置 .env"
if [ -f "$PROJECT_DIR/.env" ]; then
  warn ".env 已存在，保留原配置（如需重置请先备份并删除）"
  APP_PORT="$(grep -E '^APP_PORT=' .env | head -1 | cut -d= -f2 || echo 8777)"
else
  AUTH_SECRET="$(openssl rand -hex 32)"
  DB_ROOT_PW="$(openssl rand -hex 16)"
  APP_PORT="8777"

  cat > .env <<EOF
# 由 deploy/setup.sh 自动生成 —— $(date '+%Y-%m-%d %H:%M:%S')
# ===== 服务 =====
APP_PORT=${APP_PORT}
APP_HOST=0.0.0.0

# ===== 认证（生产必须开启）=====
AUTH_ENABLED=true
AUTH_SECRET_KEY=${AUTH_SECRET}
AUTH_USERNAME=admin
AUTH_PASSWORD=youlong888
AUTH_ROLE=admin

# ===== 大模型（必填！未填则 AI 问答降级为规则模式）=====
ARK_API_KEY=
ARK_MODEL=deepseek-v4-flash-ga-260731
LLM_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
LLM_TIMEOUT=60
LLM_TEMPERATURE=0.7
LLM_MAX_TOKENS=1500

# ===== MySQL（DB_HOST/DB_PORT/DB_PASSWORD 由 compose 注入）=====
DB_ENABLED=true
DB_ROOT_PASSWORD=${DB_ROOT_PW}
DB_NAME=stock
DB_USER=root

# ===== HTTP =====
HTTP_CONNECT_TIMEOUT=5
HTTP_READ_TIMEOUT=12
HTTP_RETRIES=2
HTTP_BACKOFF_FACTOR=0.5
HTTP_NO_PROXY=true

# ===== 缓存 =====
ETF_CACHE_TTL=30
QUOTE_CACHE_TTL=15
NEWS_CACHE_TTL=180

# ===== 数据量 =====
ETF_TOP_N=300
CLS_ENABLED=true
CLS_MAX_ITEMS=20
WALLSTREETCN_ENABLED=true
WALLSTREETCN_MAX_ITEMS=20

# ===== 监控信号 =====
KLINE_MA_PERIOD=50
KLINE_WORKERS=12
HOT_TOP_N=20
WATCHLIST_MAX_STOCKS=30

# ===== 问财（可选）=====
WENCAI_ENABLED=false
WENCAI_COOKIE=
WENCAI_QUESTION=(最高价/最低价)*100>108且收盘价/开盘价*100>105且最高价>昨天的最高价且最低价<昨日的最低价且成交额>10亿元
WENCAI_TOP_N=20
EOF
  chmod 600 .env
  log ".env 已生成（AUTH_SECRET_KEY / DB_ROOT_PASSWORD 已随机化，权限 600）"
  warn "请编辑 .env 填入 ARK_API_KEY 后再重启：${COMPOSE} up -d --force-recreate zhitou-agent"
fi
APP_PORT="${APP_PORT:-8777}"

# ---------- 5. 构建并启动 ----------
step "5/7 构建镜像并启动服务（首次构建约 3-8 分钟）"
$COMPOSE build
$COMPOSE up -d
log "容器已启动"

# ---------- 6. 健康检查 ----------
step "6/7 等待服务就绪"
ok=0
for i in $(seq 1 40); do
  if curl -fsS --max-time 3 "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    ok=1; break
  fi
  printf '.'
  sleep 3
done
echo ""
if [ "$ok" -eq 1 ]; then
  log "应用健康检查通过 ✓"
  echo -e "   响应：$(curl -fsS --max-time 3 "http://127.0.0.1:${APP_PORT}/api/health")"
else
  err "健康检查超时，请查看日志：$COMPOSE logs -f zhitou-agent"
fi

$COMPOSE ps || true

# ---------- 7. 可选：cloudflared 隧道 ----------
step "7/7 公网访问"
if [ "$WITH_TUNNEL" -eq 1 ]; then
  if ! command -v cloudflared >/dev/null 2>&1; then
    log "安装 cloudflared ..."
    ARCH="$(dpkg --print-architecture)"
    if curl -fsSL --max-time 60 -o /tmp/cloudflared.deb \
        "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}.deb"; then
      dpkg -i /tmp/cloudflared.deb >/dev/null 2>&1 || apt-get install -y -f -qq >/dev/null
      log "cloudflared 安装完成：$(cloudflared --version 2>&1 | head -1)"
    else
      warn "cloudflared 下载失败（GitHub 可能受限），请手动安装后运行："
      echo "    cloudflared tunnel --url http://localhost:${APP_PORT}"
    fi
  fi
  if command -v cloudflared >/dev/null 2>&1; then
    cat > "$PROJECT_DIR/deploy/start-tunnel.sh" <<EOF
#!/usr/bin/env bash
# 启动临时隧道（地址每次随机，Ctrl+C 停止）
exec cloudflared tunnel --url http://localhost:${APP_PORT}
EOF
    chmod +x "$PROJECT_DIR/deploy/start-tunnel.sh"
    log "已生成 deploy/start-tunnel.sh"
    echo -e "   运行以下命令启动隧道（地址会打印在输出中）："
    echo -e "   ${BLUE}bash $PROJECT_DIR/deploy/start-tunnel.sh${NC}"
  fi
else
  cat <<EOF

  公网访问说明：
  ─────────────────────────────────────────────
  应用只监听 127.0.0.1:${APP_PORT}，公网无法直连（安全设计）。
  两种对外方式，任选其一：

  A) cloudflared 临时隧道（最快，地址每次随机）
     sudo bash deploy/setup.sh --with-tunnel     # 自动装 cloudflared
     cloudflared tunnel --url http://localhost:${APP_PORT}

  B) cloudflared 命名隧道（固定地址，推荐长期用）
     cloudflared tunnel login
     cloudflared tunnel create youlong
     cloudflared tunnel route dns youlong stock.你的域名.com
     cloudflared tunnel run youlong

  C) 直接用公网 IP（需在腾讯云安全组放行 ${APP_PORT}，不推荐裸奔）
     编辑 docker-compose.yml，把
       "127.0.0.1:\${APP_PORT:-8777}:8777"
     改成
       "\${APP_PORT:-8777}:8777"
  ─────────────────────────────────────────────
EOF
fi

echo ""
log "部署完成 🎉"
cat <<EOF

  访问地址（本机）： http://127.0.0.1:${APP_PORT}
  登录账号：        admin / youlong888（.env 中 AUTH_PASSWORD 可改）

  常用运维命令（在 $PROJECT_DIR 下执行）：
    ${COMPOSE} ps                  # 查看容器状态
    ${COMPOSE} logs -f zhitou-agent # 查看应用日志
    ${COMPOSE} logs -f mysql        # 查看数据库日志
    ${COMPOSE} restart zhitou-agent # 重启应用
    ${COMPOSE} down                 # 停止（数据卷保留）
    ${COMPOSE} up -d --build        # 改代码后重新构建启动

  数据持久化位置（Docker 卷，删容器不丢）：
    zhitou-mysql  → MySQL 数据（含 fund_flow_daily 资金流缓存）
    zhitou-data   → /app/data （设置、监控池、信号日志回退文件）

EOF
