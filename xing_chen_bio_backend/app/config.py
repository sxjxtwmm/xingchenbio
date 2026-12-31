"""Multi-environment configuration classes (Dev / Test / Prod)."""

from __future__ import annotations

import os
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_REFUND_APPROVAL_THRESHOLD = Decimal("1000")
_REFUND_APPROVAL_DISABLE_TOKENS = frozenset({"0", "off", "false", "disabled", "none"})


def _as_positive_decimal(value: str | None) -> Decimal | None:
    if value is None or not value.strip():
        return None
    try:
        parsed = Decimal(value.strip())
    except InvalidOperation:
        return None
    return parsed if parsed > 0 else None


def _resolve_refund_approval_threshold(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return DEFAULT_REFUND_APPROVAL_THRESHOLD
    cleaned = raw.strip().lower()
    if cleaned in _REFUND_APPROVAL_DISABLE_TOKENS:
        return None
    try:
        parsed = Decimal(cleaned)
    except InvalidOperation:
        return DEFAULT_REFUND_APPROVAL_THRESHOLD
    return parsed if parsed > 0 else None


def _as_id_set(value: str | None) -> frozenset[int]:
    """逗号分隔的整数 ID 白名单，非法片段忽略。"""
    if not value:
        return frozenset()
    ids: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return frozenset(ids)


class BaseConfig:
    """Shared base configuration."""

    APP_NAME = "xing_chen_bio_backend"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    REQUIRE_IDEMPOTENCY_KEY = _as_bool(os.getenv("REQUIRE_IDEMPOTENCY_KEY"), False)
    IDEMPOTENCY_AUTO_WINDOW_SECONDS = int(os.getenv("IDEMPOTENCY_AUTO_WINDOW_SECONDS", "30"))
    CUSTOMER_STALE_WARNING_DAYS = max(int(os.getenv("CUSTOMER_STALE_WARNING_DAYS", "7")), 1)
    CUSTOMER_POOL_RISK_DAYS = max(int(os.getenv("CUSTOMER_POOL_RISK_DAYS", "15")), 1)
    CUSTOMER_AUTO_RECYCLE_DAYS = max(int(os.getenv("CUSTOMER_AUTO_RECYCLE_DAYS", "0")), 0)
    JSON_AS_ASCII = False
    JSON_SORT_KEYS = False

    # 请求体大小上限，防止超大 JSON/上传文件把内存与磁盘打满；批量导入可经环境变量调大。
    MAX_CONTENT_LENGTH = int(
        os.getenv("MAX_CONTENT_LENGTH", str(10 * 1024 * 1024))
    )

    # SQLAlchemy
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "mysql+pymysql://root:xingchen123@127.0.0.1:3306/xing_chen_bio?charset=utf8mb4",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ECHO = _as_bool(os.getenv("SQLALCHEMY_ECHO"), False)
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
    }
    SLOW_QUERY_THRESHOLD_MS = int(os.getenv("SLOW_QUERY_THRESHOLD_MS", "500"))

    # 退款审核阈值（P2-5 / #31-B）：单笔人工现金退款 / 非退货应收调整金额 >= 该值时进入 PENDING 待管理员审批，
    # 审批通过后才真正入账（回写付款状态/关闭退货单/冲减账单）。
    # 默认 1000.00 元；显式设为 0 或 off 时关闭强制审批。
    # 月结退货自动贷项冲减(credit_memo)由退货入库生成，不走此人工审核。
    REFUND_APPROVAL_THRESHOLD = _resolve_refund_approval_threshold(
        os.getenv("REFUND_APPROVAL_THRESHOLD")
    )

    # 电子合同轻审批阈值与双签扫描件归档配置
    CONTRACT_APPROVAL_THRESHOLD = Decimal(
        os.getenv("CONTRACT_APPROVAL_THRESHOLD", "50000.00")
    )
    CONTRACT_UPLOAD_DIR = os.getenv(
        "CONTRACT_UPLOAD_DIR",
        str(BASE_DIR / "instance" / "uploads" / "contracts"),
    )
    CONTRACT_MAX_UPLOAD_MB = int(os.getenv("CONTRACT_MAX_UPLOAD_MB", "10"))

    # 发货收款风控（P2-4/L7，2026-12-23）：针对“先款后货(PREPAID)却仍有未收余额”的订单。
    # off   = 完全不评估（旧行为）；
    # audit = 评估但不阻断，写入发货审计 payment_risk 并在发货响应回传 payment_warning（默认，先跑数据）；
    # block = 仓管发货时硬拦截，仅超级管理员或持 finance:write 的财务/管理员可放行（放行记 override）。
    # 月结(MONTHLY)/已挂月结账单的订单走下单授信与账单核销，不在发货环节重复卡。
    SHIP_PAYMENT_CHECK_MODE = (os.getenv("SHIP_PAYMENT_CHECK_MODE") or "audit").strip().lower()
    SHIP_PAYMENT_WHITELIST_CUSTOMER_IDS = _as_id_set(
        os.getenv("SHIP_PAYMENT_WHITELIST_CUSTOMER_IDS")
    )

    # JWT
    JWT_SECRET_KEY = os.getenv(
        "JWT_SECRET_KEY",
        "dev-jwt-secret-key-change-in-production-32bytes!",
    )
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES_MINUTES", "120"))
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        days=int(os.getenv("JWT_REFRESH_TOKEN_EXPIRES_DAYS", "7"))
    )
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"

    # 登录防爆破：在“按用户名锁定”之外增加 IP 维度失败计数，
    # 缓解大量用户名低速撞库与故意锁死他人账号的 DoS。阈值偏宽松，避免内网 NAT 误伤。
    LOGIN_IP_LIMIT_ENABLED = _as_bool(os.getenv("LOGIN_IP_LIMIT_ENABLED"), True)
    LOGIN_IP_MAX_FAILURES = int(os.getenv("LOGIN_IP_MAX_FAILURES", "50"))
    LOGIN_IP_WINDOW_SECONDS = int(os.getenv("LOGIN_IP_WINDOW_SECONDS", "600"))
    LOGIN_IP_LOCK_SECONDS = int(os.getenv("LOGIN_IP_LOCK_SECONDS", "900"))

    # 反向代理可信跳数（生产经 Nginx 时设为 1，以还原 X-Forwarded-For）；直连部署保持 0
    TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))

    # Redis & Celery
    REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/1")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/2")

    # CORS（默认仅放行本地前端开发端口；生产环境请通过 CORS_ORIGINS 明确配置正式域名，多个以逗号分隔）
    CORS_ORIGINS = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175",
    )

    # MCP Streamable HTTP（/api/v1/mcp）：默认启用，走 Bearer JWT 鉴权；可选追加允许跨域浏览器 Origin
    MCP_ENABLED = _as_bool(os.getenv("MCP_ENABLED"), True)
    MCP_ALLOWED_ORIGINS = os.getenv("MCP_ALLOWED_ORIGINS", "")

    # Logging
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    LOG_DIR = os.getenv("LOG_DIR", "logs")
    # 容器多 worker 部署下建议通过环境变量设为 false，交由 Docker json-file 统一轮转，
    # 避免多进程同时触发 TimedRotatingFileHandler 跨日重命名竞态。
    LOG_TO_FILE = _as_bool(os.getenv("LOG_TO_FILE"), True)

    # Integrations
    OSS_PROVIDER = os.getenv("OSS_PROVIDER", "minio")
    OSS_ENDPOINT = os.getenv("OSS_ENDPOINT", "http://127.0.0.1:9000")
    OSS_BUCKET = os.getenv("OSS_BUCKET", "xingchen-bio-docs")
    OSS_ACCESS_KEY = os.getenv("OSS_ACCESS_KEY", "")
    OSS_SECRET_KEY = os.getenv("OSS_SECRET_KEY", "")

    LOGISTICS_PROVIDER = os.getenv("LOGISTICS_PROVIDER", "kuaidi100")
    LOGISTICS_APP_KEY = os.getenv("LOGISTICS_APP_KEY", "")
    LOGISTICS_CUSTOMER_CODE = os.getenv("LOGISTICS_CUSTOMER_CODE", "")
    LOGISTICS_WEBHOOK_URL = os.getenv("LOGISTICS_WEBHOOK_URL", "")
    LOGISTICS_WEBHOOK_SECRET = os.getenv("LOGISTICS_WEBHOOK_SECRET", "")
    LOGISTICS_REFRESH_COOLDOWN_SECONDS = max(
        int(os.getenv("LOGISTICS_REFRESH_COOLDOWN_SECONDS", "600")), 0
    )
    LOGISTICS_SYNC_ON_WRITE = _as_bool(os.getenv("LOGISTICS_SYNC_ON_WRITE"), True)
    LOGISTICS_HTTP_TIMEOUT_SECONDS = float(
        os.getenv("LOGISTICS_HTTP_TIMEOUT_SECONDS", "3.0")
    )
    LOGISTICS_POLL_MAX_AGE_DAYS = max(
        int(os.getenv("LOGISTICS_POLL_MAX_AGE_DAYS", "30")), 1
    )


class DevelopmentConfig(BaseConfig):
    """Local development settings."""

    DEBUG = True
    ENV = "development"
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///xingchen_bio_dev.db",
    )


class TestingConfig(BaseConfig):
    """Automated test suite settings (in-memory SQLite, no file logs)."""

    TESTING = True
    DEBUG = False
    ENV = "testing"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    LOG_TO_FILE = False
    LOG_LEVEL = "WARNING"
    REDIS_URL = ""
    # 测试用例大量构造登录失败/账号锁定，关闭 IP 维度限流以免相互污染
    LOGIN_IP_LIMIT_ENABLED = False
    JWT_SECRET_KEY = "test-jwt-secret-key-at-least-32-bytes-long!"
    LOGISTICS_PROVIDER = "kuaidi100"
    LOGISTICS_APP_KEY = ""
    LOGISTICS_CUSTOMER_CODE = ""
    LOGISTICS_WEBHOOK_URL = ""
    LOGISTICS_WEBHOOK_SECRET = ""
    LOGISTICS_SYNC_ON_WRITE = True


class ProductionConfig(BaseConfig):
    """Production runtime settings."""

    DEBUG = False
    TESTING = False
    ENV = "production"
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "pool_size": 10,
        "max_overflow": 20,
    }

    @classmethod
    def validate(cls) -> None:
        """Refuse to boot with development secrets / default credentials in production."""
        problems: list[str] = []
        if cls.SECRET_KEY in {"", "dev-secret-key-change-me"}:
            problems.append("SECRET_KEY 仍是开发默认值")
        if cls.JWT_SECRET_KEY in {
            "",
            "dev-jwt-secret-key-change-in-production-32bytes!",
        }:
            problems.append("JWT_SECRET_KEY 仍是开发默认值")
        if len(cls.JWT_SECRET_KEY) < 32:
            problems.append("JWT_SECRET_KEY 长度不足 32 位")
        if "root:xingchen123@" in str(cls.SQLALCHEMY_DATABASE_URI):
            problems.append("DATABASE_URL 仍是仓库内置的默认账号密码")
        if problems:
            raise RuntimeError("生产配置校验失败: " + "；".join(problems))


CONFIG_MAP: dict[str, type[BaseConfig]] = {
    "development": DevelopmentConfig,
    "dev": DevelopmentConfig,
    "testing": TestingConfig,
    "test": TestingConfig,
    "production": ProductionConfig,
    "prod": ProductionConfig,
}
