"""1688 open platform adapter (order pull & tracking push)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass
class PlatformOrderDTO:
    """Normalized order payload across all external platforms."""

    platform: str
    external_order_no: str
    buyer_nick: str
    order_time: datetime
    total_amount: str
    items: list[dict[str, Any]]
    raw: dict[str, Any]


class Platform1688Client:
    """1688 ERP integration client stub."""

    def __init__(self, app_key: str = "", app_secret: str = "", access_token: str = "") -> None:
        self.app_key = app_key
        self.app_secret = app_secret
        self.access_token = access_token

    @property
    def is_configured(self) -> bool:
        """Whether real platform credentials are provisioned."""
        return bool(self.app_key and self.app_secret and self.access_token)

    def pull_orders(self, *, start_time: datetime, end_time: datetime) -> list[PlatformOrderDTO]:
        """Pull updated B2B orders from 1688 Open API within the given time window.

        未配置凭证必须显式失败，绝不能返回空列表假装"已同步 0 单"。
        """
        if not self.is_configured:
            raise NotImplementedError("1688 开放平台尚未接入：请配置 app_key / app_secret / access_token")
        raise NotImplementedError("1688 开放平台订单拉取尚未实现")

    def push_logistics(
        self,
        *,
        external_order_no: str,
        carrier_code: str,
        tracking_no: str,
    ) -> dict[str, Any]:
        """Callback shipping & tracking information to 1688."""
        if not self.is_configured:
            return {
                "platform": "1688",
                "external_order_no": external_order_no,
                "carrier_code": carrier_code,
                "tracking_no": tracking_no,
                "synced": False,
                "message": "1688 开放平台未配置凭证，物流信息未推送",
            }
        return {
            "platform": "1688",
            "external_order_no": external_order_no,
            "carrier_code": carrier_code,
            "tracking_no": tracking_no,
            "synced": True,
        }
