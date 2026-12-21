"""Organization full CRUD endpoints: company, shop, warehouse, employee, shop_charge, sys_dict."""

from __future__ import annotations

from decimal import Decimal

from flask import Blueprint, g, request
from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, GLOBAL_DICT_COMPANY_ID
from app.core.context import get_company_id, get_context
from app.core.decorators import require_auth, require_perm, validate_body
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.response import ok
from app.extensions import db
from app.models.auth import UserAccount
from app.models.inventory import InventoryBatch
from app.models.org import (
    Employee,
    EmployeeShopCharge,
    LegalEntity,
    Shop,
    SysDict,
    Warehouse,
)
from app.schemas.org import (
    EmployeeCreateSchema,
    EmployeeShopChargeCreateSchema,
    EmployeeStatusUpdateSchema,
    EmployeeUpdateSchema,
    LegalEntityCreateSchema,
    LegalEntityUpdateSchema,
    ShopCreateSchema,
    ShopUpdateSchema,
    SysDictCreateSchema,
    SysDictUpdateSchema,
    WarehouseCreateSchema,
    WarehouseUpdateSchema,
)
from app.services.auth_service import AuthService
from app.utils.date_util import today_business

bp = Blueprint("org", __name__, url_prefix="/org")


# --- Legal Entities (经营主体 / 公司档案) ---


def _enrich_shops(company_id: int, shops: list[Shop]) -> list[dict]:
    if not shops:
        return []
    entity_ids = {s.entity_id for s in shops if s.entity_id is not None}
    entity_map: dict[int, LegalEntity] = {}
    if entity_ids:
        entities = db.session.scalars(
            select(LegalEntity).where(
                LegalEntity.company_id == company_id,
                LegalEntity.id.in_(entity_ids),
            )
        ).all()
        entity_map = {e.id: e for e in entities}

    result = []
    for s in shops:
        d = s.to_dict()
        ent = entity_map.get(s.entity_id) if s.entity_id is not None else None
        d["entity_name"] = ent.entity_name if ent else ""
        d["entity_short_name"] = (ent.short_name or ent.entity_name) if ent else ""
        d["taxpayer_type"] = ent.taxpayer_type if ent else ""
        d["tax_no"] = (ent.tax_no or "") if ent else ""
        result.append(d)
    return result


@bp.post("/entities")
@require_perm("org:write")
@validate_body(LegalEntityCreateSchema)
def create_legal_entity():
    body: LegalEntityCreateSchema = g.body
    company_id = get_company_id()
    if body.tax_no:
        dup = db.session.scalars(
            select(LegalEntity).where(
                LegalEntity.company_id == company_id,
                LegalEntity.tax_no == body.tax_no,
                LegalEntity.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dup is not None:
            raise ConflictError("该统一社会信用代码（税号）的公司主体已存在")
    data = body.model_dump()
    data["taxpayer_type"] = body.taxpayer_type.value
    ent = LegalEntity(company_id=company_id, **data)
    db.session.add(ent)
    db.session.flush()
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="create_legal_entity",
        biz_id=ent.id,
        detail={"entity_name": ent.entity_name, "taxpayer_type": ent.taxpayer_type},
    )
    db.session.commit()
    return ok(ent.to_dict(), status_code=201)


@bp.get("/entities")
@require_auth
def list_legal_entities():
    company_id = get_company_id()
    taxpayer_type = request.args.get("taxpayer_type")
    status = request.args.get("status", type=int)
    keyword = (request.args.get("keyword") or "").strip()
    stmt = select(LegalEntity).where(
        LegalEntity.company_id == company_id,
        LegalEntity.deleted_at == DELETED_AT_ZERO,
    )
    if taxpayer_type:
        stmt = stmt.where(LegalEntity.taxpayer_type == taxpayer_type)
    if status is not None:
        stmt = stmt.where(LegalEntity.status == status)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            LegalEntity.entity_name.ilike(like)
            | LegalEntity.short_name.ilike(like)
            | LegalEntity.entity_code.ilike(like)
            | LegalEntity.tax_no.ilike(like)
        )
    rows = list(db.session.scalars(stmt.order_by(LegalEntity.id.desc())).all())
    ent_ids = [r.id for r in rows]
    shop_counts: dict[int, int] = (
        {
            int(eid): int(cnt or 0)
            for eid, cnt in db.session.execute(
                select(Shop.entity_id, func.count(Shop.id))
                .where(
                    Shop.company_id == company_id,
                    Shop.entity_id.in_(ent_ids),
                    Shop.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(Shop.entity_id)
            ).all()
            if eid is not None
        }
        if ent_ids
        else {}
    )
    data = []
    for r in rows:
        d = r.to_dict()
        d["shop_count"] = shop_counts.get(r.id, 0)
        data.append(d)
    return ok(data)


@bp.get("/entities/<int:entity_id>")
@require_auth
def get_legal_entity(entity_id: int):
    company_id = get_company_id()
    ent = db.session.scalars(
        select(LegalEntity).where(
            LegalEntity.id == entity_id,
            LegalEntity.company_id == company_id,
            LegalEntity.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if ent is None:
        raise NotFoundError("经营主体不存在")
    d = ent.to_dict()
    shops = list(
        db.session.scalars(
            select(Shop).where(
                Shop.company_id == company_id,
                Shop.entity_id == ent.id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
    )
    d["shops"] = [s.to_dict() for s in shops]
    d["shop_count"] = len(shops)
    return ok(d)


@bp.put("/entities/<int:entity_id>")
@require_perm("org:write")
@validate_body(LegalEntityUpdateSchema)
def update_legal_entity(entity_id: int):
    body: LegalEntityUpdateSchema = g.body
    company_id = get_company_id()
    ent = db.session.scalars(
        select(LegalEntity).where(
            LegalEntity.id == entity_id,
            LegalEntity.company_id == company_id,
            LegalEntity.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if ent is None:
        raise NotFoundError("经营主体不存在")
    if body.tax_no is not None and body.tax_no and body.tax_no != ent.tax_no:
        dup = db.session.scalars(
            select(LegalEntity).where(
                LegalEntity.company_id == company_id,
                LegalEntity.tax_no == body.tax_no,
                LegalEntity.id != ent.id,
                LegalEntity.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dup is not None:
            raise ConflictError("该统一社会信用代码（税号）的公司主体已存在")
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "taxpayer_type":
            setattr(ent, k, v.value)
        else:
            setattr(ent, k, v)
    db.session.commit()
    return ok(ent.to_dict())


@bp.delete("/entities/<int:entity_id>")
@require_perm("org:write")
def delete_legal_entity(entity_id: int):
    company_id = get_company_id()
    ent = db.session.scalars(
        select(LegalEntity).where(
            LegalEntity.id == entity_id,
            LegalEntity.company_id == company_id,
            LegalEntity.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if ent is None:
        raise NotFoundError("经营主体不存在")
    bound_shops = db.session.scalar(
        select(func.count(Shop.id)).where(
            Shop.company_id == company_id,
            Shop.entity_id == ent.id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    )
    if bound_shops:
        raise BusinessError(f"该经营主体仍绑定有 {bound_shops} 个店铺，请先解绑或迁移店铺后再删除")
    ent.status = 0
    ent.soft_delete()
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="delete_legal_entity",
        biz_id=ent.id,
        detail={"entity_name": ent.entity_name},
    )
    db.session.commit()
    return ok(message="经营主体已删除")


# --- Shop ---


@bp.post("/shops")
@require_perm("org:write")
@validate_body(ShopCreateSchema)
def create_shop():
    body: ShopCreateSchema = g.body
    company_id = get_company_id()
    ent = db.session.scalars(
        select(LegalEntity).where(
            LegalEntity.id == body.entity_id,
            LegalEntity.company_id == company_id,
            LegalEntity.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if ent is None:
        raise NotFoundError("所选归属经营主体不存在")
    if int(ent.status or 0) != 1:
        raise BusinessError(f"归属经营主体「{ent.entity_name}」已停用，禁止绑定新店铺")
    shop = Shop(
        company_id=company_id,
        entity_id=ent.id,
        shop_name=body.shop_name,
        platform=body.platform.value,
        shop_url=body.shop_url,
        status=1,
    )
    db.session.add(shop)
    db.session.commit()
    return ok(_enrich_shops(company_id, [shop])[0], status_code=201)


@bp.get("/shops")
@require_auth
def list_shops():
    company_id = get_company_id()
    platform = request.args.get("platform")
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type")
    stmt = select(Shop).where(
        Shop.company_id == company_id,
        Shop.deleted_at == DELETED_AT_ZERO,
    )
    if platform:
        stmt = stmt.where(Shop.platform == platform)
    if entity_id is not None:
        stmt = stmt.where(Shop.entity_id == entity_id)
    if taxpayer_type:
        valid_ent_ids = select(LegalEntity.id).where(
            LegalEntity.company_id == company_id,
            LegalEntity.taxpayer_type == taxpayer_type,
            LegalEntity.deleted_at == DELETED_AT_ZERO,
        )
        stmt = stmt.where(Shop.entity_id.in_(valid_ent_ids))
    rows = list(db.session.scalars(stmt.order_by(Shop.id.desc())).all())
    return ok(_enrich_shops(company_id, rows))


@bp.get("/shops/<int:shop_id>")
@require_auth
def get_shop(shop_id: int):
    company_id = get_company_id()
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == company_id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    return ok(_enrich_shops(company_id, [shop])[0])


@bp.put("/shops/<int:shop_id>")
@require_perm("org:write")
@validate_body(ShopUpdateSchema)
def update_shop(shop_id: int):
    body: ShopUpdateSchema = g.body
    company_id = get_company_id()
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == company_id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    updates = body.model_dump(exclude_none=True)
    if "entity_id" in body.model_fields_set:
        if body.entity_id in (None, 0):
            updates["entity_id"] = None
        else:
            ent = db.session.scalars(
                select(LegalEntity).where(
                    LegalEntity.id == body.entity_id,
                    LegalEntity.company_id == company_id,
                    LegalEntity.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if ent is None:
                raise NotFoundError("所选归属经营主体不存在")
            updates["entity_id"] = ent.id
    for k, v in updates.items():
        setattr(shop, k, v.value if k == "platform" else v)
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="update_shop",
        biz_id=shop.id,
        detail={"shop_name": shop.shop_name, "entity_id": shop.entity_id},
    )
    db.session.commit()
    return ok(_enrich_shops(company_id, [shop])[0])


@bp.delete("/shops/<int:shop_id>")
@require_perm("org:write")
def delete_shop(shop_id: int):
    from app.core.constants import OrderStatus
    from app.models.order import OrderInfo

    company_id = get_company_id()
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == company_id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    open_orders = db.session.scalar(
        select(func.count(OrderInfo.id)).where(
            OrderInfo.company_id == company_id,
            OrderInfo.shop_id == shop_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.order_status.in_(
                (
                    OrderStatus.PAID.value,
                    OrderStatus.PARTIAL_DELIVERED.value,
                    OrderStatus.DELIVERED.value,
                )
            ),
        )
    )
    if open_orders:
        raise BusinessError("该店铺存在未完结销售订单，请先完结或取消订单后再删除")
    shop.status = 0
    shop.soft_delete()
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="delete_shop",
        biz_id=shop.id,
        detail={"shop_name": shop.shop_name},
    )
    db.session.commit()
    return ok(message="店铺已删除")


# --- Warehouse ---


@bp.post("/warehouses")
@require_perm("org:write")
@validate_body(WarehouseCreateSchema)
def create_warehouse():
    body: WarehouseCreateSchema = g.body
    wh = Warehouse(company_id=get_company_id(), **body.model_dump())
    db.session.add(wh)
    db.session.commit()
    return ok(wh.to_dict(), status_code=201)


@bp.get("/warehouses")
@require_auth
def list_warehouses():
    rows = db.session.scalars(
        select(Warehouse)
        .where(
            Warehouse.company_id == get_company_id(),
            Warehouse.deleted_at == DELETED_AT_ZERO,
        )
        .order_by(Warehouse.id.desc())
    ).all()
    return ok([r.to_dict() for r in rows])


@bp.get("/warehouses/<int:warehouse_id>")
@require_auth
def get_warehouse(warehouse_id: int):
    wh = db.session.scalars(
        select(Warehouse).where(
            Warehouse.id == warehouse_id,
            Warehouse.company_id == get_company_id(),
            Warehouse.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if wh is None:
        raise NotFoundError("仓库不存在")
    return ok(wh.to_dict())


@bp.put("/warehouses/<int:warehouse_id>")
@require_perm("org:write")
@validate_body(WarehouseUpdateSchema)
def update_warehouse(warehouse_id: int):
    body: WarehouseUpdateSchema = g.body
    wh = db.session.scalars(
        select(Warehouse).where(
            Warehouse.id == warehouse_id,
            Warehouse.company_id == get_company_id(),
            Warehouse.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if wh is None:
        raise NotFoundError("仓库不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(wh, k, v)
    db.session.commit()
    return ok(wh.to_dict())


@bp.delete("/warehouses/<int:warehouse_id>")
@require_perm("org:write")
def delete_warehouse(warehouse_id: int):
    from app.core.constants import PurchaseStatus, SampleStatus
    from app.models.fulfillment import SampleOrder
    from app.models.purchase import PurchaseOrder

    company_id = get_company_id()
    wh = db.session.scalars(
        select(Warehouse).where(
            Warehouse.id == warehouse_id,
            Warehouse.company_id == company_id,
            Warehouse.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if wh is None:
        raise NotFoundError("仓库不存在")
    remaining_stock = db.session.scalar(
        select(func.coalesce(func.sum(InventoryBatch.stock_qty), 0)).where(
            InventoryBatch.company_id == company_id,
            InventoryBatch.warehouse_id == warehouse_id,
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
        )
    )
    if Decimal(remaining_stock or 0) > 0:
        raise BusinessError(
            f"仓库仍有库存（{Decimal(remaining_stock):.2f}），请先调拨或报废清零后再删除"
        )
    open_po = db.session.scalar(
        select(func.count(PurchaseOrder.id)).where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.warehouse_id == warehouse_id,
            PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            PurchaseOrder.status.in_(
                (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
            ),
        )
    )
    if open_po:
        raise BusinessError("该仓库存在待入库或部分入库的在途采购单，请先收货完结或取消采购单后再删除")
    open_smp = db.session.scalar(
        select(func.count(SampleOrder.id)).where(
            SampleOrder.company_id == company_id,
            SampleOrder.warehouse_id == warehouse_id,
            SampleOrder.deleted_at == DELETED_AT_ZERO,
            SampleOrder.status.in_((SampleStatus.INIT.value, SampleStatus.PROCESSING.value)),
        )
    )
    if open_smp:
        raise BusinessError("该仓库存在待寄出的打样单，请先处理完结或取消后再删除")
    wh.is_enable = 0
    wh.soft_delete()
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="delete_warehouse",
        biz_id=wh.id,
        detail={"warehouse_code": wh.warehouse_code, "warehouse_name": wh.warehouse_name},
    )
    db.session.commit()
    return ok(message="仓库已删除")


# --- Employee ---


@bp.post("/employees")
@require_perm("org:write")
@validate_body(EmployeeCreateSchema)
def create_employee():
    body: EmployeeCreateSchema = g.body
    company_id = get_company_id()
    if body.id_card:
        dup = db.session.scalars(
            select(Employee).where(
                Employee.company_id == company_id,
                Employee.id_card == body.id_card,
                Employee.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dup is not None:
            raise ConflictError("该身份证号已存在员工档案")
    data = body.model_dump()
    data["gender"] = body.gender.value if hasattr(body.gender, "value") else body.gender
    emp = Employee(company_id=company_id, **data)
    db.session.add(emp)
    db.session.commit()
    return ok(emp.to_dict(), status_code=201)


def _serialize_employee(emp: Employee) -> dict:
    """Mask sensitive employee PII (id_card, address, phone) for callers without org:read/org:write."""
    data = emp.to_dict()
    ctx = get_context()
    can_view_pii = (
        ctx.is_super_admin
        or ctx.has_permission("org:read")
        or ctx.has_permission("org:write")
        or (ctx.employee_id is not None and ctx.employee_id == emp.id)
    )
    if not can_view_pii:
        data["id_card"] = ""
        data["address"] = ""
        raw_phone = str(data.get("phone") or "")
        if len(raw_phone) >= 7:
            data["phone"] = f"{raw_phone[:3]}****{raw_phone[-4:]}"
    return data


@bp.get("/employees")
@require_auth
def list_employees():
    status = request.args.get("status", type=int)
    stmt = select(Employee).where(
        Employee.company_id == get_company_id(),
        Employee.deleted_at == DELETED_AT_ZERO,
    )
    if status is not None:
        stmt = stmt.where(Employee.status == status)
    rows = db.session.scalars(stmt.order_by(Employee.id.desc())).all()
    return ok([_serialize_employee(r) for r in rows])


@bp.get("/employees/<int:employee_id>")
@require_auth
def get_employee(employee_id: int):
    emp = db.session.scalars(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.company_id == get_company_id(),
            Employee.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if emp is None:
        raise NotFoundError("员工不存在")
    return ok(_serialize_employee(emp))


@bp.put("/employees/<int:employee_id>")
@require_perm("org:write")
@validate_body(EmployeeUpdateSchema)
def update_employee(employee_id: int):
    body: EmployeeUpdateSchema = g.body
    emp = db.session.scalars(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.company_id == get_company_id(),
            Employee.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if emp is None:
        raise NotFoundError("员工不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(emp, k, v)
    db.session.commit()
    return ok(emp.to_dict())


@bp.patch("/employees/<int:employee_id>/status")
@require_auth
@validate_body(EmployeeStatusUpdateSchema)
def update_employee_status(employee_id: int):
    if not get_context().is_super_admin:
        raise PermissionDeniedError("仅管理员可设置员工在职/离职状态")
    body: EmployeeStatusUpdateSchema = g.body
    emp = db.session.scalars(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.company_id == get_company_id(),
            Employee.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if emp is None:
        raise NotFoundError("员工不存在")
    if body.status == 0 and get_context().employee_id == emp.id:
        raise BusinessError("不能将当前登录的管理员自己设为离职")
    emp.status = body.status
    if body.status == 0:
        linked_users = db.session.scalars(
            select(UserAccount).where(
                UserAccount.company_id == get_company_id(),
                UserAccount.employee_id == emp.id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        for acc in linked_users:
            acc.token_version = int(acc.token_version or 1) + 1
    AuthService.record_audit(
        company_id=get_company_id(),
        module="org",
        action="update_employee_status",
        biz_id=emp.id,
        detail={"employee_name": emp.name, "status": body.status},
    )
    db.session.commit()
    return ok(emp.to_dict(), message="已设为离职" if body.status == 0 else "已恢复在职")


@bp.delete("/employees/<int:employee_id>")
@require_perm("org:write")
def delete_employee(employee_id: int):
    raise BusinessError("员工档案不允许删除")


# --- Employee Shop Charge ---


@bp.post("/shop-charges")
@require_perm("org:write")
@validate_body(EmployeeShopChargeCreateSchema)
def create_shop_charge():
    body: EmployeeShopChargeCreateSchema = g.body
    company_id = get_company_id()
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == body.shop_id,
            Shop.company_id == company_id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    emp = db.session.scalars(
        select(Employee).where(
            Employee.id == body.employee_id,
            Employee.company_id == company_id,
            Employee.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if emp is None:
        raise NotFoundError("员工不存在")
    if emp.status != 1:
        raise BusinessError("离职员工不能设置为店铺负责人")

    start_date = body.start_date or today_business()
    deactivated_ids: list[int] = []
    if body.is_valid == 1:
        prev_active = list(
            db.session.scalars(
                select(EmployeeShopCharge).where(
                    EmployeeShopCharge.company_id == company_id,
                    EmployeeShopCharge.shop_id == body.shop_id,
                    EmployeeShopCharge.is_valid == 1,
                    EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        for prev in prev_active:
            prev.is_valid = 0
            if prev.end_date is None:
                prev.end_date = start_date
            deactivated_ids.append(prev.id)
        if prev_active:
            db.session.flush()

    rel = EmployeeShopCharge(
        company_id=company_id,
        employee_id=body.employee_id,
        shop_id=body.shop_id,
        start_date=start_date,
        end_date=body.end_date,
        is_valid=body.is_valid,
    )
    db.session.add(rel)
    db.session.flush()
    AuthService.record_audit(
        company_id=company_id,
        module="org",
        action="assign_shop_charge",
        biz_id=rel.id,
        detail={
            "shop_id": body.shop_id,
            "employee_id": body.employee_id,
            "deactivated_charge_ids": deactivated_ids,
        },
    )
    db.session.commit()
    data = rel.to_dict()
    data["deactivated_charge_ids"] = deactivated_ids
    msg = "已指派新负责人，原负责记录已自动失效" if deactivated_ids else "已指派店铺负责人"
    return ok(data, message=msg, status_code=201)


@bp.get("/shop-charges")
@require_auth
def list_shop_charges():
    shop_id = request.args.get("shop_id", type=int)
    employee_id = request.args.get("employee_id", type=int)
    is_valid = request.args.get("is_valid", type=int)
    stmt = select(EmployeeShopCharge).where(
        EmployeeShopCharge.company_id == get_company_id(),
        EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
    )
    if shop_id is not None:
        stmt = stmt.where(EmployeeShopCharge.shop_id == shop_id)
    if employee_id is not None:
        stmt = stmt.where(EmployeeShopCharge.employee_id == employee_id)
    if is_valid is not None:
        stmt = stmt.where(EmployeeShopCharge.is_valid == is_valid)
    rows = db.session.scalars(stmt.order_by(EmployeeShopCharge.id.desc())).all()
    return ok([r.to_dict() for r in rows])


@bp.patch("/shop-charges/<int:charge_id>/deactivate")
@require_perm("org:write")
def deactivate_shop_charge(charge_id: int):
    rel = db.session.scalars(
        select(EmployeeShopCharge).where(
            EmployeeShopCharge.id == charge_id,
            EmployeeShopCharge.company_id == get_company_id(),
            EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if rel is None:
        raise NotFoundError("店铺负责记录不存在")
    rel.is_valid = 0
    if rel.end_date is None:
        rel.end_date = today_business()
    db.session.commit()
    return ok(rel.to_dict())


@bp.delete("/shop-charges/<int:charge_id>")
@require_perm("org:write")
def delete_shop_charge(charge_id: int):
    rel = db.session.scalars(
        select(EmployeeShopCharge).where(
            EmployeeShopCharge.id == charge_id,
            EmployeeShopCharge.company_id == get_company_id(),
            EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if rel is None:
        raise NotFoundError("店铺负责记录不存在")
    rel.is_valid = 0
    rel.soft_delete()
    db.session.commit()
    return ok(message="店铺负责记录已删除")


# --- SysDict ---


@bp.post("/dicts")
@require_perm("org:write")
@validate_body(SysDictCreateSchema)
def create_dict():
    body: SysDictCreateSchema = g.body
    item = SysDict(company_id=get_company_id(), status=1, **body.model_dump())
    db.session.add(item)
    db.session.commit()
    return ok(item.to_dict(), status_code=201)


@bp.get("/dicts")
@require_auth
def list_dicts():
    dict_type = request.args.get("dict_type")
    stmt = select(SysDict).where(
        SysDict.company_id.in_([GLOBAL_DICT_COMPANY_ID, get_company_id()]),
        SysDict.deleted_at == DELETED_AT_ZERO,
        SysDict.status == 1,
    )
    if dict_type:
        stmt = stmt.where(SysDict.dict_type == dict_type)
    rows = db.session.scalars(stmt.order_by(SysDict.sort.asc(), SysDict.id.asc())).all()
    return ok([r.to_dict() for r in rows])


@bp.put("/dicts/<int:dict_id>")
@require_perm("org:write")
@validate_body(SysDictUpdateSchema)
def update_dict(dict_id: int):
    body: SysDictUpdateSchema = g.body
    item = db.session.scalars(
        select(SysDict).where(
            SysDict.id == dict_id,
            SysDict.company_id == get_company_id(),
            SysDict.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if item is None:
        raise NotFoundError("租户字典项不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(item, k, v)
    db.session.commit()
    return ok(item.to_dict())


@bp.delete("/dicts/<int:dict_id>")
@require_perm("org:write")
def delete_dict(dict_id: int):
    item = db.session.scalars(
        select(SysDict).where(
            SysDict.id == dict_id,
            SysDict.company_id == get_company_id(),
            SysDict.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if item is None:
        raise NotFoundError("租户字典项不存在")
    item.status = 0
    item.soft_delete()
    db.session.commit()
    return ok(message="字典项已删除")
