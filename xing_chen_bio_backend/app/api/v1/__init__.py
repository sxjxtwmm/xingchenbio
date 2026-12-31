"""API v1 blueprint aggregation under /api/v1."""

from __future__ import annotations

from flask import Blueprint, Flask

from app.api.v1.auth import bp as auth_bp
from app.api.v1.contract import bp as contract_bp
from app.api.v1.fulfillment import bp as fulfillment_bp
from app.api.v1.health import bp as health_bp
from app.api.v1.inventory import bp as inventory_bp
from app.api.v1.mcp import bp as mcp_bp
from app.api.v1.order import bp as order_bp
from app.api.v1.org import bp as org_bp
from app.api.v1.partner import bp as partner_bp
from app.api.v1.product import bp as product_bp
from app.api.v1.purchase import bp as purchase_bp
from app.api.v1.report import bp as report_bp


def register_v1_blueprints(app: Flask) -> None:
    api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")
    api_v1.register_blueprint(health_bp)
    api_v1.register_blueprint(auth_bp)
    api_v1.register_blueprint(org_bp)
    api_v1.register_blueprint(partner_bp)
    api_v1.register_blueprint(product_bp)
    api_v1.register_blueprint(inventory_bp)
    api_v1.register_blueprint(purchase_bp)
    api_v1.register_blueprint(order_bp)
    api_v1.register_blueprint(fulfillment_bp)
    api_v1.register_blueprint(report_bp)
    api_v1.register_blueprint(contract_bp)
    api_v1.register_blueprint(mcp_bp)
    app.register_blueprint(api_v1)
