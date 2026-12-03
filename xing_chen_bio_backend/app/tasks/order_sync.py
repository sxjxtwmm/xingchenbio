"""Scheduled task: pull orders from 1688 / TMALL / DOUYIN shops."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, PlatformType
from app.extensions import db
from app.integrations.platform_1688 import Platform1688Client
from app.integrations.platform_douyin import PlatformDouyinClient
from app.integrations.platform_tmall import PlatformTmallClient
from app.models.org import Shop
from app.tasks.celery_app import celery
from app.utils.date_util import utcnow

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.order_sync.sync_all_store_orders")
def sync_all_store_orders(lookback_minutes: int = 30) -> dict[str, Any]:
    """Pull recent orders for all active e-commerce shops."""
    end_time = utcnow()
    start_time = end_time - timedelta(minutes=lookback_minutes)

    shops = db.session.scalars(
        select(Shop).where(
            Shop.status == 1,
            Shop.deleted_at == DELETED_AT_ZERO,
            Shop.platform.in_(
                [
                    PlatformType.ALIBABA_1688.value,
                    PlatformType.TMALL.value,
                    PlatformType.DOUYIN.value,
                ]
            ),
        )
    ).all()

    pulled = 0
    skipped_shops: list[str] = []
    failed_shops: list[str] = []
    for shop in shops:
        if shop.platform == PlatformType.ALIBABA_1688.value:
            client = Platform1688Client()
        elif shop.platform == PlatformType.TMALL.value:
            client = PlatformTmallClient()
        else:
            client = PlatformDouyinClient()

        # 未接入凭证的店铺必须显式跳过，不能上报"同步 0 单"制造同步正常的假象
        if not getattr(client, "is_configured", False):
            skipped_shops.append(f"{shop.shop_name}({shop.platform})")
            logger.warning(
                "Shop %s (%s) skipped: platform credentials not configured",
                shop.shop_name,
                shop.platform,
            )
            continue

        try:
            orders = client.pull_orders(start_time=start_time, end_time=end_time)
        except NotImplementedError as exc:
            failed_shops.append(f"{shop.shop_name}: {exc}")
            logger.error("Shop %s sync unavailable: %s", shop.shop_name, exc)
            continue
        pulled += len(orders)
        logger.info("Shop %s (%s) synced %d orders", shop.shop_name, shop.platform, len(orders))

    return {
        "shops_checked": len(shops),
        "orders_pulled": pulled,
        "skipped_unconfigured": skipped_shops,
        "failed": failed_shops,
    }
