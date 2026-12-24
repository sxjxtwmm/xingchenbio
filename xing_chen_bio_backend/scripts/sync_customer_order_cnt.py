"""Flask CLI command: reconcile cached `customer.order_count` against `order_info`."""

from __future__ import annotations

import click
from flask import Flask
from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, OrderStatus
from app.extensions import db
from app.models.order import OrderInfo
from app.models.partner import Customer


def sync_customer_order_counts() -> int:
    """Recalculate `customer.order_count` from valid order rows."""
    customers = list(
        db.session.scalars(
            select(Customer).where(Customer.deleted_at == DELETED_AT_ZERO)
        ).all()
    )

    updated = 0
    for cust in customers:
        actual = int(
            db.session.scalar(
                select(func.count(OrderInfo.id)).where(
                    OrderInfo.customer_id == cust.id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.is_exclude_stat == 0,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                    OrderInfo.source_order_id.is_(None),
                    OrderInfo.source_return_id.is_(None),
                )
            )
            or 0
        )
        if cust.order_count != actual:
            cust.order_count = actual
            updated += 1
    db.session.commit()
    return updated


def register_sync_customer_cli(app: Flask) -> None:
    @app.cli.command("sync-customer-order-cnt")
    def sync_customer_order_cnt_command() -> None:
        """Calibrate cached customer.order_count values."""
        updated = sync_customer_order_counts()
        click.echo(f"Calibrated customer.order_count for {updated} customer(s).")
