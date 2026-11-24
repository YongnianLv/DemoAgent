#!/usr/bin/env bash
# ============================================================
#  游龙 Agent · cloudflared 隧道一键配置（systemd 常驻 + 开机自启）
# ------------------------------------------------------------
#  用法：
#    sudo bash deploy/setup-tunnel.sh quick
#        临时隧道（推荐先跑这个）：零配置、免域名、免备案，地址每次随机
#
#    sudo bash deploy/setup-tunnel.sh named <隧道UUID> <你的域名>
#        命名隧道（长期用）：地址永久固定，需先完成 login + create
#        例：sudo bash deploy/setup-tunnel.sh named a1b2c3d4-... stock.example.com
#
#    bash deploy/setup-tunnel.sh url      # 查看当前临时隧道的公网地址
#    bash deploy/setup-tunnel.sh status   # 查看服务状态
#    sudo bash deploy/setup-tunnel.sh stop  # 停止并卸载隧道服务
# ============================================================
set -euo pipefail

APP_PORT="${APP_PORT:-8777}"
LOCAL_URL="http://localhost:${APP_PORT}"
SERVICE_NAME="youlong-tunnel"
LOG_FILE="/var/log/${SERVICE_NAME}.log"
CFG_DIR="/etc/cloudflared"
CFG_FILE="${CFG_DIR}/config.yml"
UNIT_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

C_OK="\033[32m"; C_WARN="\033[33m"; C_ERR="\033[31m"; C_DIM="\033[2m"; C_END="\033[0m"
info()  { echo -e "${C_OK}[✓]${C_END} $*"; }
warn()  { echo -e "${C_WARN}[!]${C_END} $*"; }
err()   { echo -e "${C_ERR}[✗]${C_END} $*" >&2; }
step()  { echo -e "\n${C_DIM}── $* ──${C_END}"; }

need_root() {
  if [ "$(id -u)" -ne 0 ]; then
    err "该操作需要 root 权限，请用： sudo bash deploy/setup-tunnel.sh $*"
    exit 1
  fi
}

# ---------- 子命令：url / status / stop ----------
cmd_url() {
  local url
  url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG_FILE" 2>/dev/null | tail -1 || true)
  if [ -n "$url" ]; then
    echo "$url"
  else
    err "未在 ${LOG_FILE} 中找到 trycloudflare 地址（可能是命名隧道或尚未分配完成）"
    exit 1
  fi
}

cmd_status() {
  systemctl status "${SERVICE_NAME}" --no-pager -l 2>/dev/null || warn "服务未安装"
}

cmd_stop() {
  need_root stop
  systemctl disable --now "${SERVICE_NAME}" 2>/dev/null || true
  rm -f "$UNIT_FILE"
  systemctl daemon-reload
  info "已停止并卸载 ${SERVICE_NAME}"
}

# ---------- 安装 cloudflared ----------
install_cloudflared() {
  if command -v cloudflared >/dev/null 2>&1; then
    info "cloudflared 已安装：$(cloudflared --version 2>/dev/null | head -1)"
    return 0
  fi
  step "安装 cloudflared"

  # 方式一：Cloudflare 官方 apt 源
  if curl -fsSL --connect-timeout 12 https://pkg.cloudflare.com/cloudflare-main.gpg \
       -o /usr/share/keyrings/cloudflare-main.gpg 2>/dev/null; then
    echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
      > /etc/apt/sources.list.d/cloudflared.list
    if apt-get update -qq >/dev/null 2>&1 && apt-get install -y -qq cloudflared >/dev/null 2>&1; then
      info "已通过 apt 安装 cloudflared"
      return 0
    fi
    warn "apt 源安装失败，回退到 deb 直下"
  fi

  # 方式二：官方 deb（架构自适应）
  local arch="amd64"
  case "$(uname -m)" in
    aarch64|arm64) arch="arm64" ;;
    armv7l)        arch="armhf" ;;
  esac
  local deb_url="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${arch}.deb"
  info "下载 ${deb_url}"
  if curl -fL --connect-timeout 20 -o /tmp/cloudflared.deb "$deb_url"; then
    dpkg -i /tmp/cloudflared.deb >/dev/null 2>&1 || apt-get install -f -y -qq >/dev/null 2>&1 || true
    rm -f /tmp/cloudflared.deb
  fi

  if ! command -v cloudflared >/dev/null 2>&1; then
    err "cloudflared 安装失败。请手动安装后重试，或改用「公网 IP 直连」方式。"
    exit 1
  fi
  info "cloudflared 安装完成：$(cloudflared --version 2>/dev/null | head -1)"
}

# ---------- 写 systemd 服务 ----------
write_service() {
  local exec_line="$1"
  step "写入 systemd 服务（开机自启 + 崩溃自动重拉）"
  cat > "$UNIT_FILE" <<EOF
[Unit]
Description=Cloudflare Tunnel for YouLong Agent
Documentation=https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/
After=network-online.target docker.service
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=${exec_line}
Restart=always
RestartSec=5
User=root
StandardOutput=append:${LOG_FILE}
StandardError=append:${LOG_FILE}

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "${SERVICE_NAME}" >/dev/null 2>&1
  systemctl restart "${SERVICE_NAME}"
  info "服务已启动：systemctl status ${SERVICE_NAME}"
}

# ---------- 模式一：临时隧道 ----------
mode_quick() {
  need_root quick
  install_cloudflared

  # 关键：quick tunnel 会自动读取 /etc/cloudflared/config.yml，
  # 若该文件存在（命名隧道配置），ingress 规则会与 quick tunnel 冲突并报
  # "Rule #1 is matching the hostname ''"，导致隧道起不来（表现为 530）。
  if [ -f "$CFG_FILE" ]; then
    mv -f "$CFG_FILE" "${CFG_FILE}.named.bak"
    warn "检测到命名隧道配置，已临时改名为 config.yml.named.bak（避免与 quick tunnel 冲突）"
  fi
  mkdir -p "$CFG_DIR"
  : > "$LOG_FILE"

  local cfbin
  cfbin=$(command -v cloudflared)
  write_service "${cfbin} tunnel --url ${LOCAL_URL} --no-autoupdate --logfile ${LOG_FILE}"

  step "等待 Cloudflare 分配公网地址（最多 60s）"
  local url="" i
  for i in $(seq 1 30); do
    url=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG_FILE" 2>/dev/null | tail -1 || true)
    [ -n "$url" ] && break
    sleep 2
  done

  echo
  echo "─────────────────────────────────────────────"
  if [ -n "$url" ]; then
    info "公网地址：${url}"
    info "账号：admin / youlong888"
    warn "临时隧道地址每次重启都会变，用下面命令随时查看最新地址："
    echo "      bash deploy/setup-tunnel.sh url"
  else
    warn "尚未拿到地址，稍等几秒后执行： bash deploy/setup-tunnel.sh url"
    echo "      或查看日志： tail -f ${LOG_FILE}"
  fi
  echo "─────────────────────────────────────────────"
}

# ---------- 模式二：命名隧道（固定地址） ----------
mode_named() {
  local tid="${1:-}" host="${2:-}"
  need_root named
  if [ -z "$tid" ] || [ -z "$host" ]; then
    err "用法： sudo bash deploy/setup-tunnel.sh named <隧道UUID> <你的域名>"
    echo "      先执行 cloudflared tunnel login && cloudflared tunnel create youlong"
    echo "      create 输出里的 UUID 就是第一个参数"
    exit 1
  fi

  install_cloudflared

  local cred="/root/.cloudflared/${tid}.json"
  if [ ! -f "$cred" ]; then
    err "未找到凭据文件：${cred}"
    echo "      请先完成："
    echo "        cloudflared tunnel login"
    echo "        cloudflared tunnel create youlong   # 记下输出的 UUID"
    exit 1
  fi

  step "写入隧道配置 ${CFG_FILE}"
  mkdir -p "$CFG_DIR"
  cat > "$CFG_FILE" <<EOF
tunnel: ${tid}
credentials-file: ${cred}

ingress:
  - hostname: ${host}
    service: ${LOCAL_URL}
  - service: http_status:404
EOF
  info "配置已写入（访问 ${host} → ${LOCAL_URL}）"

  step "绑定 DNS 解析（${host}）"
  cloudflared tunnel route dns "$tid" "$host" 2>&1 | sed 's/^/    /' || \
    warn "DNS 绑定失败（可能已存在），可稍后在 Cloudflare 控制台手动加 CNAME"

  local cfbin
  cfbin=$(command -v cloudflared)
  write_service "${cfbin} tunnel --config ${CFG_FILE} run ${tid}"

  echo
  echo "─────────────────────────────────────────────"
  info "固定访问地址：https://${host}"
  info "账号：admin / youlong888"
  info "该地址永久不变，重启服务器也会自动恢复"
  echo "─────────────────────────────────────────────"
}

# ---------- 入口 ----------
case "${1:-}" in
  quick)   shift; mode_quick "$@" ;;
  named)   shift; mode_named "$@" ;;
  url)     cmd_url ;;
  status)  cmd_status ;;
  stop)    cmd_stop ;;
  *)
    cat <<'USAGE'
游龙 Agent · cloudflared 隧道配置工具

  sudo bash deploy/setup-tunnel.sh quick
      临时隧道：零配置、免域名、免备案，地址每次随机（先跑通用这个）

  sudo bash deploy/setup-tunnel.sh named <隧道UUID> <你的域名>
      命名隧道：地址永久固定（长期用，需先 login + create）

  bash deploy/setup-tunnel.sh url     查看当前临时隧道公网地址
  bash deploy/setup-tunnel.sh status  查看隧道服务状态
  sudo bash deploy/setup-tunnel.sh stop  停止并卸载隧道服务

说明：两种模式都会注册 systemd 服务，开机自启、崩溃自动重拉，
      SSH 断开也不会掉线。
USAGE
    ;;
esac
