#!/usr/bin/env bash
# Mac mini Docker MySQL 每日自动备份脚本
# 用法：
#   chmod +x scripts/backup_docker_mysql.sh
#   ./scripts/backup_docker_mysql.sh
# 配合 crontab 每天凌晨 03:00 自动备份（保留最近 30 天）：
#   0 3 * * * /绝对路径/xing_chen_bio_backend/scripts/backup_docker_mysql.sh >> ~/Backups/xing_chen_bio/backup.log 2>&1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${ENV_FILE:-${SCRIPT_DIR}/../.env.prod}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/Backups/xing_chen_bio}"
CONTAINER_NAME="${CONTAINER_NAME:-xingchen-mysql}"
KEEP_DAYS="${KEEP_DAYS:-30}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[ERROR] 找不到环境变量文件: $ENV_FILE" >&2
  exit 1
fi

# 读取 MYSQL_DATABASE 与 MYSQL_ROOT_PASSWORD
MYSQL_DATABASE="$(grep -E '^MYSQL_DATABASE=' "$ENV_FILE" | head -n1 | cut -d'=' -f2-)"
MYSQL_DATABASE="${MYSQL_DATABASE:-xing_chen_bio}"
MYSQL_ROOT_PASSWORD="$(grep -E '^MYSQL_ROOT_PASSWORD=' "$ENV_FILE" | head -n1 | cut -d'=' -f2-)"

if [[ -z "$MYSQL_ROOT_PASSWORD" ]]; then
  echo "[ERROR] $ENV_FILE 中未配置 MYSQL_ROOT_PASSWORD" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/${MYSQL_DATABASE}_${STAMP}.sql.gz"
TMP_FILE="${OUT_FILE}.tmp"
trap 'rm -f "$TMP_FILE"' EXIT

docker exec -e MYSQL_PWD="$MYSQL_ROOT_PASSWORD" "$CONTAINER_NAME" \
  mysqldump -u root --single-transaction --routines --triggers --set-gtid-purged=OFF "$MYSQL_DATABASE" \
  | gzip > "$TMP_FILE"

if [[ ! -s "$TMP_FILE" ]] || ! gzip -t "$TMP_FILE" 2>/dev/null; then
  echo "[ERROR] 备份产物为空或损坏，已中止并保留历史备份" >&2
  exit 1
fi

mv "$TMP_FILE" "$OUT_FILE"
trap - EXIT

# 删除超过 KEEP_DAYS 天的旧备份
find "$BACKUP_DIR" -type f -name "${MYSQL_DATABASE}_*.sql.gz" -mtime +"$KEEP_DAYS" -delete

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 备份完成: $OUT_FILE ($(du -h "$OUT_FILE" | awk '{print $1}'))"
