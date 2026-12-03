"""Product SPU / SKU full CRUD endpoints supporting global shared catalog (company_id=0)."""

from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, g, request
from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, GLOBAL_COMPANY_ID
from app.core.context import get_company_id, get_context
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.exceptions import BusinessError, NotFoundError, PermissionDeniedError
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
    stmt = select(Product).where(
        Product.company_id.in_([GLOBAL_COMPANY_ID, get_company_id()]),
        Product.deleted_at == DELETED_AT_ZERO,
    )
    if query.keyword:
        like = f"%{query.keyword}%"
        stmt = stmt.where(
            Product.product_name.ilike(like)
            | Product.product_alias.ilike(like)
            | Product.cas_no.ilike(like)
        )
    if query.category:
        stmt = stmt.where(Product.category == query.category)
    if query.cas_no:
        stmt = stmt.where(Product.cas_no == query.cas_no)
    if query.status is not None:
        stmt = stmt.where(Product.status == query.status)

    total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    offset = (query.page - 1) * query.page_size
    rows = db.session.scalars(
        stmt.order_by(Product.id.desc()).offset(offset).limit(query.page_size)
    ).all()
    return paginate([r.to_dict() for r in rows], total=total, page=query.page, page_size=query.page_size)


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


@bp.delete("/spus/<int:spu_id>")
@require_perm("product:write")
def delete_product(spu_id: int):
    spu = db.session.scalars(
        select(Product).where(
            Product.id == spu_id,
            Product.company_id == get_company_id(),
            Product.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if spu is None:
        raise NotFoundError("租户私有商品 SPU 不存在（全局共享商品禁止跨租户删除）")
    if _spu_has_stock(company_id=get_company_id(), spu_id=spu_id):
        raise BusinessError("该商品仍有库存，请先清零或报废后再删除")
    spu.status = 0
    spu.soft_delete()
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
    body: ProductSkuCreateSchema = g.body
    if body.is_global and not get_context().is_super_admin:
        raise PermissionDeniedError("仅管理员可创建全局共享 SKU")
    cid = GLOBAL_COMPANY_ID if body.is_global else get_company_id()
    sku = ProductSku(company_id=cid, status=1, **body.model_dump(exclude={"is_global"}))
    db.session.add(sku)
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
    if query.status is not None:
        stmt = stmt.where(ProductSku.status == query.status)
    if query.keyword:
        like = f"%{query.keyword}%"
        stmt = stmt.where(
            ProductSku.sku_code.ilike(like) | ProductSku.package_size.ilike(like)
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


@bp.put("/skus/<int:sku_id>")
@require_perm("product:write")
@validate_body(ProductSkuUpdateSchema)
def update_sku(sku_id: int):
    body: ProductSkuUpdateSchema = g.body
    sku = db.session.scalars(
        select(ProductSku).where(
            ProductSku.id == sku_id,
            ProductSku.company_id == get_company_id(),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if sku is None:
        raise NotFoundError("租户私有 SKU 不存在（全局共享 SKU 禁止跨租户修改）")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(sku, k, v)
    db.session.commit()
    return ok(sku.to_dict())


@bp.delete("/skus/<int:sku_id>")
@require_perm("product:write")
def delete_sku(sku_id: int):
    sku = db.session.scalars(
        select(ProductSku).where(
            ProductSku.id == sku_id,
            ProductSku.company_id == get_company_id(),
            ProductSku.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if sku is None:
        raise NotFoundError("租户私有 SKU 不存在（全局共享 SKU 禁止跨租户删除）")
    stock = db.session.scalar(
        select(func.coalesce(func.sum(InventoryBatch.stock_qty), 0)).where(
            InventoryBatch.company_id == get_company_id(),
            InventoryBatch.sku_id == sku_id,
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
        )
    )
    if Decimal(stock or 0) > 0:
        raise BusinessError(f"该 SKU 仍有库存（{Decimal(stock):.2f}），请先清零或报废后再删除")
    sku.status = 0
    sku.soft_delete()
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
        }
    )

