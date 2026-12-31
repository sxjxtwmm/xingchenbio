"""Scheduled task: opt-in recycling of stale unclosed private customers to public pool."""

from __future__ import annotations

import logging
from typing import Any

from app.services.customer_service import CustomerService
from app.tasks.celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.customer_recycle.recycle_stale_private_customers")
def recycle_stale_private_customers(stale_days: int | None = None) -> dict[str, Any]:
    result = CustomerService().recycle_stale_private_customers(stale_days=stale_days)
    if result.get("recycled_count", 0) > 0:
        logger.info(
            "Recycled %d stale private customers to public pool (threshold=%d days)",
            result["recycled_count"],
            result["stale_days"],
        )
    return result
