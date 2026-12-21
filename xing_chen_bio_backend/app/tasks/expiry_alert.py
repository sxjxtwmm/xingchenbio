"""Scheduled task: daily scan of near-expiry raw material batches."""

from __future__ import annotations

import logging
from typing import Any

from app.services.inventory_service import InventoryService
from app.tasks.celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.expiry_alert.scan_near_expiry_batches")
def scan_near_expiry_batches(warning_days: int = 90) -> dict[str, Any]:
    """Scan batches nearing their expiry date."""
    service = InventoryService()
    alerts = service.list_expiry_alerts(warning_days=warning_days)
    if alerts:
        logger.warning(
            "%d near-expiry/expired batches (threshold=%d days)",
            len(alerts),
            warning_days,
        )
    return {"warning_days": warning_days, "alert_count": len(alerts)}
