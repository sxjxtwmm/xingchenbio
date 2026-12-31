"""Flask application factory."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from flask import Flask

from app.api import register_blueprints
from app.core.exceptions import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import register_middlewares
from app.core.openapi import register_openapi
from app.extensions import cors, db, jwt, migrate, redis_client


def create_app(
    config_name: str | None = None,
    *,
    config_overrides: dict[str, Any] | None = None,
) -> Flask:
    """Create and configure the Flask application instance."""
    from app.config import CONFIG_MAP, DevelopmentConfig

    app = Flask(__name__)

    env_name = (config_name or os.getenv("FLASK_ENV", "development")).lower()
    config_cls = CONFIG_MAP.get(env_name, DevelopmentConfig)
    app.config.from_object(config_cls)
    if config_overrides:
        app.config.update(config_overrides)

    if app.config.get("ENV") == "production":
        validator = getattr(config_cls, "validate", None)
        if callable(validator):
            validator()

    # 仅在明确配置可信代理跳数时还原 X-Forwarded-*，避免客户端伪造来源 IP 绕过限流
    proxy_hops = int(app.config.get("TRUSTED_PROXY_HOPS", 0) or 0)
    if proxy_hops > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=proxy_hops, x_proto=proxy_hops, x_host=proxy_hops
        )

    # Flask 2.3+/3.x JSONProvider ignores legacy JSON_AS_ASCII / JSON_SORT_KEYS config keys
    app.json.ensure_ascii = bool(app.config.get("JSON_AS_ASCII", False))
    app.json.sort_keys = bool(app.config.get("JSON_SORT_KEYS", False))

    # 1. Logging
    configure_logging(app)

    # 2. Extensions
    db.init_app(app)
    migrate.init_app(app, db)
    raw_origins = str(app.config.get("CORS_ORIGINS", "") or "").strip()
    if raw_origins == "*":
        if app.config.get("ENV") == "production":
            app.logger.warning("生产环境 CORS_ORIGINS 为 '*'，建议收紧为正式前端域名列表")
        cors_origins: str | list[str] = "*"
    else:
        cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    cors.init_app(app, resources={r"/api/*": {"origins": cors_origins}})
    jwt.init_app(app)
    _register_jwt_handlers()
    redis_client.init_app(app)

    # 3. Register ORM models so Alembic detects all tables
    with app.app_context():
        from app import models  # noqa: F401

    # 4. Middlewares & Error handlers
    register_middlewares(app)
    register_error_handlers(app)

    # 5. API Blueprints & OpenAPI / Swagger UI
    register_blueprints(app)
    # 接口文档默认仅在非生产环境注册，避免生产匿名枚举全部接口与权限码；
    # 生产排障确需临时开放时，显式设置环境变量 OPENAPI_DOCS_ENABLED=true。
    docs_flag = os.getenv("OPENAPI_DOCS_ENABLED")
    if docs_flag is not None:
        docs_enabled = docs_flag.strip().lower() in {"1", "true", "yes", "on"}
    else:
        docs_enabled = app.config.get("ENV") != "production"
    if docs_enabled:
        register_openapi(app)

    # 6. CLI Commands
    _register_cli(app)

    return app


def create_local_app() -> Flask:
    """Initialize the local Flask app (uses DATABASE_URL from .env if set, else SQLite)."""
    from scripts.init_dicts import seed_global_dicts

    db_uri = os.getenv("DATABASE_URL", "").strip() or "sqlite:///xingchen_bio_dev.db"
    redis_url = os.getenv("REDIS_URL", "")
    app = create_app(
        "development",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "REDIS_URL": redis_url,
        },
    )
    with app.app_context():
        from sqlalchemy import text
        from app.services.auth_service import AuthService

        db.create_all()
        if db_uri.startswith("sqlite"):
            # Idempotent local SQLite column migration for `product_sku` & `product`
            sku_cols = {
                row[1] for row in db.session.execute(text("PRAGMA table_info(product_sku)")).all()
            }
            migrated_sku = False
            if "cas_no" not in sku_cols:
                db.session.execute(text("ALTER TABLE product_sku ADD COLUMN cas_no VARCHAR(64) DEFAULT ''"))
                db.session.execute(
                    text(
                        "UPDATE product_sku SET cas_no = COALESCE(("
                        "SELECT p.cas_no FROM product p WHERE p.id = product_sku.product_id"
                        "), '') WHERE cas_no IS NULL OR cas_no = ''"
                    )
                )
                migrated_sku = True
            if "mesh_size" not in sku_cols:
                db.session.execute(text("ALTER TABLE product_sku ADD COLUMN mesh_size VARCHAR(32) DEFAULT ''"))
                db.session.execute(
                    text(
                        "UPDATE product_sku SET mesh_size = COALESCE(("
                        "SELECT p.mesh_size FROM product p WHERE p.id = product_sku.product_id"
                        "), '') WHERE mesh_size IS NULL OR mesh_size = ''"
                    )
                )
                migrated_sku = True
            if "extraction_method" not in sku_cols:
                db.session.execute(
                    text("ALTER TABLE product_sku ADD COLUMN extraction_method VARCHAR(64) DEFAULT ''")
                )
                migrated_sku = True
            if "grade" not in sku_cols:
                db.session.execute(text("ALTER TABLE product_sku ADD COLUMN grade VARCHAR(32) DEFAULT ''"))
                migrated_sku = True
            if "test_method" not in sku_cols:
                db.session.execute(
                    text("ALTER TABLE product_sku ADD COLUMN test_method VARCHAR(32) DEFAULT ''")
                )
                migrated_sku = True
            spu_cols = {
                row[1] for row in db.session.execute(text("PRAGMA table_info(product)")).all()
            }
            if "grade" not in spu_cols:
                db.session.execute(text("ALTER TABLE product ADD COLUMN grade VARCHAR(32) DEFAULT ''"))
                migrated_sku = True
            if "test_method" not in spu_cols:
                db.session.execute(
                    text("ALTER TABLE product ADD COLUMN test_method VARCHAR(32) DEFAULT ''")
                )
                migrated_sku = True
            if migrated_sku:
                db.session.commit()
            # Idempotent local SQLite column migration for `order_info.contract_id` & `purchase_order.contract_id`
            migrated_ct = False
            for tbl_name, idx_name in (
                ("order_info", "idx_order_contract"),
                ("purchase_order", "idx_po_contract"),
            ):
                tbl_cols = {
                    row[1]
                    for row in db.session.execute(text(f"PRAGMA table_info({tbl_name})")).all()
                }
                if tbl_cols and "contract_id" not in tbl_cols:
                    db.session.execute(
                        text(f"ALTER TABLE {tbl_name} ADD COLUMN contract_id INTEGER")
                    )
                    db.session.execute(
                        text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {tbl_name} (contract_id)")
                    )
                    migrated_ct = True
            if migrated_ct:
                db.session.commit()
        seed_global_dicts()
        AuthService.ensure_builtin_permissions()
        from app.services.contract_service import ContractService

        ContractService.ensure_builtin_templates()
    return app


def run_local() -> None:
    """Run the local backend through Flask's development CLI."""
    from flask.cli import ScriptInfo, load_dotenv, run_command
    from flask.helpers import get_load_dotenv

    os.chdir(Path(__file__).resolve().parents[1])
    if get_load_dotenv():
        load_dotenv()
    run_command.main(
        obj=ScriptInfo(create_app=create_local_app),
        prog_name="uv run dev",
        auto_envvar_prefix="FLASK_RUN",
    )


def _register_jwt_handlers() -> None:
    """Ensure Flask-JWT-Extended errors return the unified JSON envelope (code/message/data)."""
    from app.core.exceptions import AuthError
    from app.core.response import fail

    @jwt.unauthorized_loader
    def _on_unauthorized(reason: str):
        return fail(message=f"认证失败: {reason}", code=AuthError.code, status_code=401)

    @jwt.invalid_token_loader
    def _on_invalid_token(reason: str):
        return fail(message=f"无效的身份令牌: {reason}", code=AuthError.code, status_code=401)

    @jwt.expired_token_loader
    def _on_expired_token(_jwt_header, _jwt_payload):
        return fail(message="登录凭证已过期，请重新登录", code=AuthError.code, status_code=401)

    @jwt.revoked_token_loader
    def _on_revoked_token(_jwt_header, _jwt_payload):
        return fail(message="登录凭证已吊销，请重新登录", code=AuthError.code, status_code=401)


def _register_cli(app: Flask) -> None:
    from scripts.create_account import register_create_account_cli
    from scripts.init_dicts import register_init_dicts_cli
    from scripts.sync_customer_order_cnt import register_sync_customer_cli

    register_create_account_cli(app)
    register_init_dicts_cli(app)
    register_sync_customer_cli(app)
