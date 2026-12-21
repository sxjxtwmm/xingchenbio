"""Partner full CRUD endpoints: customer, contacts, shop links, merge, supplier, quotes."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.core.constants import ContactRelType
from app.core.context import get_company_id, get_context
from app.core.decorators import (
    require_any_perm,
    require_auth,
    require_perm,
    validate_body,
    validate_query,
)
from app.core.exceptions import PermissionDeniedError
from app.core.response import ok, paginate
from app.utils.date_util import parse_iso_date, validate_date_range
from app.schemas.customer import (
    CompanyContactInput,
    CompanyContactUpdateSchema,
    CustomerClaimSchema,
    CustomerCreateSchema,
    CustomerFollowUpCreateSchema,
    CustomerMergeSchema,
    CustomerQuerySchema,
    CustomerShopBindSchema,
    CustomerUpdateSchema,
    FollowUpQuerySchema,
    SupplierCreateSchema,
    SupplierQuerySchema,
    SupplierQuoteBatchCreateSchema,
    SupplierQuoteCreateSchema,
    SupplierQuoteQuerySchema,
    SupplierQuoteUpdateSchema,
    SupplierUpdateSchema,
)
from app.services.customer_service import CustomerService

bp = Blueprint("partner", __name__, url_prefix="/partners")
_service = CustomerService()


# --- Customer ---


@bp.post("/customers")
@require_perm("customer:write")
@validate_body(CustomerCreateSchema)
def create_customer():
    data = _service.create_customer(
        company_id=get_company_id(), payload=g.body, ctx=get_context()
    )
    return ok(data, status_code=201)


@bp.get("/customers")
@require_auth
@validate_query(CustomerQuerySchema)
def list_customers():
    query: CustomerQuerySchema = g.query
    items, total = _service.list_customers(
        company_id=get_company_id(), query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/customers/<int:customer_id>")
@require_auth
def get_customer(customer_id: int):
    return ok(
        _service.get_customer_detail(
            company_id=get_company_id(), customer_id=customer_id, ctx=get_context()
        )
    )


@bp.put("/customers/<int:customer_id>")
@require_perm("customer:write")
@validate_body(CustomerUpdateSchema)
def update_customer(customer_id: int):
    data = _service.update_customer(
        company_id=get_company_id(),
        customer_id=customer_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data)


@bp.post("/customers/<int:customer_id>/release")
@require_perm("customer:write")
def release_customer_to_pool(customer_id: int):
    data = _service.release_customer_to_pool(
        company_id=get_company_id(), customer_id=customer_id, ctx=get_context()
    )
    return ok(data, message="客户已释放至公海")


@bp.post("/customers/<int:customer_id>/claim")
@require_perm("customer:write")
@validate_body(CustomerClaimSchema)
def claim_customer_from_pool(customer_id: int):
    data = _service.claim_customer_from_pool(
        company_id=get_company_id(),
        customer_id=customer_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, message="已认领公海客户")


@bp.delete("/customers/<int:customer_id>")
@require_perm("customer:write")
def delete_customer(customer_id: int):
    _service.delete_customer(
        company_id=get_company_id(), customer_id=customer_id, ctx=get_context()
    )
    return ok(message="客户已删除")


# --- Customer Follow-Ups, Timeline & Supervision ---


@bp.post("/customers/<int:customer_id>/follow-ups")
@require_perm("customer:write")
@validate_body(CustomerFollowUpCreateSchema)
def create_customer_follow_up(customer_id: int):
    data = _service.create_follow_up(
        company_id=get_company_id(),
        customer_id=customer_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, status_code=201)


@bp.get("/customers/<int:customer_id>/timeline")
@require_auth
def get_customer_timeline(customer_id: int):
    data = _service.get_customer_timeline(
        company_id=get_company_id(),
        customer_id=customer_id,
        ctx=get_context(),
    )
    return ok(data)


@bp.get("/follow-ups")
@require_auth
@validate_query(FollowUpQuerySchema)
def list_follow_ups():
    query: FollowUpQuerySchema = g.query
    items, total = _service.list_follow_ups(
        company_id=get_company_id(),
        query=query,
        ctx=get_context(),
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/follow-ups/summary")
@require_auth
def get_follow_up_summary():
    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d)
    shop_id = request.args.get("shop_id", type=int)
    data = _service.get_follow_up_summary(
        company_id=get_company_id(),
        start_date=start_d,
        end_date=end_d,
        shop_id=shop_id,
        ctx=get_context(),
    )
    return ok(data)


@bp.delete("/follow-ups/<int:follow_up_id>")
@require_perm("customer:write")
def delete_follow_up(follow_up_id: int):
    _service.delete_follow_up(
        company_id=get_company_id(),
        follow_up_id=follow_up_id,
        ctx=get_context(),
    )
    return ok(message="跟进记录已删除")


# --- Contacts (`company_contact`) ---


@bp.post("/customers/<int:customer_id>/contacts")
@require_perm("customer:write")
@validate_body(CompanyContactInput)
def add_customer_contact(customer_id: int):
    data = _service.add_contact(
        company_id=get_company_id(),
        rel_type=ContactRelType.CUSTOMER,
        rel_id=customer_id,
        payload=g.body,
    )
    return ok(data, status_code=201)


@bp.get("/customers/<int:customer_id>/contacts")
@require_auth
def list_customer_contacts(customer_id: int):
    data = _service.list_contacts(
        company_id=get_company_id(),
        rel_type=ContactRelType.CUSTOMER,
        rel_id=customer_id,
    )
    return ok(data)


@bp.put("/contacts/<int:contact_id>")
@require_any_perm("customer:write", "supplier:write")
@validate_body(CompanyContactUpdateSchema)
def update_contact(contact_id: int):
    data = _service.update_contact(
        company_id=get_company_id(),
        contact_id=contact_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data)


@bp.delete("/contacts/<int:contact_id>")
@require_any_perm("customer:write", "supplier:write")
def delete_contact(contact_id: int):
    _service.delete_contact(
        company_id=get_company_id(),
        contact_id=contact_id,
        ctx=get_context(),
    )
    return ok(message="联系人已删除")


# --- Customer Shops & Merge ---


@bp.post("/customers/<int:customer_id>/shops")
@require_perm("customer:write")
@validate_body(CustomerShopBindSchema)
def bind_customer_shop(customer_id: int):
    data = _service.bind_shop(
        company_id=get_company_id(),
        customer_id=customer_id,
        payload=g.body,
    )
    return ok(data)


@bp.delete("/customers/<int:customer_id>/shops/<int:shop_id>")
@require_perm("customer:write")
def unbind_customer_shop(customer_id: int, shop_id: int):
    _service.unbind_shop(
        company_id=get_company_id(), customer_id=customer_id, shop_id=shop_id
    )
    return ok(message="客户店铺解绑成功")


@bp.get("/customers/<int:customer_id>/cross-shop-stats")
@require_auth
def customer_cross_shop_stats(customer_id: int):
    include_brush = request.args.get("include_brush", "false").lower() == "true"
    data = _service.get_cross_shop_stats(
        company_id=get_company_id(),
        customer_id=customer_id,
        include_brush=include_brush,
    )
    return ok(data)


@bp.get("/customers/<int:customer_id>/credit-summary")
@require_auth
def customer_credit_summary(customer_id: int):
    return ok(
        _service.get_customer_credit_summary(company_id=get_company_id(), customer_id=customer_id)
    )


@bp.post("/customers/merge")
@require_perm("customer:merge")
@validate_body(CustomerMergeSchema)
def merge_customers():
    data = _service.merge_customers(company_id=get_company_id(), payload=g.body)
    return ok(data, message="客户合并完成")


# --- Supplier & Quotes ---


@bp.post("/suppliers")
@require_perm("supplier:write")
@validate_body(SupplierCreateSchema)
def create_supplier():
    data = _service.create_supplier(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.get("/suppliers")
@require_any_perm(
    "supplier:read",
    "supplier:write",
    "purchase:read",
    "purchase:write",
    "inventory:write",
    "fulfillment:ship",
)
@validate_query(SupplierQuerySchema)
def list_suppliers():
    query: SupplierQuerySchema = g.query
    items, total = _service.list_suppliers(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/suppliers/<int:supplier_id>")
@require_any_perm(
    "supplier:read",
    "supplier:write",
    "purchase:read",
    "purchase:write",
    "inventory:write",
    "fulfillment:ship",
)
def get_supplier(supplier_id: int):
    return ok(_service.get_supplier_detail(company_id=get_company_id(), supplier_id=supplier_id))


@bp.put("/suppliers/<int:supplier_id>")
@require_perm("supplier:write")
@validate_body(SupplierUpdateSchema)
def update_supplier(supplier_id: int):
    data = _service.update_supplier(
        company_id=get_company_id(), supplier_id=supplier_id, payload=g.body
    )
    return ok(data)


@bp.delete("/suppliers/<int:supplier_id>")
@require_perm("supplier:write")
def delete_supplier(supplier_id: int):
    _service.delete_supplier(company_id=get_company_id(), supplier_id=supplier_id)
    return ok(message="供应商已删除")


@bp.post("/suppliers/<int:supplier_id>/contacts")
@require_perm("supplier:write")
@validate_body(CompanyContactInput)
def add_supplier_contact(supplier_id: int):
    data = _service.add_contact(
        company_id=get_company_id(),
        rel_type=ContactRelType.SUPPLIER,
        rel_id=supplier_id,
        payload=g.body,
    )
    return ok(data, status_code=201)


@bp.get("/suppliers/<int:supplier_id>/contacts")
@require_any_perm(
    "supplier:read",
    "supplier:write",
    "purchase:read",
    "purchase:write",
    "inventory:write",
    "fulfillment:ship",
)
def list_supplier_contacts(supplier_id: int):
    data = _service.list_contacts(
        company_id=get_company_id(),
        rel_type=ContactRelType.SUPPLIER,
        rel_id=supplier_id,
    )
    return ok(data)


@bp.post("/supplier-quotes")
@require_perm("supplier:write")
@validate_body(SupplierQuoteCreateSchema)
def create_supplier_quote():
    data = _service.create_supplier_quote(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.post("/supplier-quotes/batch")
@require_perm("supplier:write")
@validate_body(SupplierQuoteBatchCreateSchema)
def create_supplier_quotes_batch():
    data = _service.create_supplier_quotes_batch(company_id=get_company_id(), payload=g.body)
    return ok(data, message=f"已登记 {data['count']} 条供应商报价", status_code=201)


@bp.get("/supplier-quotes")
@require_any_perm("supplier:read", "supplier:write", "purchase:read", "purchase:write")
@validate_query(SupplierQuoteQuerySchema)
def list_supplier_quotes():
    query: SupplierQuoteQuerySchema = g.query
    items, total = _service.list_supplier_quotes(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.put("/supplier-quotes/<int:quote_id>")
@require_perm("supplier:write")
@validate_body(SupplierQuoteUpdateSchema)
def update_supplier_quote(quote_id: int):
    data = _service.update_supplier_quote(
        company_id=get_company_id(), quote_id=quote_id, payload=g.body
    )
    return ok(data)


@bp.patch("/supplier-quotes/<int:quote_id>/void")
@require_perm("supplier:write")
def void_supplier_quote(quote_id: int):
    data = _service.void_supplier_quote(company_id=get_company_id(), quote_id=quote_id)
    return ok(data, message="报价已作废")
