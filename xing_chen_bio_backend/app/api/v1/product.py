"""Product SPU / SKU full CRUD endpoints supporting global shared catalog (company_id=0)."""

from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, g, request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.constants import DELETED_AT_ZERO, GLOBAL_COMPANY_ID
from app.core.context import get_company_id, get_context
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.response import ok, paginate
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.product import Product, ProductSku
from app.schemas.product import (
    ProductCreateSchema,
    ProductQuerySchema,
    ProductSkuCreateSchema,
    ProductSkuQuerySchema,
    ProductSkuUpdateSchema,
    ProductUpdateSchema,
)
from app.services.cost_service import list_sku_cost_catalog, resolve_sku_current_cost
from app.utils.unit_util import validate_sku_unit_config

bp = Blueprint("product", __name__, url_prefix="/products")


@bp.post("/spus")
@require_perm("product:write")
@validate_body(ProductCreateSchema)
def create_product():
    body: ProductCreateSchema = g.body
    if body.is_global and not get_context().is_super_admin:
        raise PermissionDeniedError("仅管理员可创建全局共享商品")
    cid = GLOBAL_COMPANY_ID if body.is_global else get_company_id()
    spu = Product(company_id=cid, status=1, **body.model_dump(exclude={"is_global"}))
    db.session.add(spu)
    db.session.commit()
    return ok(spu.to_dict(), status_code=201)


@bp.get("/spus")
@require_auth
@validate_query(ProductQuerySchema)
def list_products():
    query: ProductQuerySchema = g.query
    cid = get_company_id()
    scope_u = (query.scope or "").strip().upper()
    if scope_u == "GLOBAL":
        allowed_cids = [GLOBAL_COMPANY_ID]
    elif scope_u == "PRIVATE":
        allowed_cids = [cid]
    else:
        allowed_cids = [GLOBAL_COMPANY_ID, cid]

    stmt = select(Product).where(
        Product.company_id.in_(allowed_cids),
        Product.deleted_at == DELETED_AT_ZERO,
    )
    if query.keyword:
        like = f"%{query.keyword}%"
        sku_kw_spu_ids = select(ProductSku.product_id).where(
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, cid]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
            (
                ProductSku.sku_code.ilike(like)
                | ProductSku.cas_no.ilike(like)
                | ProductSku.mesh_size.ilike(like)
                | ProductSku.product_color.ilike(like)
                | ProductSku.package_size.ilike(like)
            ),
        )
        stmt = stmt.where(
            Product.product_name.ilike(like)
            | Product.product_alias.ilike(like)
            | Product.source.ilike(like)
            | Product.category.ilike(like)
            | Product.id.in_(sku_kw_spu_ids)
        )
    if query.category:
        stmt = stmt.where(Product.category == query.category)
    if query.cas_no:
        sku_cas_exact = select(ProductSku.product_id).where(
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, cid]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
            ProductSku.cas_no == query.cas_no,
        )
        stmt = stmt.where(Product.id.in_(sku_cas_exact))
    if query.grade or query.extraction_method or query.test_method:
        sku_attr_stmt = select(ProductSku.product_id).where(
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, cid]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
        if query.grade:
            sku_attr_stmt = sku_attr_stmt.where(ProductSku.grade == query.grade)
        if query.extraction_method:
            sku_attr_stmt = sku_attr_stmt.where(
                ProductSku.extraction_method == query.extraction_method
            )
        if query.test_method:
            sku_attr_stmt = sku_attr_stmt.where(ProductSku.test_method == query.test_method)
        stmt = stmt.where(Product.id.in_(sku_attr_stmt))
    if query.status is not None:
        stmt = stmt.where(Product.status == query.status)

    total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    offset = (query.page - 1) * query.page_size
    rows = list(
        db.session.scalars(
            stmt.order_by(Product.id.desc()).offset(offset).limit(query.page_size)
        ).all()
    )

    # Batch-attach SKU counts & compact previews for each SPU row (no N+1)
    spu_ids = [r.id for r in rows]
    skus_by_spu: dict[int, list[ProductSku]] = {}
    if spu_ids:
        child_skus = db.session.scalars(
            select(ProductSku)
            .where(
                ProductSku.product_id.in_(spu_ids),
                ProductSku.company_id.in_([GLOBAL_COMPANY_ID, cid]),
                ProductSku.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(ProductSku.id.asc())
        ).all()
        for sk in child_skus:
            skus_by_spu.setdefault(int(sk.product_id), []).append(sk)

    items = []
    for r in rows:
        d = r.to_dict()
        child_list = skus_by_spu.get(int(r.id), [])
        d["sku_count"] = len(child_list)
        d["sku_preview"] = [
            {
                "id": sk.id,
                "sku_code": sk.sku_code,
                "package_size": sk.package_size,
                "cas_no": sk.cas_no or "",
                "grade": sk.grade or "",
                "extraction_method": sk.extraction_method or "",
                "test_method": sk.test_method or "",
                "mesh_size": sk.mesh_size or "",
                "product_color": sk.product_color or "",
            }
            for sk in child_list[:3]
        ]
        items.append(d)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/spus/<int:spu_id>")
@require_auth
def get_product(spu_id: int):
    cid = get_company_id()
    spu = db.session.scalars(
        select(Product).where(
            Product.id == spu_id,
            Product.company_id.in_([GLOBAL_COMPANY_ID, cid]),
            Product.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if spu is None:
        raise NotFoundError("商品 SPU 不存在")
    skus = db.session.scalars(
        select(ProductSku).where(
            ProductSku.product_id == spu.id,
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, cid]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).all()
    data = spu.to_dict()
    data["skus"] = [s.to_dict() for s in skus]
    return ok(data)


@bp.put("/spus/<int:spu_id>")
@require_perm("product:write")
@validate_body(ProductUpdateSchema)
def update_product(spu_id: int):
    body: ProductUpdateSchema = g.body
    spu = db.session.scalars(
        select(Product).where(
            Product.id == spu_id,
            Product.company_id == get_company_id(),
            Product.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if spu is None:
        raise NotFoundError("租户私有商品 SPU 不存在（全局共享商品禁止跨租户修改）")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(spu, k, v)
    db.session.commit()
    return ok(spu.to_dict())


def _sku_ids_have_open_docs(*, company_id: int, sku_ids: list[int]) -> str | None:
    if not sku_ids:
        return None
    from app.core.constants import OrderStatus, PurchaseStatus
    from app.models.order import OrderInfo, OrderItem
    from app.models.purchase import PurchaseOrder, PurchaseOrderItem

    open_po = db.session.scalar(
        select(func.count(PurchaseOrderItem.id))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_id)
        .where(
            PurchaseOrderItem.company_id == company_id,
            PurchaseOrderItem.sku_id.in_(sku_ids),
            PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            PurchaseOrder.status.in_(
                (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
            ),
        )
    )
    if open_po:
        return "存在关联的未入库完采购单，请先完成收货或取消采购单后再删除"

    open_ord = db.session.scalar(
        select(func.count(OrderItem.id))
        .join(OrderInfo, OrderInfo.id == OrderItem.order_id)
        .where(
            OrderItem.company_id == company_id,
            OrderItem.sku_id.in_(sku_ids),
            OrderItem.deleted_at == DELETED_AT_ZERO,
            OrderInfo.company_id == company_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.order_status.in_(
                (OrderStatus.PAID.value, OrderStatus.PARTIAL_DELIVERED.value)
            ),
        )
    )
    if open_ord:
        return "存在关联的未发货完销售订单，请先完成发货或取消订单后再删除"
    return None


@bp.delete("/spus/<int:spu_id>")
@require_perm("product:write")
def delete_product(spu_id: int):
    from app.services.auth_service import AuthService

    company_id = get_company_id()
    spu = db.session.scalars(
        select(Product).where(
            Product.id == spu_id,
            Product.company_id == company_id,
            Product.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if spu is None:
        raise NotFoundError("租户私有商品 SPU 不存在（全局共享商品禁止跨租户删除）")
    if _spu_has_stock(company_id=company_id, spu_id=spu_id):
        raise BusinessError("该商品仍有库存，请先清零或报废后再删除")

    child_skus = list(
        db.session.scalars(
            select(ProductSku).where(
                ProductSku.company_id == company_id,
                ProductSku.product_id == spu_id,
                ProductSku.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
    )
    block_reason = _sku_ids_have_open_docs(
        company_id=company_id, sku_ids=[int(s.id) for s in child_skus]
    )
    if block_reason:
        raise BusinessError(f"该商品下属 SKU {block_reason}")

    spu.status = 0
    spu.soft_delete()
    for s in child_skus:
        s.status = 0
        s.soft_delete()
    AuthService.record_audit(
        company_id=company_id,
        module="product",
        action="delete_spu",
        biz_id=spu.id,
        detail={"product_name": spu.product_name, "cascaded_skus": len(child_skus)},
    )
    db.session.commit()
    return ok(message="商品 SPU 已删除")


def _spu_has_stock(*, company_id: int, spu_id: int) -> bool:
    stock = db.session.scalar(
        select(func.coalesce(func.sum(InventoryBatch.stock_qty), 0)).where(
            InventoryBatch.company_id == company_id,
            InventoryBatch.sku_id.in_(
                select(ProductSku.id).where(
                    ProductSku.company_id.in_([company_id, GLOBAL_COMPANY_ID]),
                    ProductSku.product_id == spu_id,
                )
            ),
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
        )
    )
    return Decimal(stock or 0) > 0


@bp.post("/skus")
@require_perm("product:write")
@validate_body(ProductSkuCreateSchema)
def create_sku():
    from app.services.auth_service import AuthService

    body: ProductSkuCreateSchema = g.body
    if body.is_global and not get_context().is_super_admin:
        raise PermissionDeniedError("仅管理员可创建全局共享 SKU")
    validate_sku_unit_config(body.base_unit, body.aux_unit, body.unit_conversion)
    cid = GLOBAL_COMPANY_ID if body.is_global else get_company_id()
    allowed_spu_cids = [GLOBAL_COMPANY_ID] if body.is_global else [GLOBAL_COMPANY_ID, get_company_id()]
    spu = db.session.scalars(
        select(Product).where(
            Product.id == body.product_id,
            Product.company_id.in_(allowed_spu_cids),
            Product.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if spu is None:
        raise NotFoundError("关联商品 SPU 不存在或无权引用")
    sku = ProductSku(company_id=cid, status=1, **body.model_dump(exclude={"is_global"}))
    db.session.add(sku)
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ConflictError(f"SKU 编码「{body.sku_code}」已存在，请更换编码") from exc
    AuthService.record_audit(
        company_id=get_company_id(),
        module="product",
        action="create_sku",
        biz_id=sku.id,
        detail={
            "sku_code": sku.sku_code,
            "base_unit": sku.base_unit,
            "aux_unit": sku.aux_unit,
            "unit_conversion": str(sku.unit_conversion),
        },
    )
    db.session.commit()
    return ok(sku.to_dict(), status_code=201)


@bp.get("/skus")
@require_auth
@validate_query(ProductSkuQuerySchema)
def list_skus():
    query: ProductSkuQuerySchema = g.query
    stmt = select(ProductSku).where(
        ProductSku.company_id.in_([GLOBAL_COMPANY_ID, get_company_id()]),
        ProductSku.deleted_at == DELETED_AT_ZERO,
    )
    if query.product_id is not None:
        stmt = stmt.where(ProductSku.product_id == query.product_id)
    if query.cas_no:
        stmt = stmt.where(ProductSku.cas_no == query.cas_no)
    if query.status is not None:
        stmt = stmt.where(ProductSku.status == query.status)
    if query.keyword:
        like = f"%{query.keyword}%"
        stmt = stmt.where(
            ProductSku.sku_code.ilike(like)
            | ProductSku.package_size.ilike(like)
            | ProductSku.cas_no.ilike(like)
            | ProductSku.mesh_size.ilike(like)
            | ProductSku.product_color.ilike(like)
            | ProductSku.extraction_method.ilike(like)
            | ProductSku.grade.ilike(like)
            | ProductSku.test_method.ilike(like)
        )
    total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    offset = (query.page - 1) * query.page_size
    rows = db.session.scalars(
        stmt.order_by(ProductSku.id.desc()).offset(offset).limit(query.page_size)
    ).all()
    return paginate([r.to_dict() for r in rows], total=total, page=query.page, page_size=query.page_size)


@bp.get("/skus/<int:sku_id>")
@require_auth
def get_sku(sku_id: int):
    sku = db.session.scalars(
        select(ProductSku).where(
            ProductSku.id == sku_id,
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, get_company_id()]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if sku is None:
        raise NotFoundError("商品 SKU 不存在")
    return ok(sku.to_dict())


def _sku_has_historical_records(*, company_id: int, sku_id: int) -> bool:
    from app.models.order import OrderItem
    from app.models.purchase import PurchaseOrderItem

    if db.session.scalar(
        select(func.count(InventoryBatch.id)).where(
            InventoryBatch.company_id == company_id,
            InventoryBatch.sku_id == sku_id,
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
        )
    ):
        return True
    if db.session.scalar(
        select(func.count(OrderItem.id)).where(
            OrderItem.company_id == company_id,
            OrderItem.sku_id == sku_id,
            OrderItem.deleted_at == DELETED_AT_ZERO,
        )
    ):
        return True
    if db.session.scalar(
        select(func.count(PurchaseOrderItem.id)).where(
            PurchaseOrderItem.company_id == company_id,
            PurchaseOrderItem.sku_id == sku_id,
            PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
        )
    ):
        return True
    return False


@bp.put("/skus/<int:sku_id>")
@require_perm("product:write")
@validate_body(ProductSkuUpdateSchema)
def update_sku(sku_id: int):
    from app.services.auth_service import AuthService

    company_id = get_company_id()
    body: ProductSkuUpdateSchema = g.body
    sku = db.session.scalars(
        select(ProductSku).where(
            ProductSku.id == sku_id,
            ProductSku.company_id == company_id,
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if sku is None:
        raise NotFoundError("租户私有 SKU 不存在（全局共享 SKU 禁止跨租户修改）")

    updates = body.model_dump(exclude_none=True)
    new_base = updates.get("base_unit", sku.base_unit)
    new_aux = updates.get("aux_unit", sku.aux_unit)
    new_conv = updates.get("unit_conversion", sku.unit_conversion)
    validate_sku_unit_config(new_base, new_aux, new_conv)

    base_changed = (
        "base_unit" in updates
        and (updates["base_unit"] or "").strip().lower() != (sku.base_unit or "").strip().lower()
    )
    old_aux_clean = (sku.aux_unit or "").strip().lower()
    new_aux_clean = (new_aux or "").strip().lower()
    aux_changed = "aux_unit" in updates and old_aux_clean != "" and new_aux_clean != old_aux_clean
    conv_changed = (
        "unit_conversion" in updates
        and old_aux_clean != ""
        and Decimal(updates["unit_conversion"]) != Decimal(sku.unit_conversion or Decimal("1"))
    )
    if (base_changed or aux_changed or conv_changed) and _sku_has_historical_records(
        company_id=company_id, sku_id=sku.id
    ):
        if base_changed:
            raise BusinessError("该 SKU 已存在库存批次、采购或销售单据，禁止修改基础单位以免账实与历史成本失真")
        raise BusinessError("该 SKU 已存在历史业务单据，禁止修改已生效的辅助单位或换算系数，请新建 SKU 规格")

    for k, v in updates.items():
        setattr(sku, k, v)
    AuthService.record_audit(
        company_id=company_id,
        module="product",
        action="update_sku",
        biz_id=sku.id,
        detail={"sku_code": sku.sku_code, "fields": list(updates.keys())},
    )
    db.session.commit()
    return ok(sku.to_dict())


@bp.delete("/skus/<int:sku_id>")
@require_perm("product:write")
def delete_sku(sku_id: int):
    from app.services.auth_service import AuthService

    company_id = get_company_id()
    sku = db.session.scalars(
        select(ProductSku).where(
            ProductSku.id == sku_id,
            ProductSku.company_id == company_id,
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if sku is None:
        raise NotFoundError("租户私有 SKU 不存在（全局共享 SKU 禁止跨租户删除）")
    stock = db.session.scalar(
        select(func.coalesce(func.sum(InventoryBatch.stock_qty), 0)).where(
            InventoryBatch.company_id == company_id,
            InventoryBatch.sku_id == sku_id,
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
        )
    )
    if Decimal(stock or 0) > 0:
        raise BusinessError(f"该 SKU 仍有库存（{Decimal(stock):.2f}），请先清零或报废后再删除")
    block_reason = _sku_ids_have_open_docs(company_id=company_id, sku_ids=[sku_id])
    if block_reason:
        raise BusinessError(f"该 SKU {block_reason}")
    sku.status = 0
    sku.soft_delete()
    AuthService.record_audit(
        company_id=company_id,
        module="product",
        action="delete_sku",
        biz_id=sku.id,
        detail={"sku_code": sku.sku_code, "product_id": sku.product_id},
    )
    db.session.commit()
    return ok(message="商品 SKU 已删除")


@bp.get("/skus/cost-catalog")
@require_auth
def sku_cost_catalog():
    """Sales-facing real-time SKU cost catalog (BATCH -> QUOTE -> PURCHASE)."""
    keyword = request.args.get("keyword")
    warehouse_id = request.args.get("warehouse_id", type=int)
    limit = request.args.get("limit", default=200, type=int)
    data = list_sku_cost_catalog(
        company_id=get_company_id(),
        keyword=keyword,
        warehouse_id=warehouse_id,
        limit=min(max(limit, 1), 500),
    )
    return ok(data)


@bp.get("/skus/<int:sku_id>/cost-snapshot")
@require_auth
def sku_cost_snapshot(sku_id: int):
    """Preview current cost price snapshot for a single SKU before quoting."""
    sku_exists = db.session.scalar(
        select(ProductSku.id).where(
            ProductSku.id == sku_id,
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, get_company_id()]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    )
    if sku_exists is None:
        raise NotFoundError("SKU 不存在")
    warehouse_id = request.args.get("warehouse_id", type=int)
    snap = resolve_sku_current_cost(
        company_id=get_company_id(),
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )
    return ok(
        {
            "sku_id": snap.sku_id,
            "cost_price": snap.cost_price,
            "cost_source": snap.cost_source,
            "available_qty": snap.available_qty,
            "is_tax_included": bool(snap.is_tax_included),
        }
    )

