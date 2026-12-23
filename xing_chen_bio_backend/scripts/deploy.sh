#!/usr/bin/env bash
# =============================================================================
# 星尘生物 Mac mini 一键安全发布脚本（方案 1）
# 流程：配置校验 -> 备份当前 MySQL -> git pull -> 重建重启容器 -> 数据库迁移 -> 健康检查
#
# 用法：
#   ./xing_chen_bio_backend/scripts/deploy.sh             # 标准发布（含 git pull）
#   ./xing_chen_bio_backend/scripts/deploy.sh --no-pull   # 跳过 git pull，直接发布当前目录代码
#   ./xing_chen_bio_backend/scripts/deploy.sh --async     # 同时启用 redis + celery worker
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_DIR="$(cd "${BACKEND_DIR}/.." && pwd)"
ENV_FILE="${ENV_FILE:-${BACKEND_DIR}/.env.prod}"

DO_PULL=true
PROFILE_ARGS=()

for arg in "$@"; do
  case "$arg" in
    --no-pull) DO_PULL=false ;;
    --async) PROFILE_ARGS=(--profile async) ;;
    -h|--help)
      sed -n '2,11p' "$0"
      exit 0
      ;;
    *)
      echo "[ERROR] 未知参数: $arg" >&2
      exit 1
      ;;
  esac
done

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

# 0. 前置检查
if [[ ! -f "$ENV_FILE" ]]; then
  echo "[ERROR] 未找到 $ENV_FILE，请先执行: cp .env.prod.example .env.prod 并填写真实密码和密钥" >&2
  exit 1
fi

if grep -q 'REPLACE_ME_' "$ENV_FILE"; then
  echo "[ERROR] $ENV_FILE 中仍包含 REPLACE_ME_ 占位符，请先替换为真实密码和密钥" >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "[ERROR] Docker / OrbStack 未运行，请先启动 OrbStack" >&2
  exit 1
fi

# 读取关键配置
get_env() {
  grep -E "^${1}=" "$ENV_FILE" | head -n1 | cut -d'=' -f2-
}

FRONTEND_PORT="$(get_env FRONTEND_PORT)"
FRONTEND_PORT="${FRONTEND_PORT:-8080}"
MYSQL_DATABASE="$(get_env MYSQL_DATABASE)"
MYSQL_DATABASE="${MYSQL_DATABASE:-xing_chen_bio}"
MYSQL_ROOT_PASSWORD="$(get_env MYSQL_ROOT_PASSWORD)"

# 1. 发布前备份（仅当 MySQL 容器已在运行时）
if docker ps --format '{{.Names}}' | grep -qx 'xingchen-mysql'; then
  log "1/5 发布前备份当前 MySQL 数据库..."
  ENV_FILE="$ENV_FILE" "${SCRIPT_DIR}/backup_docker_mysql.sh"
else
  log "1/5 首次部署（xingchen-mysql 尚未运行），跳过发布前备份"
fi

# 2. 拉取最新代码
if [[ "$DO_PULL" == "true" ]]; then
  log "2/5 拉取最新代码 (git pull --ff-only)..."
  git -C "$REPO_DIR" pull --ff-only
else
  log "2/5 已指定 --no-pull，跳过代码拉取"
fi

# 3. 构建并平滑重启容器
log "3/5 构建并启动 Docker 容器..."
cd "$BACKEND_DIR"
docker compose --env-file "$ENV_FILE" "${PROFILE_ARGS[@]}" up -d --build

# 4. 执行数据库迁移（首次从 00_schema 初始化时自动 stamp 基线版本）
log "4/5 检查并执行 Alembic 数据库迁移..."
MIGRATION_URL="mysql+pymysql://root:${MYSQL_ROOT_PASSWORD}@mysql:3306/${MYSQL_DATABASE}?charset=utf8mb4"

# 等待 MySQL 就绪，避免容器刚启动时查询失败被误判为“首次部署”
for _ in $(seq 1 30); do
  if docker exec -e MYSQL_PWD="$MYSQL_ROOT_PASSWORD" xingchen-mysql \
    mysqladmin ping -u root --silent >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

# 单租户基线与旧 company_id 结构不兼容，检测到旧库时明确阻断，避免错误 stamp 后写入大面积失败
HAS_LEGACY_COMPANY="$(docker exec -e MYSQL_PWD="$MYSQL_ROOT_PASSWORD" xingchen-mysql \
  mysql -u root -N -B -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='${MYSQL_DATABASE}' AND column_name='company_id';" 2>/dev/null || echo 0)"
if [[ "$HAS_LEGACY_COMPANY" != "0" ]]; then
  echo "[ERROR] 检测到旧多租户结构（库中仍存在 company_id 列），当前版本为单租户基线，不能直接迁移。" >&2
  echo "        可重建时：先备份，再执行 docker compose down -v 删除旧数据卷后重新部署（会清空数据）。" >&2
  echo "        需保留数据时：先在旧版本代码运行 python scripts/migrate_single_tenant.py --apply，再部署本版本。" >&2
  exit 1
fi

HAS_ALEMBIC="$(docker exec -e MYSQL_PWD="$MYSQL_ROOT_PASSWORD" xingchen-mysql \
  mysql -u root -N -B -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='${MYSQL_DATABASE}' AND table_name='alembic_version';" 2>/dev/null || echo 0)"

if [[ "$HAS_ALEMBIC" == "0" ]]; then
  log "    首次纳入版本管理，标记到最新基线版本 (flask db stamp head)..."
  docker exec -e FLASK_APP=wsgi.py -e MIGRATION_DATABASE_URL="$MIGRATION_URL" \
    xingchen-api flask db stamp head
fi

docker exec -e FLASK_APP=wsgi.py -e MIGRATION_DATABASE_URL="$MIGRATION_URL" \
  xingchen-api flask db upgrade

# 5. 健康检查
log "5/5 等待服务就绪并验证健康检查..."
HEALTH_URL="http://127.0.0.1:${FRONTEND_PORT}/api/v1/health"
READY=false
for _ in $(seq 1 20); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    READY=true
    break
  fi
  sleep 2
done

if [[ "$READY" != "true" ]]; then
  echo "[ERROR] 健康检查失败: $HEALTH_URL" >&2
  docker compose --env-file "$ENV_FILE" logs --tail=50 api frontend >&2
  exit 1
fi

log "发布成功！健康检查响应："
curl -fsS "$HEALTH_URL"
echo ""
docker compose --env-file "$ENV_FILE" ps
