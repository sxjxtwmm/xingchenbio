"""Controlled read + low-risk application-write MCP tools, resources, and prompts for XingChenBio ERP.

Security & business-invariant boundaries:
1. Every tool receives an authenticated live `RequestContext` and delegates to existing
   ERP services/repositories (no raw SQL bypass of RBAC, data scope, or AuditLog).
2. Inventory batch / alert / FEFO tools enforce `SUPPLIER_SOURCE_VIEW_PERMS` masking
   (sales can see cost/purchase_price, never supplier_id/supplier_name/purchase source).
3. Controlled write tools are restricted strictly to non-stock-deducting, non-financial-
   settlement applications:
   - `order_create`: hardcoded `paid=False`, `is_exclude_stat=0`, `order_type=NORMAL`
     (never posts payment ledger or pre-deducts/locks stock).
   - `fulfillment_create_return_application`: hardcoded `auto_store=False`
     (always submits `APPLY` application; warehouse QC/restock stays in ERP).
   - `fulfillment_create_sample_application`: always submits `INIT` application
     (warehouse sample outbound stays in ERP).
4. High-risk stock execution (`ship_order`, `deduct_fefo`, `inbound_batch`, `lock_batch`,
   `update_return_status`, `update_sample_status`, etc.) and financial payout/approval
   mutations (`record_payment`, `record_refund`, `approve_refund`, `reject_refund`,
   `settle_monthly_statement`, etc.) are intentionally NOT exposed.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import math
from typing import Any

from flask import current_app
from pydantic import ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select

from app.api.v1.inventory import _enrich_batch_flags, _mask_supplier_source
from app.core.constants import (
    DELETED_AT_ZERO,
    CustomerFollowStage,
    DataScope,
    DeliveryType,
    FollowUpLostReason,
    FollowUpType,
    OrderChannel,
    OrderItemType,
    OrderStatus,
    OrderType,
    QualityStatus,
    RefundKind,
    ReturnStatus,
    ReturnType,
    SampleStatus,
    SettlementType,
    StatementStatus,
    TaxpayerType,
)
from app.core.context import RequestContext
from app.core.exceptions import PermissionDeniedError, StockShortageError
from app.core.permissions import SUPPLIER_SOURCE_VIEW_PERMS
from app.extensions import db
from app.mcp.protocol import McpServer, PromptArgDef, PromptDef, ResourceDef, ToolDef
from app.models.inventory import InventoryBatch
from app.models.org import Shop, Warehouse
from app.repositories.inventory_repo import InventoryRepository
from app.schemas.base import AppSchema
from app.schemas.customer import (
    CustomerFollowUpCreateSchema,
    CustomerQuerySchema,
    FollowUpTaskQuerySchema,
)
from app.schemas.inventory import ExpiryAlertQuerySchema
from app.schemas.order import (
    MonthlyStatementQuerySchema,
    OrderCreateSchema,
    OrderItemInput,
    OrderQuerySchema,
    RefundQuerySchema,
    SalesReturnCreateSchema,
    SalesReturnItemInput,
    SalesReturnQuerySchema,
    SampleItemInput,
    SampleOrderCreateSchema,
    SampleQuerySchema,
)
from app.services.cost_service import list_sku_cost_catalog
from app.services.customer_service import CustomerService
from app.services.finance_service import FinanceService
from app.services.inventory_service import InventoryService, plan_fefo_allocations
from app.services.order_service import OrderService
from app.services.report_service import ReportService
from app.utils.date_util import today_business, validate_date_range
from app.utils.query_util import escape_like

_REPORT_MAX_RANGE_DAYS = 366

_inventory_service = InventoryService()
_inventory_repo = InventoryRepository()
_order_service = OrderService()
_finance_service = FinanceService()
_report_service = ReportService()
_customer_service = CustomerService()

BLOCKED_HIGH_RISK_OPERATIONS: tuple[str, ...] = (
    "ship_order",
    "ship_order_batch",
    "sign_delivery",
    "update_return_status",
    "update_sample_status",
    "inbound_batch",
    "inbound_batches_bulk",
    "deduct_fefo",
    "deduct_specific_batch",
    "lock_batch",
    "unlock_batch",
    "scrap_batch",
    "return_to_supplier_outbound",
    "record_payment",
    "record_refund",
    "approve_refund",
    "reject_refund",
    "record_receivable_adjustment",
    "settle_brush_cost",
    "confirm_monthly_statement",
    "settle_monthly_statement",
    "delete_order",
    "cancel_order",
    "delete_customer",
    "merge_customers",
)


_ORDER_VIEW_PERMS: frozenset[str] = frozenset({
    "order:write",
    "order:assign",
    "fulfillment:ship",
    "fulfillment:return",
    "fulfillment:sample",
    "finance:read",
    "finance:write",
    "finance:approve",
    "report:read",
})


def _can_view_supplier_source(ctx: RequestContext) -> bool:
    return bool(
        ctx.is_super_admin
        or any(ctx.has_permission(p) for p in SUPPLIER_SOURCE_VIEW_PERMS)
    )


def _assert_order_view_perm(ctx: RequestContext) -> None:
    if not ctx.is_super_admin and not any(ctx.has_permission(p) for p in _ORDER_VIEW_PERMS):
        raise PermissionDeniedError("当前角色无权查看销售订单")


def _page_envelope(items: list[Any], *, total: int, page: int, page_size: int) -> dict[str, Any]:
    return {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": math.ceil(total / page_size) if page_size else 0,
        },
    }


# ---------------------------------------------------------------------------
# Tool Input Schemas
# ---------------------------------------------------------------------------


class _EmptyInput(AppSchema):
    pass


class _SkuSearchInput(AppSchema):
    keyword: str | None = Field(default=None, max_length=100, description="SKU编码/CAS号/商品名/别名关键词")
    warehouse_id: int | None = Field(default=None, ge=1, description="按指定仓库汇总实时可用库存与参考成本")
    limit: int = Field(default=50, ge=1, le=200, description="返回条数上限（默认 50，最大 200）")


class _StockSummaryInput(AppSchema):
    warehouse_id: int | None = Field(default=None, ge=1, description="可选仓库ID")
    exclude_expired: bool = Field(default=False, description="是否排除已过期批次（默认 false）")


class _BatchListInput(AppSchema):
    warehouse_id: int | None = Field(default=None, ge=1)
    sku_id: int | None = Field(default=None, ge=1)
    supplier_id: int | None = Field(
        default=None,
        ge=1,
        description="按供应商ID筛选（仅持有供应商查看权限的角色可用，销售角色禁止使用）",
    )
    in_stock_only: bool = Field(default=True, description="是否仅返回当前库存 > 0 的批次")
    keyword: str | None = Field(default=None, max_length=100, description="批号/入库单号/品名模糊搜索")
    limit: int = Field(default=100, ge=1, le=200, description="返回批次条数上限（默认 100，最大 200）")


class _FefoPreviewInput(AppSchema):
    warehouse_id: int = Field(..., ge=1, description="发货仓库ID")
    sku_id: int = Field(..., ge=1, description="商品SKU ID")
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4, description="待模拟出库的基准单位数量")


class _OrderIdInput(AppSchema):
    order_id: int = Field(..., ge=1, description="销售订单ID")


class _ReturnIdInput(AppSchema):
    return_id: int = Field(..., ge=1, description="销售退货单ID")


class _StatementIdInput(AppSchema):
    statement_id: int = Field(..., ge=1, description="月结对账单ID")


class _DashboardInput(AppSchema):
    start_date: date | None = Field(default=None, description="起始日期 YYYY-MM-DD（跨度最多 366 天）")
    end_date: date | None = Field(default=None, description="结束日期 YYYY-MM-DD")
    entity_id: int | None = Field(default=None, ge=1, description="经营主体ID")
    taxpayer_type: TaxpayerType | None = Field(default=None, description="纳税人类型")


class _SkuVelocityInput(_DashboardInput):
    limit: int = Field(default=50, ge=1, le=200, description="排行返回条数上限")


class _GiftSummaryInput(_DashboardInput):
    shop_id: int | None = Field(default=None, ge=1, description="店铺ID")
    customer_id: int | None = Field(default=None, ge=1, description="客户ID")
    line_type: OrderItemType | None = Field(
        default=None, description="免费行类型：仅允许 GIFT / SAMPLE / COMP"
    )
    limit: int = Field(default=200, ge=1, le=1000, description="明细返回条数上限")

    @model_validator(mode="after")
    def _validate_gift_line_type(self) -> _GiftSummaryInput:
        if self.line_type == OrderItemType.NORMAL:
            raise ValueError("line_type 仅支持 GIFT / SAMPLE / COMP，不能传 NORMAL")
        return self


class McpOrderCreateInput(AppSchema):
    """MCP 受控建单入参：强制未收款(paid=False)、非刷单、不预扣/预锁库存。"""

    model_config = ConfigDict(
        from_attributes=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    shop_id: int = Field(..., ge=1, description="下单店铺ID")
    order_channel: OrderChannel | None = Field(
        default=None, description="订单渠道：ONLINE / OFFLINE"
    )
    platform_order_no: str = Field(default="", max_length=64, description="线上平台单号（ONLINE 必填）")
    customer_id: int = Field(..., ge=1, description="客户ID")
    employee_id: int | None = Field(default=None, ge=1, description="归属销售员工ID（可选）")
    consignee: str = Field(default="", max_length=50)
    consignee_phone: str = Field(default="", max_length=20)
    consignee_address: str = Field(default="", max_length=255)
    settlement_type: SettlementType | None = Field(
        default=None, description="结算方式：PREPAID 现结 / MONTHLY 月结"
    )
    idempotency_key: str = Field(
        default="", max_length=64, description="推荐传入幂等键，防止 AI 重试重复建单"
    )
    remark: str = Field(default="", max_length=500)
    source_order_id: int | None = Field(default=None, ge=1, description="补发关联原订单ID")
    source_return_id: int | None = Field(default=None, ge=1, description="补发关联退货单ID")
    items: list[OrderItemInput] = Field(..., min_length=1, max_length=500)


class McpReturnApplicationInput(AppSchema):
    """MCP 受控退货申请入参：禁止 auto_store，强制仅提交 APPLY 申请单，由仓管收货质检入库。"""

    model_config = ConfigDict(
        from_attributes=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    order_id: int = Field(..., ge=1, description="原销售订单ID")
    warehouse_id: int = Field(default=0, ge=0, description="退回仓库ID（仅退款可填 0）")
    logistics_company: str = Field(default="", max_length=64)
    tracking_no: str = Field(default="", max_length=64)
    return_reason: str = Field(default="", max_length=255)
    remark: str = Field(default="", max_length=500)
    items: list[SalesReturnItemInput] = Field(..., min_length=1)


class McpSampleItemInput(AppSchema):
    """MCP 受控寄样明细入参：禁止指定 batch_id，实际出库批次由仓管在 ERP 执行。"""

    model_config = ConfigDict(
        from_attributes=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    sku_id: int = Field(..., ge=1, description="商品SKU ID")
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4, description="样品数量")
    unit: str = Field(default="", max_length=20, description="样品单位，如 g / ml / kg / L")
    sample_fee: Decimal = Field(default=Decimal("0.00"), ge=0, description="单行样品费（>= 0）")

    @field_validator("sample_fee")
    @classmethod
    def _validate_item_sample_fee(cls, value: Decimal) -> Decimal:
        if value < Decimal("0"):
            raise ValueError("每个 SKU 样品费最小只能为 0 元，不能为负数")
        return value.quantize(Decimal("0.01"))


class McpSampleApplicationInput(AppSchema):
    """MCP 受控寄样申请入参：禁止 tracking_no/logistics_company/batch_id，强制仅创建 INIT 申请单，绝不扣减库存。"""

    model_config = ConfigDict(
        from_attributes=True,
        str_strip_whitespace=True,
        extra="forbid",
    )

    shop_id: int = Field(..., ge=1, description="申请店铺ID")
    customer_id: int = Field(..., ge=1, description="客户ID")
    warehouse_id: int = Field(
        default=0,
        ge=0,
        description="意向出库仓库ID（可选，仅作申请参考；MCP 始终仅创建 INIT 申请单，不扣减库存）",
    )
    employee_id: int | None = Field(default=None, ge=1, description="跟进销售员工ID（可选）")
    consignee: str = Field(default="", max_length=50)
    consignee_phone: str = Field(default="", max_length=32)
    consignee_address: str = Field(default="", max_length=255)
    sample_fee: Decimal | None = Field(default=None, ge=0, description="整单样品费（可选，>= 0）")
    shipping_fee: Decimal = Field(default=Decimal("0.00"), ge=0, description="预估运费（>= 0）")
    remark: str = Field(default="", max_length=500)
    items: list[McpSampleItemInput] = Field(..., min_length=1)

    @field_validator("sample_fee")
    @classmethod
    def _validate_order_sample_fee(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value < Decimal("0"):
            raise ValueError("样品费最小只能为 0 元，不能为负数")
        return value.quantize(Decimal("0.01")) if value is not None else None


class _CustomerTimelineInput(AppSchema):
    customer_id: int = Field(..., ge=1, description="客户ID")
    event_type: str = Field(
        default="ALL",
        max_length=20,
        description="事件过滤：ALL / FOLLOW_UP / TRADE / FULFILLMENT / FINANCE / POOL",
    )


class McpCustomerFollowUpCreateInput(AppSchema):
    """MCP 客户跟进记录提交参数。"""

    model_config = ConfigDict(extra="forbid", from_attributes=True, str_strip_whitespace=True)

    customer_id: int = Field(..., ge=1, description="客户ID")
    follow_type: FollowUpType = Field(default=FollowUpType.WECHAT, description="跟进方式")
    stage: CustomerFollowStage = Field(default=CustomerFollowStage.CONTACTING, description="当前跟进阶段")
    contact_id: int | None = Field(default=None, ge=1, description="关联联系人ID（可选）")
    expected_amount: Decimal | None = Field(default=None, ge=0, description="预计/报价意向金额（可选）")
    lost_reason: FollowUpLostReason | None = Field(default=None, description="流失原因（仅 stage=LOST 有效）")
    content: str = Field(..., min_length=1, max_length=2000, description="本次沟通纪要")
    next_follow_at: datetime | None = Field(default=None, description="下次计划跟进时间（ISO8601，可选）")
    next_plan: str = Field(default="", max_length=500, description="下一步行动计划（可选）")
    interested_products: list[str] | None = Field(default=None, description="顺带补充的关注商品（可选）")


# ---------------------------------------------------------------------------
# Tool Handlers
# ---------------------------------------------------------------------------


def _handle_org_list_shops_and_warehouses(_args: _EmptyInput, ctx: RequestContext) -> dict[str, Any]:
    shop_stmt = select(Shop).where(Shop.deleted_at == DELETED_AT_ZERO, Shop.status == 1)
    if not ctx.is_super_admin and ctx.data_scope == DataScope.SHOP.value:
        allowed = list(ctx.shop_ids or [])
        if allowed:
            shop_stmt = shop_stmt.where(Shop.id.in_(allowed))
        else:
            shop_stmt = shop_stmt.where(Shop.id == -1)
    shops = db.session.scalars(shop_stmt.order_by(Shop.id.asc())).all()
    warehouses = db.session.scalars(
        select(Warehouse)
        .where(Warehouse.deleted_at == DELETED_AT_ZERO, Warehouse.is_enable == 1)
        .order_by(Warehouse.id.asc())
    ).all()
    return {
        "shops": [
            {
                "id": s.id,
                "shop_name": s.shop_name,
                "platform": s.platform,
                "entity_id": s.entity_id,
            }
            for s in shops
        ],
        "warehouses": [
            {
                "id": w.id,
                "warehouse_code": w.warehouse_code,
                "warehouse_name": w.warehouse_name,
            }
            for w in warehouses
        ],
    }


def _handle_partner_search_customers(args: CustomerQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    items, total = _customer_service.list_customers(query=args, ctx=ctx)
    return _page_envelope(items, total=total, page=args.page, page_size=args.page_size)


def _handle_partner_list_follow_up_tasks(
    args: FollowUpTaskQuerySchema, ctx: RequestContext
) -> dict[str, Any]:
    return _customer_service.list_follow_up_tasks(query=args, ctx=ctx)


def _handle_partner_get_customer_timeline(
    args: _CustomerTimelineInput, ctx: RequestContext
) -> dict[str, Any]:
    return _customer_service.get_customer_timeline(
        customer_id=args.customer_id,
        event_type=args.event_type,
        ctx=ctx,
    )


def _handle_partner_create_follow_up(
    args: McpCustomerFollowUpCreateInput, ctx: RequestContext
) -> dict[str, Any]:
    payload = CustomerFollowUpCreateSchema(
        follow_type=args.follow_type,
        stage=args.stage,
        contact_id=args.contact_id,
        expected_amount=args.expected_amount,
        lost_reason=args.lost_reason,
        content=args.content,
        next_follow_at=args.next_follow_at,
        next_plan=args.next_plan,
        interested_products=args.interested_products,
    )
    return _customer_service.create_follow_up(
        customer_id=args.customer_id,
        payload=payload,
        ctx=ctx,
    )


def _handle_product_search_skus(args: _SkuSearchInput, _ctx: RequestContext) -> dict[str, Any]:
    items = list_sku_cost_catalog(
        keyword=args.keyword,
        warehouse_id=args.warehouse_id,
        limit=args.limit,
    )
    return {"items": items, "count": len(items)}


def _handle_inventory_stock_summary(args: _StockSummaryInput, _ctx: RequestContext) -> dict[str, Any]:
    rows = _inventory_repo.sum_stock_by_sku(
        warehouse_id=args.warehouse_id,
        exclude_expired=args.exclude_expired,
    )
    return {"items": rows, "count": len(rows)}


def _handle_inventory_list_batches(args: _BatchListInput, ctx: RequestContext) -> dict[str, Any]:
    can_view_supplier = _can_view_supplier_source(ctx)
    if args.supplier_id is not None and not can_view_supplier:
        raise PermissionDeniedError("当前角色无供应商来源查看权限，禁止按 supplier_id 筛选库存批次")

    stmt = select(InventoryBatch).where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
    if args.warehouse_id is not None:
        stmt = stmt.where(InventoryBatch.warehouse_id == args.warehouse_id)
    if args.sku_id is not None:
        stmt = stmt.where(InventoryBatch.sku_id == args.sku_id)
    if args.supplier_id is not None:
        stmt = stmt.where(InventoryBatch.supplier_id == args.supplier_id)
    if args.in_stock_only:
        stmt = stmt.where(InventoryBatch.stock_qty > 0)
    if args.keyword:
        like = escape_like(args.keyword)
        if can_view_supplier:
            stmt = stmt.where(
                InventoryBatch.batch_no.ilike(like, escape="\\")
                | InventoryBatch.inbound_no.ilike(like, escape="\\")
                | InventoryBatch.goods_name.ilike(like, escape="\\")
            )
        else:
            # 销售角色不得通过采购入库单号反查批次
            stmt = stmt.where(
                InventoryBatch.batch_no.ilike(like, escape="\\")
                | InventoryBatch.goods_name.ilike(like, escape="\\")
            )

    today = today_business()
    total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.session.scalars(
        stmt.order_by(InventoryBatch.expire_date.asc(), InventoryBatch.id.asc()).limit(args.limit)
    ).all()
    items = [
        _mask_supplier_source(_enrich_batch_flags(r.to_dict(), ref_today=today), ctx)
        for r in rows
    ]
    return {"items": items, "total": total, "truncated": total > len(items)}


def _handle_inventory_expiry_alerts(args: ExpiryAlertQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    rows = _inventory_service.list_expiry_alerts(
        warning_days=args.warning_days,
        warehouse_id=args.warehouse_id,
    )
    items = [_mask_supplier_source(_enrich_batch_flags(row), ctx) for row in rows]
    return {"items": items, "count": len(items), "warning_days": args.warning_days}


def _handle_inventory_preview_fefo(args: _FefoPreviewInput, _ctx: RequestContext) -> dict[str, Any]:
    candidates = _inventory_repo.list_fefo_candidates(
        warehouse_id=args.warehouse_id,
        sku_id=args.sku_id,
        for_update=False,
    )
    available_total = sum((Decimal(b.available_qty) for b in candidates), Decimal("0.0000"))
    try:
        slices = plan_fefo_allocations(
            [
                {
                    "id": b.id,
                    "batch_no": b.batch_no,
                    "available_qty": b.available_qty,
                    "purchase_price": b.purchase_price,
                    "expire_date": b.expire_date,
                }
                for b in candidates
            ],
            args.qty,
        )
        total_cost = sum((s.qty * s.cost_price for s in slices), Decimal("0.0000")).quantize(
            Decimal("0.01")
        )
        return {
            "dry_run": True,
            "sufficient": True,
            "warehouse_id": args.warehouse_id,
            "sku_id": args.sku_id,
            "requested_qty": args.qty,
            "available_total": available_total,
            "shortage_qty": Decimal("0.0000"),
            "estimated_cost": total_cost,
            "allocations": [
                {
                    "batch_id": s.batch_id,
                    "batch_no": s.batch_no,
                    "qty": s.qty,
                    "cost_price": s.cost_price,
                    "expire_date": s.expire_date,
                }
                for s in slices
            ],
        }
    except StockShortageError:
        shortage = max(args.qty - available_total, Decimal("0.0000"))
        return {
            "dry_run": True,
            "sufficient": False,
            "warehouse_id": args.warehouse_id,
            "sku_id": args.sku_id,
            "requested_qty": args.qty,
            "available_total": available_total,
            "shortage_qty": shortage,
            "estimated_cost": None,
            "allocations": [],
        }


def _handle_order_list(args: OrderQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    _assert_order_view_perm(ctx)
    items, total = _order_service.list_orders(query=args, ctx=ctx)
    return _page_envelope(items, total=total, page=args.page, page_size=args.page_size)


def _handle_order_get_detail(args: _OrderIdInput, ctx: RequestContext) -> dict[str, Any]:
    _assert_order_view_perm(ctx)
    return _order_service.get_order_detail(order_id=args.order_id, ctx=ctx)


def _handle_fulfillment_list_returns(args: SalesReturnQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    items, total = _order_service.list_returns(query=args, ctx=ctx)
    return _page_envelope(items, total=total, page=args.page, page_size=args.page_size)


def _handle_fulfillment_get_return_detail(args: _ReturnIdInput, ctx: RequestContext) -> dict[str, Any]:
    return _order_service.get_return_detail(return_id=args.return_id, ctx=ctx)


def _handle_fulfillment_list_samples(args: SampleQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    items, total = _order_service.list_samples(query=args, ctx=ctx)
    return _page_envelope(items, total=total, page=args.page, page_size=args.page_size)


def _handle_finance_list_refunds(args: RefundQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    items, total = _finance_service.list_refunds(query=args, ctx=ctx)
    return _page_envelope(items, total=total, page=args.page, page_size=args.page_size)


def _handle_finance_list_statements(args: MonthlyStatementQuerySchema, ctx: RequestContext) -> dict[str, Any]:
    items, total, summary = _finance_service.list_monthly_statements(query=args, ctx=ctx)
    data = _page_envelope(items, total=total, page=args.page, page_size=args.page_size)
    data["summary"] = summary
    return data


def _handle_finance_get_statement_detail(args: _StatementIdInput, ctx: RequestContext) -> dict[str, Any]:
    return _finance_service.get_monthly_statement_detail(statement_id=args.statement_id, ctx=ctx)


def _handle_report_dashboard(args: _DashboardInput, ctx: RequestContext) -> dict[str, Any]:
    validate_date_range(args.start_date, args.end_date, max_days=_REPORT_MAX_RANGE_DAYS)
    return _report_service.get_dashboard_summary(
        start_date=args.start_date,
        end_date=args.end_date,
        entity_id=args.entity_id,
        taxpayer_type=args.taxpayer_type.value if args.taxpayer_type else None,
        ctx=ctx,
    )


def _handle_report_sku_velocity(args: _SkuVelocityInput, ctx: RequestContext) -> dict[str, Any]:
    validate_date_range(args.start_date, args.end_date, max_days=_REPORT_MAX_RANGE_DAYS)
    return _report_service.get_sku_velocity(
        start_date=args.start_date,
        end_date=args.end_date,
        entity_id=args.entity_id,
        taxpayer_type=args.taxpayer_type.value if args.taxpayer_type else None,
        limit=args.limit,
        ctx=ctx,
    )


def _handle_report_gift_summary(args: _GiftSummaryInput, ctx: RequestContext) -> dict[str, Any]:
    validate_date_range(args.start_date, args.end_date, max_days=_REPORT_MAX_RANGE_DAYS)
    return _report_service.get_gift_summary(
        start_date=args.start_date,
        end_date=args.end_date,
        entity_id=args.entity_id,
        taxpayer_type=args.taxpayer_type.value if args.taxpayer_type else None,
        shop_id=args.shop_id,
        customer_id=args.customer_id,
        line_type=args.line_type.value if args.line_type else None,
        limit=args.limit,
        ctx=ctx,
    )


# --- Controlled Low-Risk Application Write Handlers ---


def _handle_order_create(args: McpOrderCreateInput, ctx: RequestContext) -> dict[str, Any]:
    # 硬编码 paid=False、is_exclude_stat=0、order_type=NORMAL：
    # MCP 仅允许创建未收款销售草稿/挂账单，不自动生成收款流水，不预锁/预扣库存。
    payload = OrderCreateSchema(
        shop_id=args.shop_id,
        order_channel=args.order_channel,
        platform_order_no=args.platform_order_no,
        order_type=OrderType.NORMAL,
        customer_id=args.customer_id,
        employee_id=args.employee_id,
        consignee=args.consignee,
        consignee_phone=args.consignee_phone,
        consignee_address=args.consignee_address,
        is_exclude_stat=0,
        paid=False,
        settlement_type=args.settlement_type,
        idempotency_key=args.idempotency_key,
        remark=args.remark,
        source_order_id=args.source_order_id,
        source_return_id=args.source_return_id,
        items=args.items,
    )
    return _order_service.create_order(
        payload=payload,
        operator_employee_id=ctx.employee_id,
        ctx=ctx,
    )


def _handle_create_return_application(
    args: McpReturnApplicationInput, ctx: RequestContext
) -> dict[str, Any]:
    # 硬编码 auto_store=False：MCP 仅提交退货申请（APPLY），真实质检回库必须由仓管在 ERP 中执行。
    payload = SalesReturnCreateSchema(
        order_id=args.order_id,
        warehouse_id=args.warehouse_id,
        logistics_company=args.logistics_company,
        tracking_no=args.tracking_no,
        return_reason=args.return_reason,
        remark=args.remark,
        auto_store=False,
        items=args.items,
    )
    return _order_service.create_sales_return(
        payload=payload,
        operator_id=ctx.employee_id,
        ctx=ctx,
    )


def _handle_create_sample_application(
    args: McpSampleApplicationInput, ctx: RequestContext
) -> dict[str, Any]:
    payload = SampleOrderCreateSchema(
        shop_id=args.shop_id,
        customer_id=args.customer_id,
        warehouse_id=args.warehouse_id,
        employee_id=args.employee_id,
        consignee=args.consignee,
        consignee_phone=args.consignee_phone,
        consignee_address=args.consignee_address,
        sample_fee=args.sample_fee,
        shipping_fee=args.shipping_fee,
        logistics_company="",
        tracking_no="",
        remark=args.remark,
        items=[
            SampleItemInput(
                sku_id=item.sku_id,
                quantity=item.quantity,
                unit=item.unit,
                sample_fee=item.sample_fee,
                batch_id=None,
            )
            for item in args.items
        ],
    )
    return _order_service.create_sample_order(
        payload=payload,
        operator_employee_id=ctx.employee_id,
        ctx=ctx,
        allow_auto_ship=False,
    )


# ---------------------------------------------------------------------------
# Resources & Prompts
# ---------------------------------------------------------------------------


def _read_whoami(ctx: RequestContext) -> dict[str, Any]:
    return {
        "user_id": ctx.user_id,
        "employee_id": ctx.employee_id,
        "username": ctx.username,
        "roles": ctx.roles,
        "data_scope": ctx.data_scope,
        "shop_ids": ctx.shop_ids,
        "is_super_admin": ctx.is_super_admin,
        "permissions": sorted(ctx.permissions),
        "can_view_supplier_source": _can_view_supplier_source(ctx),
    }


def _read_enums(_ctx: RequestContext) -> dict[str, Any]:
    return {
        "order_channel": [e.value for e in OrderChannel],
        "order_status": [e.value for e in OrderStatus],
        "order_item_type": [e.value for e in OrderItemType],
        "delivery_type": [e.value for e in DeliveryType],
        "return_type": {e.name: int(e.value) for e in ReturnType},
        "quality_status": {e.name: int(e.value) for e in QualityStatus},
        "return_status": [e.value for e in ReturnStatus],
        "sample_status": [e.value for e in SampleStatus],
        "settlement_type": [e.value for e in SettlementType],
        "refund_kind": [e.value for e in RefundKind],
        "statement_status": [e.value for e in StatementStatus],
        "taxpayer_type": [e.value for e in TaxpayerType],
    }


def _read_policy(_ctx: RequestContext) -> dict[str, Any]:
    threshold = current_app.config.get("REFUND_APPROVAL_THRESHOLD")
    return {
        "mode": "controlled_read_and_application_write",
        "write_tools_allowed": [
            "order_create (forced paid=False, never deducts/locks stock)",
            "fulfillment_create_return_application (forced auto_store=False, APPLY only)",
            "fulfillment_create_sample_application (INIT only, never deducts stock)",
        ],
        "blocked_high_risk_operations": list(BLOCKED_HIGH_RISK_OPERATIONS),
        "refund_approval_threshold": str(threshold) if threshold is not None else "disabled",
        "supplier_masking_enforced": True,
        "data_scope_enforced": True,
    }


def _build_expiry_check_prompt(args: dict[str, str]) -> list[dict[str, Any]]:
    days = args.get("warning_days") or "90"
    return [
        {
            "role": "user",
            "content": {
                "type": "text",
                "text": (
                    f"请调用 `org_list_shops_and_warehouses`、`inventory_get_stock_summary` 和 "
                    f"`inventory_get_expiry_alerts(warning_days={days})` 检查当前仓库的临期/过期及"
                    "隔离库存情况。按风险等级（已过期 > 30天内临期 > 31-90天临期 > 隔离锁定）汇总，"
                    "列出 SKU、批号、效期、可用量与锁定量，并给出清货或复检建议。"
                ),
            },
        }
    ]


def _build_order_audit_prompt(args: dict[str, str]) -> list[dict[str, Any]]:
    order_id = args["order_id"]
    return [
        {
            "role": "user",
            "content": {
                "type": "text",
                "text": (
                    f"请调用 `order_get_detail(order_id={order_id})` 和 "
                    f"`fulfillment_list_returns(order_id={order_id})` 审查订单履约进度。"
                    "若存在未发货明细，请结合 `org_list_shops_and_warehouses` 和 "
                    "`inventory_preview_fefo_allocation` 模拟 FEFO 出库批次与预估成本，"
                    "核对赠品/样品/补发行（若有）的成本快照与零应收是否一致，输出简洁核查结论。"
                ),
            },
        }
    ]


# ---------------------------------------------------------------------------
# Server Assembly
# ---------------------------------------------------------------------------


def build_erp_mcp_server() -> McpServer:
    """Instantiate and register all XingChenBio ERP MCP tools, resources, and prompts."""
    server = McpServer()

    tools: list[ToolDef] = [
        # --- Master Data & Lookup (Read-Only) ---
        ToolDef(
            name="org_list_shops_and_warehouses",
            title="List Shops & Warehouses",
            description="查询当前账号可见的启用店铺列表与启用仓库列表，用于获取 shop_id / warehouse_id。",
            input_schema=_EmptyInput,
            handler=_handle_org_list_shops_and_warehouses,
        ),
        ToolDef(
            name="partner_search_customers",
            title="Search Customers",
            description="按关键词/店铺/结算方式/公海范围检索客户列表（严格遵守当前账号数据范围）。",
            input_schema=CustomerQuerySchema,
            handler=_handle_partner_search_customers,
        ),
        ToolDef(
            name="partner_list_follow_up_tasks",
            title="List Customer Follow-Up Tasks",
            description="查询待办跟进客户队列（按已逾期/今日待跟进/超7天沉睡/掉保预警排序）及各分桶计数。",
            input_schema=FollowUpTaskQuerySchema,
            handler=_handle_partner_list_follow_up_tasks,
        ),
        ToolDef(
            name="partner_get_customer_timeline",
            title="Get Customer 360 Timeline",
            description="查询客户 360 度全景时间轴（跟进记录、打样、订单、发货、退货、收款、退款与公海流转）及联系人/授信概况。",
            input_schema=_CustomerTimelineInput,
            handler=_handle_partner_get_customer_timeline,
        ),
        ToolDef(
            name="product_search_skus",
            title="Search SKUs with Live Cost & Stock",
            description="按关键词（SKU编码/CAS号/商品名/别名）检索启用原料 SKU 及其实时参考成本与可用库存。",
            input_schema=_SkuSearchInput,
            handler=_handle_product_search_skus,
        ),
        # --- Inventory Read & FEFO Dry-Run ---
        ToolDef(
            name="inventory_get_stock_summary",
            title="Get Stock Summary by SKU",
            description="按 SKU 汇总各仓库总库存、可用库存和锁定库存（可选排除过期批次）。",
            input_schema=_StockSummaryInput,
            handler=_handle_inventory_stock_summary,
        ),
        ToolDef(
            name="inventory_list_batches",
            title="List Inventory Batches",
            description="查询库存批次明细（自动附带 is_expired / is_quarantined 标记，并对无供应商权限的销售自动脱敏供应商及采购来源）。",
            input_schema=_BatchListInput,
            handler=_handle_inventory_list_batches,
        ),
        ToolDef(
            name="inventory_get_expiry_alerts",
            title="Get Expiry Alerts",
            description="查询指定预警天数内（默认 90 天）的临期与已过期有库存批次（遵守供应商来源脱敏）。",
            input_schema=ExpiryAlertQuerySchema,
            handler=_handle_inventory_expiry_alerts,
        ),
        ToolDef(
            name="inventory_preview_fefo_allocation",
            title="Preview FEFO Allocation (Dry-Run)",
            description="只读 FEFO 批次分配预演：按效期先到期先出计算拟扣减批次、数量与预估成本，或返回缺货数量；绝不修改库存。",
            input_schema=_FefoPreviewInput,
            handler=_handle_inventory_preview_fefo,
        ),
        # --- Orders & Fulfillment (Read-Only) ---
        ToolDef(
            name="order_list",
            title="List Sales Orders",
            description="分页查询销售订单（严格遵循 SELF/SHOP/COMPANY 数据范围，默认排除刷单）。",
            input_schema=OrderQuerySchema,
            handler=_handle_order_list,
        ),
        ToolDef(
            name="order_get_detail",
            title="Get Sales Order Detail",
            description="查询单张销售订单详情，含商品行（含 GIFT/SAMPLE/COMP 成本快照）、发货单（代发供应商自动脱敏）与收退款汇总。",
            input_schema=_OrderIdInput,
            handler=_handle_order_get_detail,
        ),
        ToolDef(
            name="fulfillment_list_returns",
            title="List Sales Returns",
            description="分页查询销售退货单列表（严格遵循订单归属数据范围）。",
            input_schema=SalesReturnQuerySchema,
            handler=_handle_fulfillment_list_returns,
        ),
        ToolDef(
            name="fulfillment_get_return_detail",
            title="Get Sales Return Detail",
            description="查询单张销售退货单详情，含退货明细与质检拆行处置台账（dispositions）。",
            input_schema=_ReturnIdInput,
            handler=_handle_fulfillment_get_return_detail,
        ),
        ToolDef(
            name="fulfillment_list_samples",
            title="List Sample Requests",
            description="分页查询客户寄样/打样申请单列表（遵循数据范围）。",
            input_schema=SampleQuerySchema,
            handler=_handle_fulfillment_list_samples,
        ),
        # --- Finance & Management Reports (Read-Only, RBAC-gated) ---
        ToolDef(
            name="finance_list_refunds",
            title="List Refunds & Adjustments",
            description="分页查询退款与应收调整流水（需 finance:read / finance:write / finance:approve 权限）。",
            input_schema=RefundQuerySchema,
            handler=_handle_finance_list_refunds,
            required_perms=("finance:read", "finance:write", "finance:approve"),
        ),
        ToolDef(
            name="finance_list_monthly_statements",
            title="List Monthly Statements",
            description="分页查询客户月结对账单及逾期汇总（需 finance:read / finance:write 权限）。",
            input_schema=MonthlyStatementQuerySchema,
            handler=_handle_finance_list_statements,
            required_perms=("finance:read", "finance:write"),
        ),
        ToolDef(
            name="finance_get_monthly_statement_detail",
            title="Get Monthly Statement Detail",
            description="查询单张月结对账单详情及包含的订单应收/实收/未收明细（需 finance:read / finance:write 权限）。",
            input_schema=_StatementIdInput,
            handler=_handle_finance_get_statement_detail,
            required_perms=("finance:read", "finance:write"),
        ),
        ToolDef(
            name="report_get_dashboard",
            title="Get Management Dashboard KPIs",
            description="查询指定日期范围的经营看板 KPI（GMV、退款、净销售额、净 COGS、毛利等，遵守报表数据范围）。",
            input_schema=_DashboardInput,
            handler=_handle_report_dashboard,
        ),
        ToolDef(
            name="report_get_sku_velocity",
            title="Get SKU Velocity Ranking",
            description="查询指定日期范围的 SKU 动销与毛利排行（遵守报表数据范围）。",
            input_schema=_SkuVelocityInput,
            handler=_handle_report_sku_velocity,
        ),
        ToolDef(
            name="report_get_gift_summary",
            title="Get Gift/Sample/Comp Cost Summary",
            description="查询赠品/随单样品/赔偿补发行的成本汇总与明细（需 report:read / finance:read 权限）。",
            input_schema=_GiftSummaryInput,
            handler=_handle_report_gift_summary,
            required_perms=("report:read", "finance:read"),
        ),
        # --- Controlled Low-Risk Application Write Tools ---
        ToolDef(
            name="order_create",
            title="Create Unpaid Sales Order Draft",
            description=(
                "创建未收款销售订单（需 order:write 权限）。支持 NORMAL / GIFT / SAMPLE / COMP 明细行；"
                "强制未收款（paid=False）、非刷单，绝不预锁或扣减库存，推荐传入 idempotency_key。"
            ),
            input_schema=McpOrderCreateInput,
            handler=_handle_order_create,
            required_perms=("order:write",),
            read_only=False,
            destructive=False,
            idempotent=False,
        ),
        ToolDef(
            name="fulfillment_create_return_application",
            title="Submit Sales Return Application",
            description=(
                "提交销售退货申请（需 fulfillment:return 权限）。强制 auto_store=False 仅创建 APPLY 申请单，"
                "不直接回库或修改库存；实物退货后续由仓管在 ERP 中签收并质检入库。"
            ),
            input_schema=McpReturnApplicationInput,
            handler=_handle_create_return_application,
            required_perms=("fulfillment:return",),
            read_only=False,
            destructive=False,
            idempotent=False,
        ),
        ToolDef(
            name="fulfillment_create_sample_application",
            title="Submit Customer Sample Request",
            description=(
                "提交客户寄样/打样申请（需 fulfillment:sample 权限）。强制仅创建 INIT 申请单，"
                "禁止传入物流单号或指定出库批次，绝不扣减库存；实际寄出出库由仓管在 ERP 中执行。"
            ),
            input_schema=McpSampleApplicationInput,
            handler=_handle_create_sample_application,
            required_perms=("fulfillment:sample",),
            read_only=False,
            destructive=False,
            idempotent=False,
        ),
        ToolDef(
            name="partner_create_follow_up",
            title="Record Customer Follow-Up",
            description=(
                "为可见客户新增一条跟进记录（需 customer:write 权限），可记录联系人、阶段、意向金额、"
                "沟通纪要、下次提醒时间与流失原因，同步更新客户阶段与关注商品。"
            ),
            input_schema=McpCustomerFollowUpCreateInput,
            handler=_handle_partner_create_follow_up,
            required_perms=("customer:write",),
            read_only=False,
            destructive=False,
            idempotent=False,
        ),
    ]

    for tool in tools:
        server.register_tool(tool)

    server.register_resource(
        ResourceDef(
            uri="erp://meta/whoami",
            name="Current Operator Identity & Permissions",
            description="当前 MCP 会话登录账号的角色、权限、数据范围及供应商来源可见性。",
            mime_type="application/json",
            reader=_read_whoami,
        )
    )
    server.register_resource(
        ResourceDef(
            uri="erp://meta/enums",
            name="ERP Domain Enums",
            description="星尘生物 ERP 核心业务枚举字典（订单/退货/质检/样品/结算/账单状态）。",
            mime_type="application/json",
            reader=_read_enums,
        )
    )
    server.register_resource(
        ResourceDef(
            uri="erp://meta/policy",
            name="MCP Safety Policy",
            description="当前 ERP MCP Server 开放边界、受控写规则与显式禁用的高危动作清单。",
            mime_type="application/json",
            reader=_read_policy,
        )
    )

    server.register_prompt(
        PromptDef(
            name="daily_inventory_expiry_check",
            description="日常仓库临期、过期与隔离库存巡检报告",
            arguments=(
                PromptArgDef(
                    name="warning_days",
                    description="临期预警天数（默认 90）",
                    required=False,
                ),
            ),
            builder=_build_expiry_check_prompt,
        )
    )
    server.register_prompt(
        PromptDef(
            name="order_fulfillment_audit",
            description="核查单张订单的履约进度、退货记录与未发商品的 FEFO 预演分配",
            arguments=(
                PromptArgDef(
                    name="order_id",
                    description="销售订单 ID",
                    required=True,
                ),
            ),
            builder=_build_order_audit_prompt,
        )
    )

    return server
