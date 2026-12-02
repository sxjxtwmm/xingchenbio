"""Organization full CRUD endpoints: company, shop, warehouse, employee, shop_charge, sys_dict."""

from __future__ import annotations

from flask import Blueprint, g, request
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, GLOBAL_DICT_COMPANY_ID
from app.core.context import get_company_id, get_context
from app.core.decorators import require_auth, require_perm, validate_body
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.response import ok
from app.extensions import db
from app.models.org import Company, Employee, EmployeeShopCharge, Shop, SysDict, Warehouse
from app.schemas.org import (
    CompanyUpdateSchema,
    EmployeeCreateSchema,
    EmployeeShopChargeCreateSchema,
    EmployeeStatusUpdateSchema,
    EmployeeUpdateSchema,
    ShopCreateSchema,
    ShopUpdateSchema,
    SysDictCreateSchema,
    SysDictUpdateSchema,
    WarehouseCreateSchema,
    WarehouseUpdateSchema,
)
from app.utils.date_util import today_utc

bp = Blueprint("org", __name__, url_prefix="/org")


# --- Company ---


@bp.get("/company")
@require_auth
def get_company():
    company = db.session.scalars(
        select(Company).where(
            Company.id == get_company_id(),
            Company.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if company is None:
        raise NotFoundError("租户公司不存在")
    return ok(company.to_dict())


@bp.put("/company")
@require_perm("org:write")
@validate_body(CompanyUpdateSchema)
def update_company():
    body: CompanyUpdateSchema = g.body
    company = db.session.scalars(
        select(Company).where(
            Company.id == get_company_id(),
            Company.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if company is None:
        raise NotFoundError("租户公司不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(company, k, v)
    db.session.commit()
    return ok(company.to_dict())


# --- Shop ---


@bp.post("/shops")
@require_perm("org:write")
@validate_body(ShopCreateSchema)
def create_shop():
    body: ShopCreateSchema = g.body
    shop = Shop(
        company_id=get_company_id(),
        shop_name=body.shop_name,
        platform=body.platform.value,
        shop_url=body.shop_url,
        status=1,
    )
    db.session.add(shop)
    db.session.commit()
    return ok(shop.to_dict(), status_code=201)


@bp.get("/shops")
@require_auth
def list_shops():
    platform = request.args.get("platform")
    stmt = select(Shop).where(
        Shop.company_id == get_company_id(),
        Shop.deleted_at == DELETED_AT_ZERO,
    )
    if platform:
        stmt = stmt.where(Shop.platform == platform)
    rows = db.session.scalars(stmt.order_by(Shop.id.desc())).all()
    return ok([r.to_dict() for r in rows])


@bp.get("/shops/<int:shop_id>")
@require_auth
def get_shop(shop_id: int):
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == get_company_id(),
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    return ok(shop.to_dict())


@bp.put("/shops/<int:shop_id>")
@require_perm("org:write")
@validate_body(ShopUpdateSchema)
def update_shop(shop_id: int):
    body: ShopUpdateSchema = g.body
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == get_company_id(),
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(shop, k, v.value if k == "platform" else v)
    db.session.commit()
    return ok(shop.to_dict())


@bp.delete("/shops/<int:shop_id>")
@require_perm("org:write")
def delete_shop(shop_id: int):
    shop = db.session.scalars(
        select(Shop).where(
            Shop.id == shop_id,
            Shop.company_id == get_company_id(),
            Shop.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if shop is None:
        raise NotFoundError("店铺不存在")
    shop.status = 0
    shop.soft_delete()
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
    wh = db.session.scalars(
        select(Warehouse).where(
            Warehouse.id == warehouse_id,
            Warehouse.company_id == get_company_id(),
            Warehouse.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if wh is None:
        raise NotFoundError("仓库不存在")
    wh.is_enable = 0
    wh.soft_delete()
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
    return ok([r.to_dict() for r in rows])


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
    return ok(emp.to_dict())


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
    emp.status = body.status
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

    rel = EmployeeShopCharge(
        company_id=company_id,
        employee_id=body.employee_id,
        shop_id=body.shop_id,
        start_date=body.start_date or today_utc(),
        end_date=body.end_date,
        is_valid=body.is_valid,
    )
    db.session.add(rel)
    db.session.commit()
    return ok(rel.to_dict(), status_code=201)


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
        rel.end_date = today_utc()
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
