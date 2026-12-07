# 游龙 Agent · 部署指南

本项目支持四种发布形态，任选其一：

| 形态 | 难度 | 说明 |
|------|------|------|
| 🖥️ **Windows 桌面软件** | ★☆☆ | 已打包 `dist/YouLongAgent.exe`，双击即用，无需装环境 |
| 🌐 **云服务器网站（Docker）** | ★★☆ | 一键 Docker 部署（含 MySQL），公网访问，可配 HTTPS 域名 |
| 📱 **PWA（可安装 App）** | ★★☆ | 网站支持"添加到主屏幕"，手机/桌面秒变 App（需 HTTPS） |
| 📲 **小程序 / 原生 App** | ★★★ | 需微信小程序资质或应用商店账号，可基于现有 API 二次开发 |

---

## 一、Windows 桌面软件（已打包）

```text
YouLongAgent.exe        ← 双击运行，自动打开浏览器
.env                    ← 可选，放在 exe 同目录（配置大模型 Key 等）
data/                   ← 自动生成：信号日志、监控池、ETF 缓存
```

- 首次运行会自动创建 `data/` 目录并写日志（`data/logs/app.log`）
- 若已有实例在运行，双击会直接打开浏览器而非重复启动
- 分发时 **不要携带 .env**（含密钥）；用户自行配置
- 如需自定义端口/模型，在 exe 同目录创建 `.env`：
  ```ini
  APP_PORT=8777
  ARK_API_KEY=你的key
  ARK_MODEL=deepseek-v4-flash-ga-260731
  ```

## 二、云服务器网站（Docker，推荐）

> 适用：腾讯云 / 阿里云轻量（Ubuntu 20.04+，**2核2G 起**）
> 一键脚本已处理：Docker 安装、镜像加速、MySQL、建表、随机密钥、健康检查

### 1. 上传项目

本地打包（已排除 `.env` 与构建产物，约 1.1 MB）：
```bash
tar czf youlong-agent-deploy.tar.gz stock-agent
scp youlong-agent-deploy.tar.gz ubuntu@<服务器IP>:~
```

### 2. 一键部署

```bash
ssh ubuntu@<服务器IP>
tar xzf youlong-agent-deploy.tar.gz
cd stock-agent

sudo bash deploy/setup.sh                  # 仅部署应用
# 或
sudo bash deploy/setup.sh --with-tunnel    # 顺便安装 cloudflared
```

脚本依次完成：

| 步骤 | 内容 |
|------|------|
| 1 | 安装基础依赖（curl / gnupg / openssl） |
| 2 | 安装 Docker CE（腾讯云镜像源，失败回退发行版 docker.io） |
| 3 | 配置 Docker Registry 加速（腾讯云内网优先） |
| 4 | 生成 `.env`（`AUTH_SECRET_KEY`、MySQL 密码随机化，权限 600，**不覆盖已有**） |
| 5 | 构建镜像（Python 3.11 + gunicorn + **Node.js 20**）并启动 |
| 6 | 健康检查（轮询 `/api/health`） |
| 7 | 输出访问方式与运维命令 |

### 3. 填大模型 Key 并重启

```bash
sudo vim .env      # 填 ARK_API_KEY（不填则 AI 问答降级为规则模式）
docker compose up -d --force-recreate zhitou-agent
```

### 4. 对外访问（三选一）

> ⚠️ 直接 `cloudflared tunnel --url ...` 跑在 SSH 里，**终端一关隧道就断**；
> 下面全部改用 `deploy/setup-tunnel.sh`，它会注册 **systemd 服务**（开机自启、崩溃自动重拉）。

**A. cloudflared 临时隧道（最快，地址每次随机，免域名免备案）**

```bash
sudo bash deploy/setup-tunnel.sh quick     # 自动装 cloudflared + 起常驻服务 + 打印地址

bash deploy/setup-tunnel.sh url            # 以后随时查看当前公网地址
bash deploy/setup-tunnel.sh status         # 查看服务状态
sudo bash deploy/setup-tunnel.sh stop      # 停止并卸载
```

**B. cloudflared 命名隧道（固定地址，推荐长期使用）**

```bash
# 首次（交互，需浏览器授权）
cloudflared tunnel login
cloudflared tunnel create youlong          # 记下输出的 UUID
cloudflared tunnel route dns youlong stock.你的域名.com

# 交给脚本托管为 systemd 服务（固定地址 + 开机自启）
sudo bash deploy/setup-tunnel.sh named <隧道UUID> stock.你的域名.com
# 以后固定访问 https://stock.你的域名.com
```

**C. 直接用服务器公网 IP（不推荐：无 HTTPS、密码明文、IP 暴露）**
1. 编辑 `docker-compose.yml`，把
   `"127.0.0.1:${APP_PORT:-8777}:8777"` 改为 `"${APP_PORT:-8777}:8777"`
2. `docker compose up -d`
3. 腾讯云控制台「安全组」放行 8777 端口
4. 访问 `http://<服务器IP>:8777`

**如何选：**

| 场景 | 选 |
|------|----|
| 先跑通、自己或几个人用 | **A**（1 分钟，零成本） |
| 长期用、要固定好看的地址、要 HTTPS | **B**（需一个托管在 Cloudflare 的域名） |
| 内网/临时调试、不在乎安全 | C（**不建议**，尤其在多人共用的服务器上） |

> 加一道访问墙（任何人都进不来，除你之外）：Cloudflare 控制台 → **Zero Trust → Access → Applications**，
> 类型选 Self-hosted，URL 填隧道地址，策略设为 `Emails = 你的邮箱`。比应用层登录更靠前。

### 5. 架构与安全设计

```
                    ┌─────────────── Docker 内网 zhitou-net ───────────────┐
公网 ──► cloudflared ──► zhitou-agent:8777 ──► zhitou-mysql:3306（不对外）
       (或安全组放行)        │                          │
                        zhitou-data 卷            zhitou-mysql 卷
```

- **MySQL 不映射端口**：只在容器内网可达，公网/宿主外部都无法直连
- **应用只绑 `127.0.0.1`**：默认公网无法直连 8777，必须经隧道（或手动改绑）
- **认证默认开启**：`AUTH_ENABLED=true`，未登录无法访问任何页面与接口
- **密钥不入镜像**：`.env` 被 `.dockerignore` 排除，仅运行时通过 `env_file` 注入
- **数据持久化**：`zhitou-mysql` / `zhitou-data` 命名卷，删除容器不丢数据

> 多人共用服务器时，建议再执行：`chmod 700 <项目目录>`、`chmod 600 .env`，
> 并把部署目录放在仅部署账号可读的位置（脚本已把 `.env` 设为 600）。

### 6. 数据库表

容器首次启动时自动执行 `deploy/initdb/01-schema.sql`，创建：

| 表 | 用途 |
|----|------|
| `fund_flow_daily` | 资金流每日明细缓存（代码中无自动建表，必须预建） |
| `app_settings` | 应用设置（LLM / 监控策略 / 用户） |
| `signals_journal` | 信号日志 |
| `monitor_pool` | 监控池 |
| `strategy_stats` | 策略回测结果 |

> 注意：初始化脚本**仅在数据卷为空时执行一次**。若需重跑，先 `docker compose down -v`（会清空数据）。

### 7. 更新版本

```bash
# 本地重新打包上传后，在服务器：
cd stock-agent
docker compose up -d --build
```

### 8. 常用运维命令

```bash
docker compose ps                      # 状态
docker compose logs -f zhitou-agent    # 应用日志
docker compose logs -f mysql           # 数据库日志
docker compose restart zhitou-agent    # 重启应用
docker compose down                    # 停止（保留数据卷）
docker compose down -v                 # 停止并删除数据（危险）
```

## 三、PWA 安装为 App

1. 部署到 HTTPS 域名（见上）
2. 手机 Chrome/Edge 打开网站 → 菜单 →「添加到主屏幕」
3. 桌面 Chrome 地址栏右侧出现安装图标 → 点击安装
4. 安装后全屏运行、无地址栏，体验接近原生 App

## 四、小程序 / 原生 App（进阶）

项目 API 完全独立（`/api/*`），可直接作为后端：
- **微信小程序**：需注册小程序（企业或个人主体），配置 request 合法域名（HTTPS），用 `web-view` 嵌入现有页面或调 API 重做 UI
- **原生 App**：用 `capacitor` / `uni-app` 封装现有 H5，或调 API 开发原生界面
- 需要时可基于本项目的 `agent/` 模块对接微信/钉钉机器人等

---

## 登录与权限

系统内置登录鉴权（Flask session），**生产环境务必开启**。在 `.env` 中配置：

```ini
AUTH_ENABLED=true
AUTH_SECRET_KEY=你的随机长字符串（务必修改，可用 openssl rand -hex 32）
AUTH_USERNAME=admin
AUTH_PASSWORD=你的登录密码
AUTH_ROLE=admin
```

- 角色 `admin`：全部功能（含刷新监控池、执行扫描、清空会话）
- 角色 `viewer`：只读查看，写入类操作前端禁用、后端返回 403
- 多用户：配置 `AUTH_USERS_JSON`（见 `.env.example`），优先级高于默认账号
- 关闭认证：`AUTH_ENABLED=false`（所有接口放行，仅适合内网裸跑）
- 手机扫码访问：同一 Wi-Fi 下手机扫码 `http://<电脑IP>:端口` 即可

## 常见问题

| 问题 | 解决 |
|------|------|
| 部署后无法访问 | 应用默认只绑 `127.0.0.1`，需经 cloudflared 隧道或改绑端口（见 4.C） |
| 资金流页面无数据 | 容器内 MySQL 未就绪：`docker compose logs mysql`；或东财接口限流，30 秒后重试 |
| AI 不回复（规则模式） | `.env` 未配置或 Key 失效 → 检查 `ARK_API_KEY` / `ARK_MODEL` |
| 问财选股无结果 | Cookie 过期 → 浏览器登录 iwencai.com 后重新复制 Cookie；或容器内 Node 缺失（`docker compose exec zhitou-agent node --version`） |
| 改表结构后不生效 | 初始化 SQL 只在空卷执行一次，需 `docker compose down -v` 重建（会清数据） |
| 忘记登录密码 | 编辑 `.env` 中 `AUTH_PASSWORD`，`docker compose up -d --force-recreate zhitou-agent` |
| 公网部署后新闻/行情失败 | 部分接口反爬，境外服务器可能受限 → 用国内云服务器 |
| 内存不足（2G 小机） | compose 已把 `innodb_buffer_pool_size` 设为 256M、关闭 `performance_schema`；勿在宿主机再跑其他重服务 |

## 目录说明

```text
stock-agent/
├── Dockerfile                        # 生产镜像（Python 3.11 + gunicorn + Node.js 20）
├── docker-compose.yml                # 编排：zhitou-agent + mysql（内网）
├── deploy/
│   ├── setup.sh                      # 一键部署脚本（Ubuntu）
│   ├── setup-tunnel.sh               # cloudflared 隧道 systemd 托管（quick / named）
│   ├── initdb/01-schema.sql          # MySQL 建表（容器首启自动执行）
│   ├── .env.production.example       # 生产配置模板
│   ├── nginx.conf.example            # Nginx + HTTPS 配置模板
│   └── DEPLOY.md                     # 本文档
├── launcher.py                       # 桌面启动器（PyInstaller 入口）
├── dist/YouLongAgent.exe             # 打包好的 Windows 软件
├── static/manifest.json, sw.js       # PWA 支持
└── app.py / config.py / data_sources/...   # 应用源码
```
