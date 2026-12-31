from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    DELETED_AT_ZERO,
    LOGISTICS_TERMINAL_STATES,
    DeliveryStatus,
    LogisticsSubscribeStatus,
    LogisticsTransitState,
)
from app.core.context import RequestContext
from app.core.exceptions import (
    BusinessError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.extensions import db
from app.integrations.logistics import (
    LogisticsClient,
    LogisticsQueryResult,
    LogisticsWebhookAuthError,
    compute_next_poll_at,
    extract_phone_tail,
    resolve_carrier_code,
    resolve_official_query_url,
)
from app.models.base import _now_naive
from app.models.fulfillment import DeliveryNote, LogisticsTrace
from app.models.order import OrderInfo
from app.services.auth_service import AuthService

logger = logging.getLogger(__name__)


def _parse_traces_json(raw: str | None) -> list[dict[str, str]]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    out: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "time": str(item.get("time") or ""),
                "context": str(item.get("context") or ""),
                "location": str(item.get("location") or ""),
                "status": str(item.get("status") or ""),
            }
        )
    return out


@dataclass(frozen=True)
class _DeliverySnapshot:
    delivery_id: int
    delivery_no: str
    order_id: int
    order_no: str
    delivery_status: str
    logistics_company: str
    tracking_no: str
    consignee_phone: str

    @classmethod
    def from_models(cls, dn: DeliveryNote, order: OrderInfo) -> _DeliverySnapshot:
        return cls(
            delivery_id=int(dn.id),
            delivery_no=str(dn.delivery_no or ""),
            order_id=int(order.id),
            order_no=str(order.order_no or ""),
            delivery_status=str(dn.status or ""),
            logistics_company=str(dn.logistics_company or "").strip(),
            tracking_no=str(dn.tracking_no or "").strip(),
            consignee_phone=str(order.consignee_phone or ""),
        )


@dataclass(frozen=True)
class TraceLookupIndex:
    by_pair: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    by_tracking_no: dict[str, dict[str, Any]] = field(default_factory=dict)


class LogisticsService:
    @staticmethod
    def _build_client(provider_override: str | None = None) -> LogisticsClient:
        cfg = current_app.config
        provider = (
            provider_override
            if provider_override is not None
            else str(cfg.get("LOGISTICS_PROVIDER", "kuaidi100") or "kuaidi100")
        )
        return LogisticsClient(
            provider=provider,
            app_key=str(cfg.get("LOGISTICS_APP_KEY", "") or ""),
            customer_code=str(cfg.get("LOGISTICS_CUSTOMER_CODE", "") or ""),
            timeout=float(cfg.get("LOGISTICS_HTTP_TIMEOUT_SECONDS", 3.0) or 3.0),
            webhook_url=str(cfg.get("LOGISTICS_WEBHOOK_URL", "") or ""),
            webhook_secret=str(cfg.get("LOGISTICS_WEBHOOK_SECRET", "") or ""),
        )

    @staticmethod
    def _cooldown_seconds() -> int:
        return max(int(current_app.config.get("LOGISTICS_REFRESH_COOLDOWN_SECONDS", 600) or 0), 0)

    @staticmethod
    def _compute_cooldown_state(
        trace: LogisticsTrace | None,
        *,
        now: datetime,
        cooldown_secs: int,
    ) -> tuple[bool, int]:
        if trace is None or cooldown_secs <= 0 or trace.last_queried_at is None:
            return (False, 0)
        if (trace.last_error or "").strip():
            return (False, 0)
        if not _parse_traces_json(trace.traces_json):
            return (False, 0)
        elapsed = int((now - trace.last_queried_at).total_seconds())
        if 0 <= elapsed < cooldown_secs:
            return (True, cooldown_secs - elapsed)
        return (False, 0)

    @staticmethod
    def _upsert_trace_row(
        *,
        carrier_code: str,
        carrier_name: str,
        tracking_no: str,
        phone_tail: str,
        provider: str,
    ) -> LogisticsTrace:
        trace = db.session.scalars(
            select(LogisticsTrace).where(
                LogisticsTrace.carrier_code == carrier_code,
                LogisticsTrace.tracking_no == tracking_no,
            )
        ).first()
        if trace is not None:
            if carrier_name and not trace.carrier_name:
                trace.carrier_name = carrier_name[:50]
            if phone_tail and trace.phone_tail != phone_tail:
                trace.phone_tail = phone_tail[:16]
            if provider and not trace.provider:
                trace.provider = provider[:32]
            return trace

        now = _now_naive()
        trace = LogisticsTrace(
            carrier_code=carrier_code[:32],
            carrier_name=carrier_name[:50],
            tracking_no=tracking_no[:64],
            phone_tail=phone_tail[:16],
            provider=provider[:32],
            transit_state=LogisticsTransitState.UNKNOWN.value,
            latest_context="",
            latest_location="",
            traces_json="[]",
            is_terminal=0,
            subscribe_status=LogisticsSubscribeStatus.NONE.value,
            next_poll_at=now,
            poll_fail_count=0,
            last_error="",
        )
        try:
            with db.session.begin_nested():
                db.session.add(trace)
                db.session.flush()
            return trace
        except IntegrityError:
            existing = db.session.scalars(
                select(LogisticsTrace).where(
                    LogisticsTrace.carrier_code == carrier_code,
                    LogisticsTrace.tracking_no == tracking_no,
                )
            ).first()
            if existing is None:
                raise
            return existing

    @staticmethod
    def _apply_query_result(
        trace: LogisticsTrace,
        result: LogisticsQueryResult,
        *,
        now: datetime,
        from_webhook: bool = False,
    ) -> None:
        # Monotonic terminal guard: never downgrade an already-SIGNED trace on out-of-order updates.
        if (
            int(trace.is_terminal or 0) == 1
            and trace.transit_state == LogisticsTransitState.SIGNED.value
            and not result.is_terminal
        ):
            if not from_webhook:
                trace.last_queried_at = now
            trace.next_poll_at = None
            return

        if result.provider:
            trace.provider = result.provider[:32]

        if result.ok:
            if (
                result.transit_state != LogisticsTransitState.UNKNOWN.value
                or trace.transit_state == LogisticsTransitState.UNKNOWN.value
            ):
                trace.transit_state = result.transit_state
            if result.traces or not (trace.traces_json or "").strip():
                trace.traces_json = json.dumps(
                    [node.to_dict() for node in result.traces], ensure_ascii=False
                )
            if result.latest_context:
                trace.latest_context = result.latest_context[:500]
            if result.latest_location:
                trace.latest_location = result.latest_location[:100]
            if result.latest_node_time is not None:
                trace.latest_node_time = result.latest_node_time
            if trace.transit_state == LogisticsTransitState.SIGNED.value:
                trace.signed_at = (
                    trace.signed_at or result.signed_at or result.latest_node_time or now
                )
            trace.is_terminal = 1 if trace.transit_state in LOGISTICS_TERMINAL_STATES else 0
            trace.poll_fail_count = 0
            trace.last_error = ""
            if not from_webhook:
                trace.last_queried_at = now
            trace.next_poll_at = compute_next_poll_at(now, trace.transit_state, 0)
        else:
            trace.poll_fail_count = int(trace.poll_fail_count or 0) + 1
            trace.last_error = (result.error or "物流查询失败")[:255]
            if not from_webhook:
                trace.last_queried_at = now
            trace.next_poll_at = compute_next_poll_at(
                now,
                trace.transit_state or LogisticsTransitState.UNKNOWN.value,
                trace.poll_fail_count,
            )

    @staticmethod
    def _serialize_trace_row(trace: LogisticsTrace) -> dict[str, Any]:
        return {
            "id": int(trace.id),
            "carrier_code": trace.carrier_code,
            "carrier_name": trace.carrier_name or "",
            "tracking_no": trace.tracking_no,
            "provider": trace.provider or "",
            "transit_state": trace.transit_state or LogisticsTransitState.UNKNOWN.value,
            "latest_route_context": trace.latest_context or "",
            "latest_route_location": trace.latest_location or "",
            "latest_route_time": (
                trace.latest_node_time.isoformat() if trace.latest_node_time else None
            ),
            "signed_at": trace.signed_at.isoformat() if trace.signed_at else None,
            "is_terminal": bool(trace.is_terminal),
            "subscribe_status": trace.subscribe_status or LogisticsSubscribeStatus.NONE.value,
            "last_queried_at": (
                trace.last_queried_at.isoformat() if trace.last_queried_at else None
            ),
            "last_error": trace.last_error or "",
            "traces": _parse_traces_json(trace.traces_json),
        }

    def refresh_trace_by_key(
        self,
        *,
        carrier_code: str,
        tracking_no: str,
        carrier_name: str = "",
        phone_tail: str = "",
        try_subscribe: bool = False,
    ) -> tuple[LogisticsTrace, LogisticsQueryResult]:
        """Query upstream outside any open DB transaction and persist the normalized snapshot."""
        trimmed_no = (tracking_no or "").strip()
        resolved_code, resolved_name, _needs_tail = resolve_carrier_code(
            carrier_code or carrier_name
        )
        effective_name = (carrier_name or resolved_name).strip()
        clean_tail = extract_phone_tail(phone_tail)
        client = self._build_client()

        trace = self._upsert_trace_row(
            carrier_code=resolved_code,
            carrier_name=effective_name,
            tracking_no=trimmed_no,
            phone_tail=clean_tail,
            provider=client.provider,
        )
        effective_tail = clean_tail or (trace.phone_tail or "")
        should_subscribe = (
            try_subscribe
            and bool(client.webhook_url)
            and trace.subscribe_status != LogisticsSubscribeStatus.SUBSCRIBED.value
            and int(trace.is_terminal or 0) == 0
        )
        trace_id = int(trace.id)
        db.session.commit()

        query_result = client.query_trace(
            carrier_code=resolved_code,
            tracking_no=trimmed_no,
            phone_tail=effective_tail,
        )
        sub_outcome: tuple[bool, str] | None = None
        if should_subscribe and not query_result.is_terminal:
            sub_outcome = client.subscribe_push(
                carrier_code=resolved_code,
                tracking_no=trimmed_no,
                phone_tail=effective_tail,
            )

        now = _now_naive()
        refreshed = db.session.get(LogisticsTrace, trace_id)
        if refreshed is None:
            refreshed = self._upsert_trace_row(
                carrier_code=resolved_code,
                carrier_name=effective_name,
                tracking_no=trimmed_no,
                phone_tail=effective_tail,
                provider=client.provider,
            )
        self._apply_query_result(refreshed, query_result, now=now, from_webhook=False)
        if sub_outcome is not None:
            sub_ok, _sub_err = sub_outcome
            refreshed.subscribe_status = (
                LogisticsSubscribeStatus.SUBSCRIBED.value
                if sub_ok
                else LogisticsSubscribeStatus.FAILED.value
            )
        db.session.commit()
        return refreshed, query_result

    def register_tracking(
        self,
        logistics_company: str,
        tracking_no: str,
        phone: str | None = None,
        *,
        trigger_sync: bool = True,
    ) -> dict[str, Any] | None:
        """Register (and optionally best-effort sync) a tracking number AFTER shipment commit."""
        trimmed_no = (tracking_no or "").strip()
        if not trimmed_no:
            return None

        carrier_code, display_name, _needs_tail = resolve_carrier_code(logistics_company or "")
        phone_tail = extract_phone_tail(phone)
        client = self._build_client()

        try:
            trace = self._upsert_trace_row(
                carrier_code=carrier_code,
                carrier_name=display_name,
                tracking_no=trimmed_no,
                phone_tail=phone_tail,
                provider=client.provider,
            )
            db.session.commit()

            sync_on_write = bool(
                trigger_sync and current_app.config.get("LOGISTICS_SYNC_ON_WRITE", True)
            )
            if sync_on_write:
                trace, _result = self.refresh_trace_by_key(
                    carrier_code=carrier_code,
                    tracking_no=trimmed_no,
                    carrier_name=display_name,
                    phone_tail=phone_tail,
                    try_subscribe=True,
                )
            return self._serialize_trace_row(trace)
        except Exception:
            db.session.rollback()
            logger.warning(
                "Best-effort logistics trace registration failed for (%s, %s)",
                carrier_code,
                trimmed_no,
                exc_info=True,
            )
            return None

    @staticmethod
    def _load_delivery_snapshot(
        *,
        delivery_id: int,
        ctx: RequestContext,
    ) -> _DeliverySnapshot:
        from app.services.order_service import OrderService

        OrderService._assert_order_read_perm(ctx)
        dn = db.session.scalars(
            select(DeliveryNote).where(
                DeliveryNote.id == delivery_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dn is None:
            raise NotFoundError("发货单不存在")
        order = db.session.scalars(
            select(OrderInfo).where(
                OrderInfo.id == dn.order_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if order is None:
            raise NotFoundError("关联销售订单不存在")
        AuthService.assert_record_in_scope(
            ctx=ctx,
            employee_id=order.employee_id,
            shop_id=order.shop_id,
        )
        return _DeliverySnapshot.from_models(dn, order)

    @staticmethod
    def _find_trace_row(carrier_code: str, tracking_no: str) -> LogisticsTrace | None:
        rows = list(
            db.session.scalars(
                select(LogisticsTrace)
                .where(LogisticsTrace.tracking_no == tracking_no)
                .order_by(LogisticsTrace.id.desc())
            ).all()
        )
        for row in rows:
            if row.carrier_code == carrier_code:
                return row
        return rows[0] if len(rows) == 1 else None

    @staticmethod
    def _serialize_delivery_trace(
        *,
        snapshot: _DeliverySnapshot,
        trace: LogisticsTrace | None,
        cooldown_active: bool = False,
        cooldown_remaining_seconds: int = 0,
    ) -> dict[str, Any]:
        carrier_code, display_name, needs_phone_tail = resolve_carrier_code(
            snapshot.logistics_company
        )
        transit_state = (
            str(trace.transit_state or LogisticsTransitState.UNKNOWN.value)
            if trace is not None
            else LogisticsTransitState.UNKNOWN.value
        )
        traces = _parse_traces_json(trace.traces_json) if trace is not None else []
        return {
            "delivery_id": snapshot.delivery_id,
            "delivery_no": snapshot.delivery_no,
            "order_id": snapshot.order_id,
            "order_no": snapshot.order_no,
            "delivery_status": snapshot.delivery_status,
            "logistics_company": snapshot.logistics_company,
            "carrier_code": carrier_code,
            "carrier_name": display_name or snapshot.logistics_company,
            "tracking_no": snapshot.tracking_no,
            "has_tracking": bool(snapshot.tracking_no),
            "needs_phone_tail": bool(needs_phone_tail),
            "provider": str(trace.provider or "") if trace is not None else "",
            "transit_state": transit_state,
            "latest_route_context": (
                str(trace.latest_context or "") if trace is not None else ""
            ),
            "latest_route_location": (
                str(trace.latest_location or "") if trace is not None else ""
            ),
            "latest_route_time": (
                trace.latest_node_time.isoformat()
                if (trace is not None and trace.latest_node_time is not None)
                else None
            ),
            "signed_at": (
                trace.signed_at.isoformat()
                if (trace is not None and trace.signed_at is not None)
                else None
            ),
            "is_terminal": bool(trace.is_terminal) if trace is not None else False,
            "needs_sign_confirm": bool(
                transit_state == LogisticsTransitState.SIGNED.value
                and snapshot.delivery_status == DeliveryStatus.SHIPPED.value
            ),
            "subscribe_status": (
                str(trace.subscribe_status or LogisticsSubscribeStatus.NONE.value)
                if trace is not None
                else LogisticsSubscribeStatus.NONE.value
            ),
            "last_queried_at": (
                trace.last_queried_at.isoformat()
                if (trace is not None and trace.last_queried_at is not None)
                else None
            ),
            "last_error": str(trace.last_error or "") if trace is not None else "",
            "official_query_url": resolve_official_query_url(
                snapshot.logistics_company, snapshot.tracking_no
            ),
            "cooldown_active": bool(cooldown_active),
            "cooldown_remaining_seconds": int(cooldown_remaining_seconds),
            "traces": traces,
        }

    def get_trace_for_delivery(
        self,
        delivery_id: int,
        *,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        """Return cached trace snapshot for a delivery (scope-checked, supplier-isolated)."""
        snapshot = self._load_delivery_snapshot(delivery_id=delivery_id, ctx=ctx)
        if not snapshot.tracking_no:
            return self._serialize_delivery_trace(snapshot=snapshot, trace=None)

        carrier_code, _display_name, _needs_tail = resolve_carrier_code(
            snapshot.logistics_company
        )
        trace = self._find_trace_row(carrier_code, snapshot.tracking_no)
        cooldown_active, remaining = self._compute_cooldown_state(
            trace,
            now=_now_naive(),
            cooldown_secs=self._cooldown_seconds(),
        )
        return self._serialize_delivery_trace(
            snapshot=snapshot,
            trace=trace,
            cooldown_active=cooldown_active,
            cooldown_remaining_seconds=remaining,
        )

    def refresh_trace_for_delivery(
        self,
        delivery_id: int,
        *,
        force: bool = False,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        """Manually refresh a delivery's logistics trace with cooldown protection."""
        snapshot = self._load_delivery_snapshot(delivery_id=delivery_id, ctx=ctx)
        if not snapshot.tracking_no:
            raise BusinessError("该发货单尚未填写物流单号，请先上传单号后再刷新路由")

        carrier_code, display_name, _needs_tail = resolve_carrier_code(
            snapshot.logistics_company
        )
        phone_tail = extract_phone_tail(snapshot.consignee_phone)
        existing = self._find_trace_row(carrier_code, snapshot.tracking_no)
        now = _now_naive()
        cooldown_secs = self._cooldown_seconds()

        if not force and existing is not None:
            cooldown_active, remaining = self._compute_cooldown_state(
                existing, now=now, cooldown_secs=cooldown_secs
            )
            if cooldown_active:
                return self._serialize_delivery_trace(
                    snapshot=snapshot,
                    trace=existing,
                    cooldown_active=True,
                    cooldown_remaining_seconds=remaining,
                )
            if (
                int(existing.is_terminal or 0) == 1
                and not (existing.last_error or "").strip()
                and bool(_parse_traces_json(existing.traces_json))
            ):
                return self._serialize_delivery_trace(
                    snapshot=snapshot,
                    trace=existing,
                    cooldown_active=False,
                    cooldown_remaining_seconds=0,
                )

        trace, _result = self.refresh_trace_by_key(
            carrier_code=carrier_code,
            tracking_no=snapshot.tracking_no,
            carrier_name=display_name or snapshot.logistics_company,
            phone_tail=phone_tail,
            try_subscribe=True,
        )
        return self._serialize_delivery_trace(
            snapshot=snapshot,
            trace=trace,
            cooldown_active=False,
            cooldown_remaining_seconds=0,
        )

    def handle_webhook(
        self,
        provider: str,
        payload_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Verify signature and idempotently merge pushed milestones into logistics_trace."""
        normalized_provider = (provider or "").strip().lower()
        secret = str(current_app.config.get("LOGISTICS_WEBHOOK_SECRET", "") or "").strip()
        if not secret:
            raise PermissionDeniedError("未配置物流回调签名密钥（LOGISTICS_WEBHOOK_SECRET）")

        client = self._build_client(provider_override=normalized_provider)
        try:
            results = client.verify_and_parse_webhook_items(payload_data, secret=secret)
        except LogisticsWebhookAuthError as exc:
            raise PermissionDeniedError(str(exc)) from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        now = _now_naive()
        updated_nos: list[str] = []
        try:
            for item in results:
                resolved_code, display_name, _needs_tail = resolve_carrier_code(
                    item.carrier_code
                )
                trace = self._find_trace_row(resolved_code, item.tracking_no)
                if trace is None:
                    trace = self._upsert_trace_row(
                        carrier_code=resolved_code,
                        carrier_name=display_name,
                        tracking_no=item.tracking_no,
                        phone_tail="",
                        provider=normalized_provider,
                    )
                self._apply_query_result(trace, item, now=now, from_webhook=True)
                trace.subscribe_status = LogisticsSubscribeStatus.SUBSCRIBED.value
                updated_nos.append(item.tracking_no)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        return {
            "provider": normalized_provider,
            "processed": len(updated_nos),
            "updated_tracking_nos": updated_nos,
        }

    @staticmethod
    def get_traces_map_for_deliveries(
        deliveries: Sequence[tuple[str, str]],
    ) -> TraceLookupIndex:
        """Batch-load trace summaries in one query into a deterministic TraceLookupIndex."""
        tracking_nos = {
            str(tracking_no or "").strip()
            for _carrier, tracking_no in deliveries
            if str(tracking_no or "").strip()
        }
        if not tracking_nos:
            return TraceLookupIndex()

        rows = db.session.scalars(
            select(LogisticsTrace)
            .where(LogisticsTrace.tracking_no.in_(tracking_nos))
            .order_by(LogisticsTrace.id.desc())
        ).all()

        by_pair: dict[tuple[str, str], dict[str, Any]] = {}
        by_tracking_no: dict[str, dict[str, Any]] = {}
        for row in rows:
            summary: dict[str, Any] = {
                "carrier_code": row.carrier_code,
                "carrier_name": row.carrier_name or "",
                "tracking_no": row.tracking_no,
                "transit_state": row.transit_state or LogisticsTransitState.UNKNOWN.value,
                "latest_route_context": row.latest_context or "",
                "latest_route_location": row.latest_location or "",
                "latest_route_time": (
                    row.latest_node_time.isoformat() if row.latest_node_time else None
                ),
                "signed_at": row.signed_at.isoformat() if row.signed_at else None,
                "is_terminal": bool(row.is_terminal),
                "last_queried_at": (
                    row.last_queried_at.isoformat() if row.last_queried_at else None
                ),
                "trace_error": row.last_error or "",
            }
            by_pair.setdefault((row.carrier_code, row.tracking_no), summary)
            by_tracking_no.setdefault(row.tracking_no, summary)
        return TraceLookupIndex(by_pair=by_pair, by_tracking_no=by_tracking_no)

    @staticmethod
    def lookup_trace_summary(
        trace_index: TraceLookupIndex,
        logistics_company: str,
        tracking_no: str,
    ) -> dict[str, Any] | None:
        """Resolve trace summary using canonical carrier code with tracking_no fallback."""
        trimmed_no = (tracking_no or "").strip()
        if not trimmed_no or not trace_index.by_tracking_no:
            return None
        carrier_code, _name, _tail = resolve_carrier_code(logistics_company or "")
        return trace_index.by_pair.get(
            (carrier_code, trimmed_no)
        ) or trace_index.by_tracking_no.get(trimmed_no)

    def poll_due_traces(self, limit: int = 100) -> dict[str, int]:
        now = _now_naive()
        max_age_days = max(
            int(current_app.config.get("LOGISTICS_POLL_MAX_AGE_DAYS", 30) or 30), 1
        )
        cutoff = now - timedelta(days=max_age_days)

        due_rows = db.session.scalars(
            select(LogisticsTrace)
            .where(
                LogisticsTrace.is_terminal == 0,
                LogisticsTrace.next_poll_at.is_(None)
                | (LogisticsTrace.next_poll_at <= now),
                LogisticsTrace.created_at.is_(None)
                | (LogisticsTrace.created_at >= cutoff),
            )
            .order_by(LogisticsTrace.next_poll_at.asc(), LogisticsTrace.id.asc())
            .limit(max(int(limit), 1))
        ).all()

        queue = [
            (
                row.carrier_code,
                row.carrier_name or "",
                row.tracking_no,
                row.phone_tail or "",
            )
            for row in due_rows
        ]
        db.session.rollback()

        polled = 0
        updated = 0
        signed = 0
        failed = 0
        for carrier_code, carrier_name, tracking_no, phone_tail in queue:
            polled += 1
            try:
                refreshed, query_result = self.refresh_trace_by_key(
                    carrier_code=carrier_code,
                    tracking_no=tracking_no,
                    carrier_name=carrier_name,
                    phone_tail=phone_tail,
                    try_subscribe=False,
                )
                if query_result.ok:
                    updated += 1
                    if refreshed.transit_state == LogisticsTransitState.SIGNED.value:
                        signed += 1
                else:
                    failed += 1
            except Exception:
                db.session.rollback()
                failed += 1
                logger.warning(
                    "Polling logistics trace (%s, %s) failed",
                    carrier_code,
                    tracking_no,
                    exc_info=True,
                )

        return {
            "polled": polled,
            "updated": updated,
            "signed": signed,
            "failed": failed,
        }
