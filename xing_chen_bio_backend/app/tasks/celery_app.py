"""Celery worker factory bound to a cached process-level Flask application context."""

from __future__ import annotations

import os
from typing import Any

from celery import Celery
from celery.schedules import crontab

_cached_flask_app: Any = None


def _get_flask_app():
    """Lazily create and reuse a single Flask app + DB connection pool per worker process."""
    global _cached_flask_app
    if _cached_flask_app is None:
        from app import create_app

        _cached_flask_app = create_app(os.getenv("FLASK_ENV", "production"))
    return _cached_flask_app


def make_celery() -> Celery:
    broker_url = os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/1")
    result_backend = os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/2")

    celery_app = Celery(
        "xing_chen_bio",
        broker=broker_url,
        backend=result_backend,
        include=[
            "app.tasks.expiry_alert",
            "app.tasks.order_sync",
            "app.tasks.export_task",
            "app.tasks.customer_recycle",
            "app.tasks.logistics_sync",
        ],
    )
    celery_app.conf.update(
        timezone="Asia/Shanghai",
        enable_utc=False,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        beat_schedule={
            "daily-near-expiry-batch-scan": {
                "task": "app.tasks.expiry_alert.scan_near_expiry_batches",
                "schedule": crontab(hour=8, minute=30),
                "kwargs": {"warning_days": 90},
            },
            "periodic-platform-order-sync": {
                "task": "app.tasks.order_sync.sync_all_store_orders",
                "schedule": crontab(minute="*/15"),
            },
            "daily-stale-customer-recycle": {
                "task": "app.tasks.customer_recycle.recycle_stale_private_customers",
                "schedule": crontab(hour=2, minute=30),
            },
            "periodic-logistics-trace-sync": {
                "task": "app.tasks.logistics_sync.sync_active_logistics_traces",
                "schedule": crontab(minute="*/30"),
                "kwargs": {"limit": 100},
            },
        },
    )

    class FlaskContextTask(celery_app.Task):
        """Run every Celery task inside the reused process-level Flask app context."""

        def __call__(self, *args, **kwargs):
            flask_app = _get_flask_app()
            with flask_app.app_context():
                return self.run(*args, **kwargs)

    celery_app.Task = FlaskContextTask
    return celery_app


celery = make_celery()
