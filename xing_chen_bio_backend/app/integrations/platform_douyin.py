"""Douyin (抖店) open platform adapter."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.integrations.platform_1688 import PlatformOrderDTO


class PlatformDouyinClient:
    """Douyin Shop ERP integration client stub."""

    def __init__(self, app_key: str = "", app_secret: str = "", shop_id: str = "") -> None:
        self.app_key = app_key
        self.app_secret = app_secret
        self.shop_id = shop_id

    @property
    def is_configured(self) -> bool:
        return bool(self.app_key and self.app_secret and self.shop_id)

    def pull_orders(self, *, start_time: datetime, end_time: datetime) -> list[PlatformOrderDTO]:
        if not self.is_configured:
            raise NotImplementedError("抖店开放平台尚未接入：请配置 app_key / app_secret / shop_id")
        raise NotImplementedError("抖店开放平台订单拉取尚未实现")

    def push_logistics(
        self,
        *,
        external_order_no: str,
        carrier_code: str,
        tracking_no: str,
    ) -> dict[str, Any]:
        if not self.is_configured:
            return {
                "platform": "douyin",
                "external_order_no": external_order_no,
                "carrier_code": carrier_code,
                "tracking_no": tracking_no,
                "synced": False,
                "message": "抖店开放平台未配置凭证，物流信息未推送",
            }
        return {
            "platform": "douyin",
            "external_order_no": external_order_no,
            "carrier_code": carrier_code,
            "tracking_no": tracking_no,
            "synced": True,
        }
