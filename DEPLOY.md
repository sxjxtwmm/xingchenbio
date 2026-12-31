# 星尘生物（XingChen Bio）Mac mini 生产部署与发布指南

本指南适用于将 **Mac mini 作为正式服务器（`prod`）**，通过 **OrbStack + Docker Compose** 运行前端（Vue 3 + Nginx）、后端（Flask + Gunicorn）与数据库（MySQL 8.4）。

---

## 一、环境划分（`dev` 与 `prod` 隔离）

| 维度 | `dev`（开发环境：个人开发机） | `prod`（正式环境：Mac mini） |
| :--- | :--- | :--- |
| **配置文件** | `xing_chen_bio_backend/.env` | `xing_chen_bio_backend/.env.prod`（仅存 Mac mini，不入 Git） |
| **运行模式** | `FLASK_ENV=development`（热重载） | `FLASK_ENV=production`（Gunicorn + Nginx） |
| **数据库** | 开发机本机 MySQL | Mac mini 容器 MySQL（`mysql_data` 持久化卷） |
| **Git 分支** | `dev` / 功能分支 | 仅部署 `main` 分支 |
| **默认入口** | `http://127.0.0.1:5173` | `http://<Mac mini 内网IP>:8080` |

---

## 二、Mac mini 首次部署（一次性配置）

### 1. 系统防休眠与基础网络
1. **关闭自动休眠 + 断电自动开机**：
   ```bash
   sudo pmset -a sleep 0 displaysleep 0 disksleep 0 autorestart 1
   ```
2. **路由器绑定固定内网 IP**（例如 `192.168.1.100`），避免重启后 IP 变动。
3. **开启远程登录（SSH）**：系统设置 → 通用 → 共享 → 打开「远程登录」，方便日后远程发布和维护。
4. **硬件建议**：配一台 300~500 元的小型 UPS 不间断电源，防突然断电损坏 MySQL 数据。

### 2. 安装 OrbStack
1. 下载并安装 [OrbStack](https://orbstack.dev/download)（Apple Silicon 轻量 Docker 运行环境）。
2. 打开 OrbStack 设置，勾选 **Start at login（登录时自动启动）**。
3. *(如需完全免费开源方案，可用 `brew install colima docker docker-compose` 替代，后续命令完全一致。)*

### 3. 拉取代码并配置 `.env.prod`
```bash
git clone <你的仓库地址> xingchenbio
cd xingchenbio/xing_chen_bio_backend
cp .env.prod.example .env.prod
```

生成随机强密钥（执行两次分别填给 `SECRET_KEY` 和 `JWT_SECRET_KEY`）：
```bash
openssl rand -hex 32
```

编辑 `.env.prod`，确保以下项全部替换完成（**不要保留任何 `REPLACE_ME_` 占位符**）：
- `MYSQL_ROOT_PASSWORD`：MySQL 管理员密码（建议使用字母+数字强密码，避免 `@ : # %` 等 URL 特殊字符）
- `MYSQL_PASSWORD`：后端专用账号 `xingchen_app` 的密码（与 root 密码区分开）
- `SECRET_KEY`、`JWT_SECRET_KEY`：上述生成的 64 位随机串
- `CORS_ORIGINS`：填 Mac mini 固定访问地址，例如 `http://192.168.1.100:8080,http://localhost:8080`
- `MYSQL_HOST_PORT`：默认 `3306`（若 Mac mini 宿主机已装原生 MySQL 占了 3306，可改为 `3307`）

### 4. 首次启动与初始化
```bash
cd /你的路径/xingchenbio
./xing_chen_bio_backend/scripts/deploy.sh --no-pull
```

脚本会自动完成：构建前后端镜像 → 启动 MySQL 并自动导入 `sql/00_schema_xing_chen_bio.sql`（44 张表） → 标记 Alembic 基线版本 → 启动服务并通过健康检查。

随后初始化系统全局字典并初始化首个超级管理员账号（首次建库执行一次即可，密码自动随机生成并仅本次展示；已有超管后 `--bootstrap` 自动失效）：
```bash
docker exec -it xingchen-api flask init-dicts
docker exec -it xingchen-api flask create-account --bootstrap --username admin --name 管理员
```

日常创建岗位账号（`sales` / `shop_manager` / `sales_manager` / `purchaser` / `warehouse` / `finance`）或重置密码，**仅超级管理员可执行**（运行时需验证超管账号与密码）：
```bash
# 查看所有可用角色编码（会提示输入超管密码）
docker exec -it xingchen-api flask create-account --admin-username admin --list-roles

# 创建普通岗位账号（验证超管身份后生成随机强密码）
docker exec -it xingchen-api flask create-account --admin-username admin --username zhangsan --name 张三 --role sales

# 重置已有账号密码为新的随机强密码（并吊销旧登录态）
docker exec -it xingchen-api flask create-account --admin-username admin --username zhangsan --reset-password
```

浏览器访问 `http://<Mac mini IP>:8080` 验证页面正常打开。

> **单租户基线说明（2026-12-22）**：当前 `sql/00_schema_xing_chen_bio.sql` 已按单租户 ORM 重新生成（无 `company_id`，44 张表），Alembic 唯一基线为 `0001_single_tenant`，旧的多租户迁移已移至 `migrations/archive_multitenant/`。
> - 全新机器 / 空数据卷：按本文档正常启动即可，`deploy.sh` 会自动 `flask db stamp head`。
> - 若机器上残留旧多租户数据卷（含 `company_id` 列），`deploy.sh` 会主动阻断。未上线可直接重建：`docker compose down -v`（**会清空数据库**）后重新执行部署；需保留数据时先在旧版本运行 `python scripts/migrate_single_tenant.py --apply`。
> - 修改模型后可用 `python scripts/dump_mysql_schema.py -o sql/00_schema_xing_chen_bio.sql` 重新生成全量建库脚本（仅用于全新初始化，不替代增量迁移）。

---

## 三、日常发布流程（改代码 → 上线）

### 第 1 步：开发机（`dev`）开发与自测
1. 在 `dev` 分支开发，本地跑通后端单测与前端类型检查：
   ```bash
   # 后端测试
   cd xing_chen_bio_backend && pytest

   # 前端类型检查
   cd frontend && npm run typecheck
   ```
2. **如果本次修改了 `app/models/` 表结构**，先生成 Alembic 迁移脚本并一起提交：
   ```bash
   cd xing_chen_bio_backend
   FLASK_APP=run.py python3 -m flask db migrate -m "简述本次表结构变更"
   ```
   检查 `migrations/versions/` 下新生成的脚本确认无误后提交。
3. 将 `dev` 合并到 `main` 并推送到远程仓库：
   ```bash
   git checkout main && git merge dev && git push origin main
   ```

### 第 2 步：Mac mini（`prod`）一键发布
在 Mac mini 终端执行（或从开发机通过 SSH 远程触发）：
```bash
/你的路径/xingchenbio/xing_chen_bio_backend/scripts/deploy.sh
```
*(若以后需要同时开启 Redis + Celery 定时/异步任务，追加 `--async` 参数即可。)*

`deploy.sh` 会自动按顺序执行：
1. 校验 `.env.prod` 与 Docker 状态
2. **先备份当前 `prod` MySQL 数据库**
3. `git pull --ff-only` 拉取 `main` 最新代码
4. `docker compose --env-file .env.prod up -d --build` 同时重建并平滑重启前后端容器（MySQL 数据卷保留不动）
5. 自动执行 `flask db upgrade` 同步表结构
6. 轮询校验 `/api/v1/health` 健康检查

---

## 四、自动备份与灾难恢复

### 1. 配置每日凌晨自动备份（同步至百度网盘）
1. 在 Mac mini 上安装官方 **百度网盘 Mac 客户端**，开启「同步空间」（例如目录为 `~/BaiduNetdiskSync/xing_chen_bio`）。
2. 执行 `crontab -e`，添加每日凌晨 03:00 自动备份（默认自动清理超过 30 天的旧备份）：
   ```cron
   0 3 * * * BACKUP_DIR="$HOME/BaiduNetdiskSync/xing_chen_bio" /你的路径/xingchenbio/xing_chen_bio_backend/scripts/backup_docker_mysql.sh >> ~/Backups/xing_chen_bio/backup.log 2>&1
   ```
3. 手动测试一次备份脚本确认能生成 `.sql.gz`：
   ```bash
   ./xing_chen_bio_backend/scripts/backup_docker_mysql.sh
   ```

### 2. 从备份文件恢复数据库
如需回滚或在全新机器上恢复：
```bash
gunzip -c ~/Backups/xing_chen_bio/xing_chen_bio_YYYYMMDD_HHMMSS.sql.gz \
  | docker exec -i -e MYSQL_PWD="<你的MYSQL_ROOT_PASSWORD>" xingchen-mysql \
    mysql -u root xing_chen_bio
```

---

## 五、外网 / 远程访问建议

- **仅公司内网**：直接通过 `http://<Mac mini 固定内网IP>:8080` 访问。
- **需要外勤 / 在家访问**（切忌把 `3306` 或未加密端口直接映射到公网）：
  - **推荐（最安全零成本）**：在 Mac mini 和员工电脑/手机安装 **Tailscale**，通过加密私网直接访问 Mac mini。
  - **无需员工装客户端**：使用低配云服务器跑 **frp** 或 **Cloudflare Tunnel** 反代 `8080` 端口并开启 **HTTPS**，同时把正式域名加入 `.env.prod` 的 `CORS_ORIGINS`。

---

## 六、常用运维与安全红线

### 常用命令（在 `xing_chen_bio_backend/` 目录下执行）
```bash
# 查看容器运行状态
docker compose --env-file .env.prod ps

# 查看后端实时日志
docker compose --env-file .env.prod logs -f --tail=100 api

# 查看前端 Nginx 日志
docker compose --env-file .env.prod logs -f --tail=100 frontend

# 仅重启后端（不重建镜像）
docker compose --env-file .env.prod restart api

# 检查健康接口
curl -s http://127.0.0.1:8080/api/v1/health
```

### 严禁执行的危险操作
- ❌ **绝不要在生产环境执行 `docker compose down -v`**（`-v` 会直接删除 `mysql_data` 数据库卷！）。
- ❌ **绝不要把 `.env` 或 `.env.prod` 提交到 Git**。
- ❌ **绝不要在 Mac mini 上以 `DEBUG=True` 或 `python3 run.py` 对外提供服务**。

---

## 9. 接入星尘生物 ERP MCP Server（AI 助手受控查询与申请）

后端内置 MCP Server（协议版本 `2025-03-26` / `2024-11-05`，零额外依赖），支持 **只读查询 + FEFO 预演 + 受控申请类写操作**（建未收款销售草稿单、提交退货 `APPLY` 申请、提交寄样 `INIT` 申请）；发货扣库、退货回库、财务收退款/审批/核销等高危动作在 MCP 层强制禁用。

### 方式 A：Streamable HTTP（随 Docker/Flask 自动部署，走 JWT 鉴权）

- 端点地址：`POST http://<Mac mini IP>:8080/api/v1/mcp`（经 Nginx `/api/` 转发到后端，复用同一套 Bearer JWT、实时 RBAC、数据范围与供应商脱敏）
- 获取令牌：先通过 `POST /api/v1/auth/login` 登录目标角色账号拿到 `access_token`
- 如需关闭远程 MCP，在 `.env.prod` 中设置 `MCP_ENABLED=false`

Antigravity / MCP 客户端配置示例（`mcp_config.json`）：

```json
{
  "mcpServers": {
    "xingchenbio-erp-http": {
      "url": "http://127.0.0.1:8080/api/v1/mcp",
      "headers": {
        "Authorization": "Bearer <你的 access_token>"
      }
    }
  }
}
```

### 方式 B：本地 stdio（开发机 / Antigravity / Claude Desktop / Cursor 直连）

默认 **fail-closed**（未配置身份凭证拒绝启动，绝不匿名或超管兜底）。优先配置 `ERP_MCP_JWT`，本机受信任环境也可用 `ERP_MCP_USERNAME`：

```json
{
  "mcpServers": {
    "xingchenbio-erp": {
      "command": "python3",
      "args": ["-m", "app.mcp"],
      "cwd": "/Users/jay/Downloads/xingchenbio/xing_chen_bio_backend",
      "env": {
        "ERP_MCP_USERNAME": "你的ERP用户名"
      }
    }
  }
}
```
