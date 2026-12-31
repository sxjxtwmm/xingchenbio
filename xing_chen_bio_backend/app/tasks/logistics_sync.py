from __future__ import annotations

import logging

from app.services.logistics_service import LogisticsService
from app.tasks.celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.logistics_sync.sync_active_logistics_traces")
def sync_active_logistics_traces(limit: int = 100) -> dict[str, int]:
    summary = LogisticsService().poll_due_traces(limit=limit)
    logger.info("Logistics trace polling completed: %s", summary)
    return summary
