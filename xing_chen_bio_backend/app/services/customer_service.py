"""Partner service: full CRUD for customer, contacts, shop links, merge, supplier, quotes."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any

from flask import has_request_context
from sqlalchemy import Select, delete, func, or_, select

from app.core.constants import (
    CREDIT_MEMO_METHOD,
    DELETED_AT_ZERO,
    GLOBAL_COMPANY_ID,
    ContactRelType,
    CustomerFollowStage,
    CustomerType,
    DataScope,
    DocPrefix,
    OrderStatus,
    PaymentRecordStatus,
    RefundStatus,
    SettlementType,
)
from app.core.context import RequestContext, get_context
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, PermissionDeniedError
from app.extensions import db
from app.models.auth import AuditLog
from app.models.finance import OrderPayment, Refund
from app.models.fulfillment import SampleOrder
from app.models.order import OrderInfo
from app.models.org import Employee, EmployeeShopCharge, Shop
from app.models.partner import (
    CompanyContact,
    Customer,
    CustomerFollowUp,
    CustomerShopRel,
    Supplier,
    SupplierQuote,
)
from app.models.product import ProductSku
from app.repositories.customer_repo import CustomerRepository
from app.repositories.order_repo import OrderRepository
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
from app.services.auth_service import AuthService
from app.utils.codegen import next_doc_no, today_cn
from app.utils.date_util import business_now, today_business


class CustomerService:
    """B2B customer, unified contacts, cross-shop stats, merge, supplier & quotes."""

    def __init__(self) -> None:
        self.customer_repo = CustomerRepository()
        self.order_repo = OrderRepository()

    # --- Customer Visibility, Pool & Interested Products Helpers ---

    @staticmethod
    def _resolve_ctx(ctx: RequestContext | None = None) -> RequestContext | None:
        if ctx is not None:
            return ctx
        if has_request_context():
            return get_context()
        return None

    @staticmethod
    def _can_view_all_customers(ctx: RequestContext | None) -> bool:
        if ctx is None:
            return True
        if ctx.is_super_admin:
            return True
        if ctx.data_scope == DataScope.COMPANY.value:
            return True
        for role in ctx.roles:
            low = str(role).lower()
            if low in {"admin", "general_manager", "sales_manager"}:
                return True
        return False

    @staticmethod
    def _resolve_user_shop_ids(company_id: int, ctx: RequestContext | None) -> list[int]:
        if ctx is None:
            return []
        shop_ids: list[int] = []
        seen: set[int] = set()
        if ctx.employee_id is not None:
            today = today_business()
            live_ids = db.session.scalars(
                select(EmployeeShopCharge.shop_id)
                .where(
                    EmployeeShopCharge.company_id == company_id,
                    EmployeeShopCharge.employee_id == ctx.employee_id,
                    EmployeeShopCharge.is_valid == 1,
                    EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
                    EmployeeShopCharge.start_date <= today,
                    (EmployeeShopCharge.end_date.is_(None))
                    | (EmployeeShopCharge.end_date >= today),
                )
                .order_by(EmployeeShopCharge.id.asc())
            ).all()
            for sid in live_ids:
                sid_i = int(sid)
                if sid_i not in seen:
                    seen.add(sid_i)
                    shop_ids.append(sid_i)
        for sid in ctx.shop_ids:
            sid_i = int(sid)
            if sid_i not in seen:
                seen.add(sid_i)
                shop_ids.append(sid_i)
        return shop_ids

    @staticmethod
    def _is_public_customer(customer: Customer) -> bool:
        return bool(
            int(customer.is_public_pool or 0) == 1
            or int(customer.customer_type or 0) == int(CustomerType.PUBLIC_POOL)
        )

    @classmethod
    def _apply_customer_visibility(
        cls, stmt: Select, *, company_id: int, ctx: RequestContext | None
    ) -> Select:
        if cls._can_view_all_customers(ctx):
            return stmt
        shop_ids = cls._resolve_user_shop_ids(company_id, ctx)
        conditions = [
            Customer.is_public_pool == 1,
            Customer.customer_type == int(CustomerType.PUBLIC_POOL),
        ]
        non_public_cond = or_(Customer.is_public_pool == 0, Customer.is_public_pool.is_(None))
        if shop_ids:
            rel_subq = select(CustomerShopRel.customer_id).where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.shop_id.in_(shop_ids),
            )
            conditions.append(
                non_public_cond
                & (
                    Customer.owner_shop_id.in_(shop_ids)
                    | (
                        Customer.owner_shop_id.is_(None)
                        & Customer.owner_employee_id.is_(None)
                        & Customer.id.in_(rel_subq)
                    )
                )
            )
        if ctx is not None and ctx.employee_id is not None:
            conditions.append(non_public_cond & (Customer.owner_employee_id == ctx.employee_id))
        return stmt.where(or_(*conditions))

    @classmethod
    def _assert_customer_visible(
        cls, *, company_id: int, customer: Customer, ctx: RequestContext | None
    ) -> None:
        if cls._can_view_all_customers(ctx) or cls._is_public_customer(customer):
            return
        shop_ids = cls._resolve_user_shop_ids(company_id, ctx)
        if customer.owner_shop_id is not None and int(customer.owner_shop_id) in shop_ids:
            return
        if ctx is not None and ctx.employee_id is not None and customer.owner_employee_id == ctx.employee_id:
            return
        if customer.owner_shop_id is None and customer.owner_employee_id is None and shop_ids:
            linked = db.session.scalar(
                select(CustomerShopRel.id).where(
                    CustomerShopRel.company_id == company_id,
                    CustomerShopRel.customer_id == customer.id,
                    CustomerShopRel.shop_id.in_(shop_ids),
                )
            )
            if linked is not None:
                return
        raise PermissionDeniedError("无权查看该客户信息（仅可查看本人所属店铺客户及公海客户）")

    @classmethod
    def _assert_customer_owned(
        cls, *, company_id: int, customer: Customer, ctx: RequestContext | None, action_label: str
    ) -> None:
        if cls._can_view_all_customers(ctx):
            return
        shop_ids = cls._resolve_user_shop_ids(company_id, ctx)
        if customer.owner_shop_id is not None and int(customer.owner_shop_id) in shop_ids:
            return
        if ctx is not None and ctx.employee_id is not None and customer.owner_employee_id == ctx.employee_id:
            return
        raise PermissionDeniedError(f"无权{action_label}该客户（仅可操作本人或所属店铺客户）")

    @staticmethod
    def _parse_interested_products(raw: str | None) -> list[str]:
        if not raw:
            return []
        text = raw.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except (ValueError, TypeError):
            pass
        return [part.strip() for part in text.replace("，", ",").split(",") if part.strip()]

    @staticmethod
    def _dump_interested_products(items: list[str] | None) -> str:
        if not items:
            return ""
        cleaned = [str(x).strip()[:80] for x in items if str(x).strip()]
        if not cleaned:
            return ""
        encoded = json.dumps(cleaned, ensure_ascii=False)
        while len(encoded) > 990 and len(cleaned) > 1:
            cleaned.pop()
            encoded = json.dumps(cleaned, ensure_ascii=False)
        return encoded[:1000]

    @staticmethod
    def _ensure_customer_shop_rel(*, company_id: int, customer_id: int, shop_id: int | None) -> None:
        if shop_id is None:
            return
        exists = db.session.scalar(
            select(CustomerShopRel.id).where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.customer_id == customer_id,
                CustomerShopRel.shop_id == shop_id,
            )
        )
        if exists is None:
            db.session.add(
                CustomerShopRel(company_id=company_id, customer_id=customer_id, shop_id=shop_id)
            )

    @classmethod
    def _enrich_customer_dicts(
        cls, *, company_id: int, customers: list[Customer]
    ) -> list[dict[str, Any]]:
        if not customers:
            return []
        shop_ids = {int(c.owner_shop_id) for c in customers if c.owner_shop_id is not None}
        emp_ids = {int(c.owner_employee_id) for c in customers if c.owner_employee_id is not None}
        shop_map: dict[int, str] = {}
        emp_map: dict[int, str] = {}
        if shop_ids:
            shop_map = {
                int(s.id): s.shop_name
                for s in db.session.scalars(
                    select(Shop).where(Shop.company_id == company_id, Shop.id.in_(shop_ids))
                ).all()
            }
        if emp_ids:
            emp_map = {
                int(e.id): e.name
                for e in db.session.scalars(
                    select(Employee).where(Employee.company_id == company_id, Employee.id.in_(emp_ids))
                ).all()
            }
        now_naive = business_now().replace(tzinfo=None)
        closed_stages = {CustomerFollowStage.WON.value, CustomerFollowStage.LOST.value}
        enriched: list[dict[str, Any]] = []
        for c in customers:
            d = c.to_dict()
            d["is_public_pool"] = 1 if cls._is_public_customer(c) else 0
            d["owner_shop_name"] = (
                shop_map.get(int(c.owner_shop_id), "") if c.owner_shop_id is not None else ""
            )
            d["owner_employee_name"] = (
                emp_map.get(int(c.owner_employee_id), "") if c.owner_employee_id is not None else ""
            )
            d["interested_products"] = cls._parse_interested_products(c.interested_products)
            stage_val = c.follow_stage or CustomerFollowStage.LEAD.value
            d["follow_stage"] = stage_val
            next_at = c.next_follow_at.replace(tzinfo=None) if c.next_follow_at else None
            is_overdue = bool(
                not cls._is_public_customer(c)
                and next_at is not None
                and next_at < now_naive
                and stage_val not in closed_stages
            )
            overdue_days = max((now_naive.date() - next_at.date()).days, 0) if is_overdue and next_at else 0
            if is_overdue and overdue_days == 0:
                overdue_days = 1
            d["is_follow_overdue"] = is_overdue
            d["follow_overdue_days"] = overdue_days
            enriched.append(d)
        return enriched

    # --- Customer ---

    def create_customer(
        self,
        *,
        company_id: int,
        payload: CustomerCreateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        duplicates = self.customer_repo.find_duplicates(
            company_id=company_id,
            customer_name=payload.customer_name,
            credit_code=payload.credit_code,
            phone=payload.phone,
        )
        if duplicates:
            dup_names = ", ".join(f"{c.customer_name}(ID={c.id})" for c in duplicates[:3])
            raise ConflictError(f"疑似重复客户，请核对后再建档: {dup_names}")

        is_public = (
            1
            if (
                payload.customer_type == CustomerType.PUBLIC_POOL
                or payload.is_public_pool == 1
            )
            else 0
        )
        owner_shop_id: int | None = None
        owner_employee_id: int | None = None
        if not is_public:
            active_shop_ids = self._resolve_user_shop_ids(company_id, resolved_ctx)
            if payload.owner_shop_id is not None:
                shop = db.session.scalars(
                    select(Shop).where(
                        Shop.id == payload.owner_shop_id,
                        Shop.company_id == company_id,
                        Shop.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if shop is None:
                    raise NotFoundError("所选归属店铺不存在")
                if (
                    not self._can_view_all_customers(resolved_ctx)
                    and payload.owner_shop_id not in active_shop_ids
                ):
                    raise PermissionDeniedError("只能将客户归属到当前账号所属的店铺")
                owner_shop_id = shop.id
            elif active_shop_ids:
                owner_shop_id = active_shop_ids[0]
            owner_employee_id = resolved_ctx.employee_id if resolved_ctx else None

        customer = Customer(
            company_id=company_id,
            customer_type=int(payload.customer_type),
            customer_name=payload.customer_name,
            license_name=payload.license_name,
            credit_code=payload.credit_code,
            contact_person=payload.contact_person,
            phone=payload.phone,
            level=payload.level.value,
            owner_shop_id=owner_shop_id,
            owner_employee_id=owner_employee_id,
            is_public_pool=is_public,
            interested_products=self._dump_interested_products(payload.interested_products),
            settlement_type=payload.settlement_type.value,
            monthly_due_day=int(payload.monthly_due_day),
            credit_limit=payload.credit_limit,
            order_count=0,
            status=1,
        )
        db.session.add(customer)
        db.session.flush()
        self._ensure_customer_shop_rel(
            company_id=company_id, customer_id=customer.id, shop_id=owner_shop_id
        )

        contacts: list[CompanyContact] = []
        for idx, c in enumerate(payload.contacts):
            contact = CompanyContact(
                company_id=company_id,
                rel_type=ContactRelType.CUSTOMER.value,
                rel_id=customer.id,
                contact_name=c.contact_name,
                contact_phone=c.contact_phone,
                position=c.position,
                is_default=c.is_default or (1 if idx == 0 and len(payload.contacts) == 1 else 0),
                remark=c.remark,
            )
            db.session.add(contact)
            contacts.append(contact)

        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="create_customer",
            biz_id=customer.id,
            detail={
                "customer_name": customer.customer_name,
                "owner_shop_id": owner_shop_id,
                "owner_employee_id": owner_employee_id,
                "is_public_pool": is_public,
            },
        )
        db.session.commit()
        data = self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0]
        data["contacts"] = [c.to_dict() for c in contacts]
        return data

    @staticmethod
    def compute_credit_summaries(
        *,
        company_id: int,
        customers: list[Customer],
        exclude_order_id: int | None = None,
    ) -> dict[int, dict[str, Any]]:
        """Batch-compute live unpaid balance, overdue balance, and available credit for customers."""
        if not customers:
            return {}
        customer_ids = [c.id for c in customers]
        ord_stmt = select(
            OrderInfo.id,
            OrderInfo.customer_id,
            OrderInfo.pay_amount,
            OrderInfo.due_date,
            OrderInfo.settlement_type,
        ).where(
            OrderInfo.company_id == company_id,
            OrderInfo.customer_id.in_(customer_ids),
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        )
        if exclude_order_id is not None:
            ord_stmt = ord_stmt.where(OrderInfo.id != exclude_order_id)
        order_rows = db.session.execute(ord_stmt).all()
        order_ids = [int(r[0]) for r in order_rows]

        paid_map: dict[int, Decimal] = {}
        cash_refund_map: dict[int, Decimal] = {}
        credit_memo_map: dict[int, Decimal] = {}
        if order_ids:
            paid_map = {
                int(oid): Decimal(amt or Decimal("0.00"))
                for oid, amt in db.session.execute(
                    select(OrderPayment.order_id, func.sum(OrderPayment.pay_amount))
                    .where(
                        OrderPayment.company_id == company_id,
                        OrderPayment.order_id.in_(order_ids),
                        OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                    )
                    .group_by(OrderPayment.order_id)
                ).all()
            }
            for oid, method, amt in db.session.execute(
                select(Refund.order_id, Refund.refund_method, func.sum(Refund.refund_amount))
                .where(
                    Refund.company_id == company_id,
                    Refund.order_id.in_(order_ids),
                    Refund.status == RefundStatus.SUCCESS.value,
                )
                .group_by(Refund.order_id, Refund.refund_method)
            ).all():
                oid_i = int(oid)
                dec_amt = Decimal(amt or Decimal("0.00"))
                if (method or "").strip().lower() == CREDIT_MEMO_METHOD:
                    credit_memo_map[oid_i] = credit_memo_map.get(oid_i, Decimal("0.00")) + dec_amt
                else:
                    cash_refund_map[oid_i] = cash_refund_map.get(oid_i, Decimal("0.00")) + dec_amt

        today = today_cn()
        unpaid_by_cust: dict[int, Decimal] = {cid: Decimal("0.00") for cid in customer_ids}
        overdue_by_cust: dict[int, Decimal] = {cid: Decimal("0.00") for cid in customer_ids}
        overdue_cnt_by_cust: dict[int, int] = {cid: 0 for cid in customer_ids}

        for oid, cid, pay_amount, due_date, _stype in order_rows:
            oid_i, cid_i = int(oid), int(cid)
            cash_ref = cash_refund_map.get(oid_i, Decimal("0.00"))
            all_ref = cash_ref + credit_memo_map.get(oid_i, Decimal("0.00"))
            receivable = max(
                Decimal(pay_amount or Decimal("0.00")) - all_ref,
                Decimal("0.00"),
            )
            net_paid = max(paid_map.get(oid_i, Decimal("0.00")) - cash_ref, Decimal("0.00"))
            unpaid = max(receivable - net_paid, Decimal("0.00"))
            if unpaid > Decimal("0.00"):
                unpaid_by_cust[cid_i] += unpaid
                if due_date is not None and due_date < today:
                    overdue_by_cust[cid_i] += unpaid
                    overdue_cnt_by_cust[cid_i] += 1

        result: dict[int, dict[str, Any]] = {}
        for c in customers:
            limit = Decimal(c.credit_limit or Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            unpaid = unpaid_by_cust[c.id].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            overdue = overdue_by_cust[c.id].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            overdue_cnt = overdue_cnt_by_cust[c.id]
            avail = (
                max(limit - unpaid, Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if limit > 0
                else None
            )
            result[c.id] = {
                "customer_id": c.id,
                "customer_name": c.customer_name,
                "settlement_type": c.settlement_type or SettlementType.PREPAID.value,
                "monthly_due_day": int(c.monthly_due_day or 15),
                "credit_limit": limit,
                "unpaid_amount": unpaid,
                "available_credit": avail,
                "overdue_amount": overdue,
                "overdue_count": overdue_cnt,
                "has_overdue": overdue > Decimal("0.00"),
                "is_over_limit": bool(limit > 0 and unpaid > limit),
            }
        return result

    def get_customer_credit_summary(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=self._resolve_ctx(ctx)
        )
        return self.compute_credit_summaries(company_id=company_id, customers=[customer])[customer.id]

    def list_customers(
        self,
        *,
        company_id: int,
        query: CustomerQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        resolved_ctx = self._resolve_ctx(ctx)
        stmt = self.customer_repo.base_query(company_id=company_id)
        stmt = self._apply_customer_visibility(stmt, company_id=company_id, ctx=resolved_ctx)
        if query.keyword:
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                Customer.customer_name.ilike(like)
                | Customer.license_name.ilike(like)
                | Customer.phone.ilike(like)
                | Customer.credit_code.ilike(like)
                | Customer.interested_products.ilike(like)
            )
        if query.customer_type is not None:
            if query.customer_type == int(CustomerType.PUBLIC_POOL):
                stmt = stmt.where(
                    (Customer.is_public_pool == 1)
                    | (Customer.customer_type == int(CustomerType.PUBLIC_POOL))
                )
            else:
                stmt = stmt.where(Customer.customer_type == query.customer_type)
        scope_u = (query.pool_scope or "").strip().upper()
        if scope_u == "PUBLIC":
            stmt = stmt.where(
                (Customer.is_public_pool == 1)
                | (Customer.customer_type == int(CustomerType.PUBLIC_POOL))
            )
        elif scope_u == "PRIVATE":
            stmt = stmt.where(
                or_(Customer.is_public_pool == 0, Customer.is_public_pool.is_(None)),
                Customer.customer_type != int(CustomerType.PUBLIC_POOL),
            )
        if query.owner_shop_id is not None and scope_u != "PUBLIC":
            stmt = stmt.where(Customer.owner_shop_id == query.owner_shop_id)
        if query.level:
            stmt = stmt.where(Customer.level == query.level)
        if query.follow_stage:
            stmt = stmt.where(Customer.follow_stage == query.follow_stage)
        if query.follow_status:
            fs = query.follow_status.strip().upper()
            now_naive = business_now().replace(tzinfo=None)
            today_start = datetime.combine(now_naive.date(), time.min)
            today_end = datetime.combine(now_naive.date(), time.max)
            closed_stages = [CustomerFollowStage.WON.value, CustomerFollowStage.LOST.value]
            if fs == "OVERDUE":
                stmt = stmt.where(
                    Customer.next_follow_at.is_not(None),
                    Customer.next_follow_at < now_naive,
                    or_(Customer.follow_stage.is_(None), Customer.follow_stage.notin_(closed_stages)),
                )
            elif fs == "DUE_TODAY":
                stmt = stmt.where(
                    Customer.next_follow_at.is_not(None),
                    Customer.next_follow_at >= today_start,
                    Customer.next_follow_at <= today_end,
                    or_(Customer.follow_stage.is_(None), Customer.follow_stage.notin_(closed_stages)),
                )
            elif fs == "STALE_7D":
                cutoff = now_naive - timedelta(days=7)
                stmt = stmt.where(
                    or_(Customer.last_follow_at.is_(None), Customer.last_follow_at < cutoff),
                    or_(Customer.follow_stage.is_(None), Customer.follow_stage.notin_(closed_stages)),
                )
            elif fs == "NO_FOLLOW":
                stmt = stmt.where(Customer.last_follow_at.is_(None))
        if query.settlement_type:
            stmt = stmt.where(Customer.settlement_type == query.settlement_type)
        if query.status is not None:
            stmt = stmt.where(Customer.status == query.status)
        stmt = stmt.order_by(Customer.id.desc())
        rows, total = self.customer_repo.paginate(stmt, page=query.page, page_size=query.page_size)
        credit_map = self.compute_credit_summaries(company_id=company_id, customers=rows)
        enriched = self._enrich_customer_dicts(company_id=company_id, customers=rows)
        for d in enriched:
            cs = credit_map.get(int(d["id"]))
            if cs:
                d["unpaid_amount"] = str(cs["unpaid_amount"])
                d["available_credit"] = str(cs["available_credit"]) if cs["available_credit"] is not None else None
                d["overdue_amount"] = str(cs["overdue_amount"])
                d["overdue_count"] = cs["overdue_count"]
                d["has_overdue"] = cs["has_overdue"]
                d["is_over_limit"] = cs["is_over_limit"]
        return enriched, total

    def get_customer_detail(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=self._resolve_ctx(ctx)
        )
        contacts = self.list_contacts(
            company_id=company_id, rel_type=ContactRelType.CUSTOMER, rel_id=customer_id
        )
        shops = db.session.execute(
            select(CustomerShopRel.shop_id, Shop.shop_name, Shop.platform, CustomerShopRel.created_at)
            .join(Shop, Shop.id == CustomerShopRel.shop_id)
            .where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.customer_id == customer_id,
                Shop.company_id == company_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).mappings().all()
        data = self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0]
        data["contacts"] = contacts
        data["shops"] = [dict(s) for s in shops]
        return data

    def update_customer(
        self,
        *,
        company_id: int,
        customer_id: int,
        payload: CustomerUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=resolved_ctx
        )
        if self._is_public_customer(customer):
            if not self._can_view_all_customers(resolved_ctx):
                raise PermissionDeniedError("公海客户不可直接编辑，请先认领到所属店铺后再操作")
        else:
            self._assert_customer_owned(
                company_id=company_id, customer=customer, ctx=resolved_ctx, action_label="编辑"
            )

        updates = payload.model_dump(exclude_none=True)
        for k, v in updates.items():
            if k == "customer_type":
                setattr(customer, k, int(v))
                if int(v) == int(CustomerType.PUBLIC_POOL):
                    customer.is_public_pool = 1
                    customer.owner_shop_id = None
                    customer.owner_employee_id = None
            elif k in {"level", "settlement_type"}:
                setattr(customer, k, v.value if hasattr(v, "value") else str(v))
            elif k == "interested_products":
                customer.interested_products = self._dump_interested_products(v)
            elif k == "is_public_pool":
                customer.is_public_pool = int(v)
                if int(v) == 1:
                    customer.owner_shop_id = None
                    customer.owner_employee_id = None
                elif int(customer.customer_type or 0) == int(CustomerType.PUBLIC_POOL):
                    customer.customer_type = int(CustomerType.INDIVIDUAL)
            elif k == "owner_shop_id":
                if int(v) == 0:
                    customer.owner_shop_id = None
                else:
                    shop = db.session.scalars(
                        select(Shop).where(
                            Shop.id == int(v),
                            Shop.company_id == company_id,
                            Shop.deleted_at == DELETED_AT_ZERO,
                        )
                    ).first()
                    if shop is None:
                        raise NotFoundError("所选归属店铺不存在")
                    active_shop_ids = self._resolve_user_shop_ids(company_id, resolved_ctx)
                    if (
                        not self._can_view_all_customers(resolved_ctx)
                        and shop.id not in active_shop_ids
                    ):
                        raise PermissionDeniedError("只能将客户归属到当前账号所属的店铺")
                    customer.owner_shop_id = shop.id
                    customer.is_public_pool = 0
                    if int(customer.customer_type or 0) == int(CustomerType.PUBLIC_POOL):
                        customer.customer_type = int(CustomerType.INDIVIDUAL)
                    self._ensure_customer_shop_rel(
                        company_id=company_id, customer_id=customer.id, shop_id=shop.id
                    )
            else:
                setattr(customer, k, v)
        if "owner_shop_id" in payload.model_fields_set and payload.owner_shop_id in (None, 0):
            customer.owner_shop_id = None
        db.session.commit()
        return self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0]

    def release_customer_to_pool(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        if self._is_public_customer(customer):
            raise BusinessError("该客户已在公海客户池中")
        self._assert_customer_owned(
            company_id=company_id, customer=customer, ctx=resolved_ctx, action_label="释放到公海"
        )
        prev_shop_id = customer.owner_shop_id
        prev_emp_id = customer.owner_employee_id
        customer.is_public_pool = 1
        customer.owner_shop_id = None
        customer.owner_employee_id = None
        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="release_customer_to_pool",
            biz_id=customer.id,
            detail={
                "customer_name": customer.customer_name,
                "prev_owner_shop_id": prev_shop_id,
                "prev_owner_employee_id": prev_emp_id,
            },
        )
        db.session.commit()
        return self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0]

    def claim_customer_from_pool(
        self,
        *,
        company_id: int,
        customer_id: int,
        payload: CustomerClaimSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        claim_stmt = select(Customer).where(
            Customer.id == customer_id,
            Customer.company_id == company_id,
            Customer.deleted_at == DELETED_AT_ZERO,
        )
        if db.engine.dialect.name != "sqlite":
            claim_stmt = claim_stmt.with_for_update()
        customer = db.session.scalars(claim_stmt).first()
        if customer is None:
            raise NotFoundError("客户不存在")
        if not self._is_public_customer(customer):
            raise BusinessError("该客户不属于公海客户，无需认领")

        active_shop_ids = self._resolve_user_shop_ids(company_id, resolved_ctx)
        if not self._can_view_all_customers(resolved_ctx) and not active_shop_ids:
            raise PermissionDeniedError("当前员工未归属任何店铺，不可认领公海客户，请联系管理员分配归属店铺")

        target_shop_id: int | None = None
        if payload.shop_id is not None:
            shop = db.session.scalars(
                select(Shop).where(
                    Shop.id == payload.shop_id,
                    Shop.company_id == company_id,
                    Shop.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if shop is None:
                raise NotFoundError("所选归属店铺不存在")
            if not self._can_view_all_customers(resolved_ctx) and shop.id not in active_shop_ids:
                raise PermissionDeniedError("只能将公海客户认领到当前账号所属的店铺")
            target_shop_id = shop.id
        elif active_shop_ids:
            target_shop_id = active_shop_ids[0]

        if target_shop_id is None:
            raise BusinessError("请选择要认领归属的店铺")

        owner_emp_id = resolved_ctx.employee_id if resolved_ctx else None

        customer.is_public_pool = 0
        customer.owner_shop_id = target_shop_id
        customer.owner_employee_id = owner_emp_id
        if int(customer.customer_type or 0) == int(CustomerType.PUBLIC_POOL):
            if payload.customer_type and payload.customer_type != CustomerType.PUBLIC_POOL:
                customer.customer_type = int(payload.customer_type)
            else:
                customer.customer_type = int(CustomerType.INDIVIDUAL)
        self._ensure_customer_shop_rel(
            company_id=company_id, customer_id=customer.id, shop_id=target_shop_id
        )
        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="claim_customer_from_pool",
            biz_id=customer.id,
            detail={
                "customer_name": customer.customer_name,
                "owner_shop_id": target_shop_id,
                "owner_employee_id": customer.owner_employee_id,
            },
        )
        db.session.commit()
        return self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0]

    def delete_customer(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> None:
        resolved_ctx = self._resolve_ctx(ctx)
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        if self._is_public_customer(customer):
            if not self._can_view_all_customers(resolved_ctx):
                raise PermissionDeniedError("仅管理员或经理可删除公海客户")
        else:
            self._assert_customer_owned(
                company_id=company_id, customer=customer, ctx=resolved_ctx, action_label="删除"
            )
        if self._customer_has_open_business(company_id=company_id, customer_id=customer_id):
            raise BusinessError("该客户存在未完结订单或未结清应收，不能删除，请先结清或作废相关单据")
        customer.status = 0
        customer.soft_delete()
        db.session.commit()

    # --- Customer Follow-Ups, 360° Timeline & Employee Supervision ---

    @staticmethod
    def _strip_tz(dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt

    def create_follow_up(
        self,
        *,
        company_id: int,
        customer_id: int,
        payload: CustomerFollowUpCreateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=resolved_ctx
        )

        now_naive = business_now().replace(tzinfo=None)
        next_at = self._strip_tz(payload.next_follow_at)
        record = CustomerFollowUp(
            company_id=company_id,
            customer_id=customer.id,
            shop_id=customer.owner_shop_id,
            employee_id=resolved_ctx.employee_id if resolved_ctx else None,
            follow_type=payload.follow_type.value,
            stage=payload.stage.value,
            content=payload.content,
            next_follow_at=next_at,
            next_plan=payload.next_plan.strip(),
        )
        db.session.add(record)

        customer.follow_stage = payload.stage.value
        customer.last_follow_at = now_naive
        if next_at is not None:
            customer.next_follow_at = next_at
        elif payload.stage in (CustomerFollowStage.WON, CustomerFollowStage.LOST):
            customer.next_follow_at = None

        if payload.interested_products is not None:
            existing = self._parse_interested_products(customer.interested_products)
            merged: list[str] = []
            seen: set[str] = set()
            for item in [*existing, *payload.interested_products]:
                if item and item not in seen:
                    seen.add(item)
                    merged.append(item)
            customer.interested_products = self._dump_interested_products(merged)

        db.session.flush()
        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="create_customer_follow_up",
            biz_id=record.id,
            detail={
                "customer_id": customer.id,
                "customer_name": customer.customer_name,
                "follow_type": record.follow_type,
                "stage": record.stage,
            },
        )
        db.session.commit()
        return self._enrich_follow_ups(company_id=company_id, records=[record])[0]

    def delete_follow_up(
        self,
        *,
        company_id: int,
        follow_up_id: int,
        ctx: RequestContext | None = None,
    ) -> None:
        resolved_ctx = self._resolve_ctx(ctx)
        if not self._can_view_all_customers(resolved_ctx):
            raise PermissionDeniedError("为保证跟进留痕真实性，仅管理员或经理可删除跟进记录")
        rec = db.session.scalars(
            select(CustomerFollowUp).where(
                CustomerFollowUp.id == follow_up_id,
                CustomerFollowUp.company_id == company_id,
                CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if rec is None:
            raise NotFoundError("跟进记录不存在")
        rec.soft_delete()
        db.session.flush()

        # Recompute Customer's last_follow_at / next_follow_at / follow_stage from remaining records
        customer = self.customer_repo.get_by_id(rec.customer_id, company_id=company_id)
        if customer is not None:
            latest = db.session.scalars(
                select(CustomerFollowUp)
                .where(
                    CustomerFollowUp.company_id == company_id,
                    CustomerFollowUp.customer_id == customer.id,
                    CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(CustomerFollowUp.created_at.desc(), CustomerFollowUp.id.desc())
                .limit(1)
            ).first()
            if latest is not None:
                customer.last_follow_at = self._strip_tz(latest.created_at)
                customer.follow_stage = latest.stage
                if latest.stage in (CustomerFollowStage.WON.value, CustomerFollowStage.LOST.value):
                    customer.next_follow_at = None
                else:
                    customer.next_follow_at = self._strip_tz(latest.next_follow_at)
            else:
                customer.last_follow_at = None
                customer.next_follow_at = None
                customer.follow_stage = CustomerFollowStage.LEAD.value

        db.session.commit()

    def _enrich_follow_ups(
        self, *, company_id: int, records: list[CustomerFollowUp]
    ) -> list[dict[str, Any]]:
        if not records:
            return []
        cust_ids = {int(r.customer_id) for r in records}
        emp_ids = {int(r.employee_id) for r in records if r.employee_id is not None}
        shop_ids = {int(r.shop_id) for r in records if r.shop_id is not None}

        cust_map = {
            int(c.id): c
            for c in db.session.scalars(
                select(Customer).where(Customer.company_id == company_id, Customer.id.in_(cust_ids))
            ).all()
        }
        emp_map: dict[int, str] = {}
        if emp_ids:
            emp_map = {
                int(e.id): e.name
                for e in db.session.scalars(
                    select(Employee).where(Employee.company_id == company_id, Employee.id.in_(emp_ids))
                ).all()
            }
        shop_map: dict[int, str] = {}
        if shop_ids:
            shop_map = {
                int(s.id): s.shop_name
                for s in db.session.scalars(
                    select(Shop).where(Shop.company_id == company_id, Shop.id.in_(shop_ids))
                ).all()
            }

        latest_fu_id_map: dict[int, int] = {
            int(cid): int(max_id)
            for cid, max_id in db.session.execute(
                select(CustomerFollowUp.customer_id, func.max(CustomerFollowUp.id))
                .where(
                    CustomerFollowUp.company_id == company_id,
                    CustomerFollowUp.customer_id.in_(cust_ids),
                    CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(CustomerFollowUp.customer_id)
            ).all()
            if cid is not None and max_id is not None
        }
        closed_stages = {CustomerFollowStage.WON.value, CustomerFollowStage.LOST.value}
        now_naive = business_now().replace(tzinfo=None)
        result: list[dict[str, Any]] = []
        for r in records:
            d = r.to_dict()
            cust = cust_map.get(int(r.customer_id))
            d["customer_name"] = cust.customer_name if cust else f"客户 #{r.customer_id}"
            d["customer_is_public_pool"] = 1 if (cust and self._is_public_customer(cust)) else 0
            d["employee_name"] = (
                emp_map.get(int(r.employee_id), f"员工 #{r.employee_id}")
                if r.employee_id is not None
                else "系统"
            )
            d["shop_name"] = (
                shop_map.get(int(r.shop_id), "") if r.shop_id is not None else ""
            )
            next_at = self._strip_tz(r.next_follow_at)
            cust_stage = (cust.follow_stage if cust else None) or CustomerFollowStage.LEAD.value
            is_latest_for_customer = latest_fu_id_map.get(int(r.customer_id)) == int(r.id)
            d["is_next_overdue"] = bool(
                cust is not None
                and not self._is_public_customer(cust)
                and is_latest_for_customer
                and cust_stage not in closed_stages
                and next_at is not None
                and next_at < now_naive
            )
            result.append(d)
        return result

    def get_customer_timeline(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=resolved_ctx
        )

        # 1. Follow-up logs
        follow_ups = list(
            db.session.scalars(
                select(CustomerFollowUp)
                .where(
                    CustomerFollowUp.company_id == company_id,
                    CustomerFollowUp.customer_id == customer.id,
                    CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(CustomerFollowUp.created_at.desc(), CustomerFollowUp.id.desc())
                .limit(100)
            ).all()
        )
        enriched_fu = self._enrich_follow_ups(company_id=company_id, records=follow_ups)

        events: list[dict[str, Any]] = []
        for f in enriched_fu:
            events.append(
                {
                    "event_type": "FOLLOW_UP",
                    "id": f"fu-{f['id']}",
                    "follow_up_id": f["id"],
                    "timestamp": f.get("created_at") or "",
                    "operator_name": f.get("employee_name") or "",
                    "follow_type": f.get("follow_type"),
                    "stage": f.get("stage"),
                    "content": f.get("content") or "",
                    "next_follow_at": f.get("next_follow_at"),
                    "next_plan": f.get("next_plan") or "",
                }
            )

        # 2. Sample orders
        samples = db.session.scalars(
            select(SampleOrder)
            .where(
                SampleOrder.company_id == company_id,
                SampleOrder.customer_id == customer.id,
                SampleOrder.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(SampleOrder.created_at.desc())
            .limit(30)
        ).all()
        for sm in samples:
            events.append(
                {
                    "event_type": "SAMPLE",
                    "id": f"smp-{sm.id}",
                    "timestamp": sm.created_at.isoformat() if sm.created_at else "",
                    "operator_name": "",
                    "title": f"客户打样 {sm.sample_no}",
                    "status": sm.status,
                    "content": f"打样单 {sm.sample_no}（状态：{sm.status}，样品费 ¥{sm.sample_fee or '0.00'}）",
                }
            )

        # 3. Sales orders
        orders = db.session.scalars(
            select(OrderInfo)
            .where(
                OrderInfo.company_id == company_id,
                OrderInfo.customer_id == customer.id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.is_exclude_stat == 0,
            )
            .order_by(OrderInfo.created_at.desc())
            .limit(30)
        ).all()
        for od in orders:
            events.append(
                {
                    "event_type": "ORDER",
                    "id": f"ord-{od.id}",
                    "timestamp": od.created_at.isoformat() if od.created_at else "",
                    "operator_name": "",
                    "title": f"成交订单 {od.order_no}",
                    "status": od.order_status,
                    "content": f"订单 {od.order_no}（状态：{od.order_status}，实付 ¥{od.pay_amount or '0.00'}）",
                }
            )

        # 4. Public pool release/claim audit events
        pool_logs = db.session.scalars(
            select(AuditLog)
            .where(
                AuditLog.company_id == company_id,
                AuditLog.module == "partner",
                AuditLog.biz_id == str(customer.id),
                AuditLog.action.in_(["release_customer_to_pool", "claim_customer_from_pool"]),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(30)
        ).all()
        op_ids = {int(lg.operator_id) for lg in pool_logs if lg.operator_id is not None}
        op_map: dict[int, str] = {}
        if op_ids:
            op_map = {
                int(e.id): e.name
                for e in db.session.scalars(
                    select(Employee).where(Employee.company_id == company_id, Employee.id.in_(op_ids))
                ).all()
            }
        for lg in pool_logs:
            op_name = op_map.get(int(lg.operator_id), "") if lg.operator_id else ""
            label = "释放至公海客户池" if lg.action == "release_customer_to_pool" else "从公海池认领客户"
            events.append(
                {
                    "event_type": "POOL",
                    "id": f"pool-{lg.id}",
                    "timestamp": lg.created_at.isoformat() if lg.created_at else "",
                    "operator_name": op_name,
                    "title": label,
                    "content": f"{op_name or '系统'} {label}",
                }
            )

        events.sort(key=lambda x: str(x.get("timestamp") or ""), reverse=True)
        return {
            "customer": self._enrich_customer_dicts(company_id=company_id, customers=[customer])[0],
            "events": events,
        }

    def list_follow_ups(
        self,
        *,
        company_id: int,
        query: FollowUpQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        resolved_ctx = self._resolve_ctx(ctx)
        stmt = select(CustomerFollowUp).where(
            CustomerFollowUp.company_id == company_id,
            CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
        )
        if not self._can_view_all_customers(resolved_ctx):
            vis_cust_subq = self._apply_customer_visibility(
                select(Customer.id).where(
                    Customer.company_id == company_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                ),
                company_id=company_id,
                ctx=resolved_ctx,
            )
            conds = [CustomerFollowUp.customer_id.in_(vis_cust_subq)]
            if resolved_ctx is not None and resolved_ctx.employee_id is not None:
                conds.append(CustomerFollowUp.employee_id == resolved_ctx.employee_id)
            stmt = stmt.where(or_(*conds))

        if query.customer_id is not None:
            stmt = stmt.where(CustomerFollowUp.customer_id == query.customer_id)
        if query.employee_id is not None:
            stmt = stmt.where(CustomerFollowUp.employee_id == query.employee_id)
        if query.shop_id is not None:
            stmt = stmt.where(CustomerFollowUp.shop_id == query.shop_id)
        if query.follow_type:
            stmt = stmt.where(CustomerFollowUp.follow_type == query.follow_type)
        if query.stage:
            stmt = stmt.where(CustomerFollowUp.stage == query.stage)
        if query.start_date is not None:
            stmt = stmt.where(
                CustomerFollowUp.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date is not None:
            stmt = stmt.where(
                CustomerFollowUp.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.keyword:
            like = f"%{query.keyword}%"
            matched_cust_ids = select(Customer.id).where(
                Customer.company_id == company_id,
                Customer.deleted_at == DELETED_AT_ZERO,
                Customer.customer_name.ilike(like),
            )
            stmt = stmt.where(
                CustomerFollowUp.content.ilike(like)
                | CustomerFollowUp.next_plan.ilike(like)
                | CustomerFollowUp.customer_id.in_(matched_cust_ids)
            )

        stmt = stmt.order_by(CustomerFollowUp.created_at.desc(), CustomerFollowUp.id.desc())
        rows, total = self.customer_repo.paginate(stmt, page=query.page, page_size=query.page_size)
        return self._enrich_follow_ups(company_id=company_id, records=rows), total

    def get_follow_up_summary(
        self,
        *,
        company_id: int,
        start_date: date | None = None,
        end_date: date | None = None,
        shop_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        resolved_ctx = self._resolve_ctx(ctx)
        can_all = self._can_view_all_customers(resolved_ctx)
        now_naive = business_now().replace(tzinfo=None)
        today = now_naive.date()
        eff_end = end_date or today
        eff_start = start_date or (eff_end - timedelta(days=6))
        dt_start = datetime.combine(eff_start, time.min)
        dt_end = datetime.combine(eff_end, time.max)
        today_start = datetime.combine(today, time.min)
        today_end = datetime.combine(today, time.max)
        stale_cutoff = now_naive - timedelta(days=7)
        closed_stages = {CustomerFollowStage.WON.value, CustomerFollowStage.LOST.value}

        # 1. Visible customers for overdue / due_today / stale counts
        cust_stmt = self.customer_repo.base_query(company_id=company_id)
        cust_stmt = self._apply_customer_visibility(cust_stmt, company_id=company_id, ctx=resolved_ctx)
        if shop_id is not None:
            cust_stmt = cust_stmt.where(Customer.owner_shop_id == shop_id)
        visible_customers = list(db.session.scalars(cust_stmt).all())

        due_today_count = 0
        overdue_count = 0
        stale_7d_count = 0
        new_customers_total = 0
        overdue_by_emp: dict[int, int] = {}
        new_cust_by_emp: dict[int, int] = {}

        # Attribute newly created customers to their original creator (via AuditLog) so
        # releasing a customer to the public pool or transferring ownership never zeroes out
        # or misattributes the creator's new_customer_count.
        new_cust_ids = [
            int(c.id)
            for c in visible_customers
            if c.created_at and dt_start <= self._strip_tz(c.created_at) <= dt_end  # type: ignore[operator]
        ]
        creator_by_cust: dict[int, int] = {}
        if new_cust_ids:
            biz_id_strs = [str(cid) for cid in new_cust_ids]
            create_logs = db.session.scalars(
                select(AuditLog).where(
                    AuditLog.company_id == company_id,
                    AuditLog.module == "partner",
                    AuditLog.action.in_(["create_customer", "release_customer_to_pool"]),
                    AuditLog.biz_id.in_(biz_id_strs),
                ).order_by(AuditLog.id.asc())
            ).all()
            release_fallback_by_cust: dict[int, int] = {}
            for lg in create_logs:
                try:
                    cid = int(lg.biz_id)
                except (TypeError, ValueError):
                    continue
                if lg.action == "create_customer" and lg.operator_id is not None:
                    creator_by_cust.setdefault(cid, int(lg.operator_id))
                elif lg.action == "release_customer_to_pool":
                    emp_fallback: int | None = None
                    if lg.detail_json:
                        try:
                            parsed = json.loads(lg.detail_json)
                            if isinstance(parsed, dict) and parsed.get("prev_owner_employee_id"):
                                emp_fallback = int(parsed["prev_owner_employee_id"])
                        except Exception:
                            pass
                    if emp_fallback is None and lg.operator_id is not None:
                        emp_fallback = int(lg.operator_id)
                    if emp_fallback is not None:
                        release_fallback_by_cust.setdefault(cid, emp_fallback)
            for cid, fallback_eid in release_fallback_by_cust.items():
                creator_by_cust.setdefault(cid, fallback_eid)

        for c in visible_customers:
            stage_val = c.follow_stage or CustomerFollowStage.LEAD.value
            if c.created_at and dt_start <= self._strip_tz(c.created_at) <= dt_end:  # type: ignore[operator]
                new_customers_total += 1
                creator_eid = creator_by_cust.get(int(c.id))
                if creator_eid is None and c.owner_employee_id is not None:
                    creator_eid = int(c.owner_employee_id)
                if creator_eid is not None:
                    new_cust_by_emp[creator_eid] = new_cust_by_emp.get(creator_eid, 0) + 1
            # Public pool customers have no active owner; exclude from private follow-up KPIs
            if self._is_public_customer(c):
                continue
            if stage_val in closed_stages:
                continue
            next_at = self._strip_tz(c.next_follow_at)
            if next_at is not None:
                if next_at < now_naive:
                    overdue_count += 1
                    if c.owner_employee_id is not None:
                        eid = int(c.owner_employee_id)
                        overdue_by_emp[eid] = overdue_by_emp.get(eid, 0) + 1
                elif today_start <= next_at <= today_end:
                    due_today_count += 1
            last_at = self._strip_tz(c.last_follow_at)
            if last_at is None or last_at < stale_cutoff:
                stale_7d_count += 1

        # 2. Follow-up records in date range
        fu_stmt = select(CustomerFollowUp).where(
            CustomerFollowUp.company_id == company_id,
            CustomerFollowUp.deleted_at == DELETED_AT_ZERO,
            CustomerFollowUp.created_at >= dt_start,
            CustomerFollowUp.created_at <= dt_end,
        )
        if not can_all:
            vis_ids = [c.id for c in visible_customers]
            conds = []
            if vis_ids:
                conds.append(CustomerFollowUp.customer_id.in_(vis_ids))
            if resolved_ctx is not None and resolved_ctx.employee_id is not None:
                conds.append(CustomerFollowUp.employee_id == resolved_ctx.employee_id)
            if conds:
                fu_stmt = fu_stmt.where(or_(*conds))
            else:
                fu_stmt = fu_stmt.where(CustomerFollowUp.id == -1)
        if shop_id is not None:
            fu_stmt = fu_stmt.where(CustomerFollowUp.shop_id == shop_id)
        fu_rows = list(db.session.scalars(fu_stmt).all())

        # 3. Pool release / claim audit logs in date range
        audit_stmt = select(AuditLog).where(
            AuditLog.company_id == company_id,
            AuditLog.module == "partner",
            AuditLog.action.in_(["release_customer_to_pool", "claim_customer_from_pool"]),
            AuditLog.created_at >= dt_start,
            AuditLog.created_at <= dt_end,
        )
        if not can_all and resolved_ctx is not None and resolved_ctx.employee_id is not None:
            audit_stmt = audit_stmt.where(AuditLog.operator_id == resolved_ctx.employee_id)
        pool_audits = list(db.session.scalars(audit_stmt).all())

        # 4. Aggregate per employee
        emp_stats: dict[int, dict[str, Any]] = {}

        def _ensure_emp(eid: int, name: str = "") -> dict[str, Any]:
            if eid not in emp_stats:
                emp_stats[eid] = {
                    "employee_id": eid,
                    "employee_name": name,
                    "follow_up_count": 0,
                    "touched_customer_ids": set(),
                    "new_customer_count": new_cust_by_emp.get(eid, 0),
                    "quoted_or_sampling_customer_ids": set(),
                    "won_customer_ids": set(),
                    "release_count": 0,
                    "claim_count": 0,
                    "overdue_customer_count": overdue_by_emp.get(eid, 0),
                    "last_follow_at": None,
                }
            elif name and not emp_stats[eid]["employee_name"]:
                emp_stats[eid]["employee_name"] = name
            return emp_stats[eid]

        if can_all:
            active_emps = db.session.scalars(
                select(Employee).where(
                    Employee.company_id == company_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                    Employee.status == 1,
                )
            ).all()
            for emp in active_emps:
                _ensure_emp(int(emp.id), emp.name)
        elif resolved_ctx is not None and resolved_ctx.employee_id is not None:
            me_emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == resolved_ctx.employee_id,
                    Employee.company_id == company_id,
                )
            ).first()
            _ensure_emp(int(resolved_ctx.employee_id), me_emp.name if me_emp else resolved_ctx.username)

        touched_all_custs: set[int] = set()
        for r in fu_rows:
            touched_all_custs.add(int(r.customer_id))
            if r.employee_id is None:
                continue
            st = _ensure_emp(int(r.employee_id))
            st["follow_up_count"] += 1
            st["touched_customer_ids"].add(int(r.customer_id))
            if r.stage in (CustomerFollowStage.QUOTED.value, CustomerFollowStage.SAMPLING.value):
                st["quoted_or_sampling_customer_ids"].add(int(r.customer_id))
            if r.stage == CustomerFollowStage.WON.value:
                st["won_customer_ids"].add(int(r.customer_id))
            ts = self._strip_tz(r.created_at)
            if ts is not None and (st["last_follow_at"] is None or ts > st["last_follow_at"]):
                st["last_follow_at"] = ts

        for lg in pool_audits:
            if lg.operator_id is None:
                continue
            if shop_id is not None:
                audit_shop_id: int | None = None
                if lg.detail_json:
                    try:
                        parsed = json.loads(lg.detail_json)
                        if isinstance(parsed, dict):
                            raw_sid = (
                                parsed.get("owner_shop_id")
                                if lg.action == "claim_customer_from_pool"
                                else parsed.get("prev_owner_shop_id")
                            )
                            if raw_sid is not None:
                                audit_shop_id = int(raw_sid)
                    except Exception:
                        audit_shop_id = None
                if audit_shop_id != shop_id:
                    continue
            eid = int(lg.operator_id)
            if not can_all and resolved_ctx and eid != resolved_ctx.employee_id:
                continue
            st = _ensure_emp(eid)
            if lg.action == "release_customer_to_pool":
                st["release_count"] += 1
            elif lg.action == "claim_customer_from_pool":
                st["claim_count"] += 1

        # Backfill missing employee names if any
        missing_name_ids = [eid for eid, st in emp_stats.items() if not st["employee_name"]]
        if missing_name_ids:
            for emp in db.session.scalars(
                select(Employee).where(Employee.company_id == company_id, Employee.id.in_(missing_name_ids))
            ).all():
                emp_stats[int(emp.id)]["employee_name"] = emp.name

        employees_out: list[dict[str, Any]] = []
        for st in emp_stats.values():
            employees_out.append(
                {
                    "employee_id": st["employee_id"],
                    "employee_name": st["employee_name"] or f"员工 #{st['employee_id']}",
                    "follow_up_count": st["follow_up_count"],
                    "touched_customer_count": len(st["touched_customer_ids"]),
                    "new_customer_count": st["new_customer_count"],
                    "quoted_or_sampling_count": len(st["quoted_or_sampling_customer_ids"]),
                    "won_count": len(st["won_customer_ids"]),
                    "release_count": st["release_count"],
                    "claim_count": st["claim_count"],
                    "overdue_customer_count": st["overdue_customer_count"],
                    "last_follow_at": st["last_follow_at"].isoformat() if st["last_follow_at"] else None,
                }
            )
        employees_out.sort(
            key=lambda x: (-int(x["follow_up_count"]), -int(x["overdue_customer_count"]), int(x["employee_id"]))
        )

        return {
            "can_view_all": can_all,
            "start_date": eff_start.isoformat(),
            "end_date": eff_end.isoformat(),
            "overview": {
                "total_follow_ups": len(fu_rows),
                "touched_customers": len(touched_all_custs),
                "due_today_count": due_today_count,
                "overdue_count": overdue_count,
                "stale_7d_count": stale_7d_count,
                "new_customers_count": new_customers_total,
            },
            "employees": employees_out,
        }

    @staticmethod
    def _customer_has_open_business(*, company_id: int, customer_id: int) -> bool:
        """Block deletion when the customer still carries unfinished orders or outstanding receivable."""
        open_orders = int(
            db.session.scalar(
                select(func.count(OrderInfo.id)).where(
                    OrderInfo.company_id == company_id,
                    OrderInfo.customer_id == customer_id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.order_status.notin_(
                        [OrderStatus.CANCELLED.value, OrderStatus.FINISHED.value]
                    ),
                )
            )
            or 0
        )
        if open_orders > 0:
            return True

        order_ids = select(OrderInfo.id).where(
            OrderInfo.company_id == company_id,
            OrderInfo.customer_id == customer_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        )
        receivable = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00"))).where(
                    OrderInfo.id.in_(order_ids)
                )
            )
            or Decimal("0.00")
        )
        paid = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        refunded = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.company_id == company_id,
                    Refund.order_id.in_(order_ids),
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        net_receivable = max(receivable - refunded, Decimal("0.00"))
        net_paid = max(paid - refunded, Decimal("0.00"))
        return (net_receivable - net_paid) > Decimal("0.00")

    # --- Unified Contacts (`company_contact`) ---

    def add_contact(
        self,
        *,
        company_id: int,
        rel_type: ContactRelType,
        rel_id: int,
        payload: CompanyContactInput,
    ) -> dict[str, Any]:
        if rel_type == ContactRelType.CUSTOMER:
            customer = self.customer_repo.get_by_id(rel_id, company_id=company_id)
            if customer is None:
                raise NotFoundError("客户不存在")
            resolved_ctx = self._resolve_ctx()
            if self._is_public_customer(customer):
                if not self._can_view_all_customers(resolved_ctx):
                    raise PermissionDeniedError("公海客户不可直接维护联系人，请先认领")
            else:
                self._assert_customer_owned(
                    company_id=company_id, customer=customer, ctx=resolved_ctx, action_label="维护联系人"
                )
        elif rel_type == ContactRelType.SUPPLIER:
            sup = db.session.scalar(
                select(Supplier.id).where(
                    Supplier.id == rel_id,
                    Supplier.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                    Supplier.deleted_at == DELETED_AT_ZERO,
                )
            )
            if sup is None:
                raise NotFoundError("供应商不存在")
        contact = CompanyContact(
            company_id=company_id,
            rel_type=rel_type.value,
            rel_id=rel_id,
            contact_name=payload.contact_name,
            contact_phone=payload.contact_phone,
            position=payload.position,
            is_default=payload.is_default,
            remark=payload.remark,
        )
        db.session.add(contact)
        db.session.commit()
        return contact.to_dict()

    def list_contacts(
        self,
        *,
        company_id: int,
        rel_type: ContactRelType,
        rel_id: int,
    ) -> list[dict[str, Any]]:
        if rel_type == ContactRelType.CUSTOMER:
            customer = self.customer_repo.get_by_id(rel_id, company_id=company_id)
            if customer is None:
                raise NotFoundError("客户不存在")
            self._assert_customer_visible(
                company_id=company_id, customer=customer, ctx=self._resolve_ctx()
            )
        rows = db.session.scalars(
            select(CompanyContact)
            .where(
                CompanyContact.company_id == company_id,
                CompanyContact.rel_type == rel_type.value,
                CompanyContact.rel_id == rel_id,
            )
            .order_by(CompanyContact.is_default.desc(), CompanyContact.id.asc())
        ).all()
        return [r.to_dict() for r in rows]

    @staticmethod
    def _assert_contact_write_perm(contact: CompanyContact, ctx: Any | None) -> None:
        if ctx is None:
            return
        if contact.rel_type == ContactRelType.CUSTOMER.value and not ctx.has_permission("customer:write"):
            raise PermissionDeniedError("缺少操作权限: customer:write")
        if contact.rel_type == ContactRelType.SUPPLIER.value and not ctx.has_permission("supplier:write"):
            raise PermissionDeniedError("缺少操作权限: supplier:write")

    def update_contact(
        self,
        *,
        company_id: int,
        contact_id: int,
        payload: CompanyContactUpdateSchema,
        ctx: Any | None = None,
    ) -> dict[str, Any]:
        contact = db.session.scalars(
            select(CompanyContact).where(
                CompanyContact.id == contact_id,
                CompanyContact.company_id == company_id,
            )
        ).first()
        if contact is None:
            raise NotFoundError("联系人不存在")
        self._assert_contact_write_perm(contact, ctx)
        if contact.rel_type == ContactRelType.CUSTOMER.value:
            customer = self.customer_repo.get_by_id(contact.rel_id, company_id=company_id)
            if customer is not None:
                self._assert_customer_owned(
                    company_id=company_id, customer=customer, ctx=self._resolve_ctx(ctx), action_label="编辑联系人"
                )
        for k, v in payload.model_dump(exclude_none=True).items():
            setattr(contact, k, v)
        db.session.commit()
        return contact.to_dict()

    def delete_contact(
        self,
        *,
        company_id: int,
        contact_id: int,
        ctx: Any | None = None,
    ) -> None:
        contact = db.session.scalars(
            select(CompanyContact).where(
                CompanyContact.id == contact_id,
                CompanyContact.company_id == company_id,
            )
        ).first()
        if contact is None:
            raise NotFoundError("联系人不存在")
        self._assert_contact_write_perm(contact, ctx)
        if contact.rel_type == ContactRelType.CUSTOMER.value:
            customer = self.customer_repo.get_by_id(contact.rel_id, company_id=company_id)
            if customer is not None:
                self._assert_customer_owned(
                    company_id=company_id, customer=customer, ctx=self._resolve_ctx(ctx), action_label="删除联系人"
                )
        db.session.delete(contact)
        db.session.commit()

    # --- Customer Shop Links, Cross-Shop Stats & Merge ---

    def bind_shop(
        self,
        *,
        company_id: int,
        customer_id: int,
        payload: CustomerShopBindSchema,
    ) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        resolved_ctx = self._resolve_ctx()
        self._assert_customer_owned(
            company_id=company_id, customer=customer, ctx=resolved_ctx, action_label="绑定店铺"
        )
        shop = db.session.scalars(
            select(Shop).where(
                Shop.id == payload.shop_id,
                Shop.company_id == company_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if shop is None:
            raise NotFoundError("店铺不存在")
        rel = db.session.scalars(
            select(CustomerShopRel).where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.customer_id == customer_id,
                CustomerShopRel.shop_id == payload.shop_id,
            )
        ).first()
        if rel is None:
            rel = CustomerShopRel(
                company_id=company_id,
                customer_id=customer_id,
                shop_id=payload.shop_id,
            )
            db.session.add(rel)
            db.session.commit()
        return rel.to_dict()

    def unbind_shop(self, *, company_id: int, customer_id: int, shop_id: int) -> None:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_owned(
            company_id=company_id, customer=customer, ctx=self._resolve_ctx(), action_label="解绑店铺"
        )
        db.session.execute(
            delete(CustomerShopRel).where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.customer_id == customer_id,
                CustomerShopRel.shop_id == shop_id,
            )
        )
        db.session.commit()

    def get_cross_shop_stats(
        self,
        *,
        company_id: int,
        customer_id: int,
        include_brush: bool = False,
    ) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        self._assert_customer_visible(
            company_id=company_id, customer=customer, ctx=self._resolve_ctx()
        )
        shops = self.order_repo.customer_cross_shop_matrix(
            company_id=company_id,
            customer_id=customer_id,
            include_brush=include_brush,
        )
        return {
            "customer_id": customer.id,
            "customer_name": customer.customer_name,
            "shop_count": len(shops),
            "shops": shops,
        }

    def merge_customers(
        self,
        *,
        company_id: int,
        payload: CustomerMergeSchema,
    ) -> dict[str, Any]:
        target = self.customer_repo.get_by_id(payload.target_customer_id, company_id=company_id)
        if target is None:
            raise NotFoundError("目标主客户不存在")

        source_ids = [cid for cid in set(payload.source_customer_ids) if cid != target.id]
        if not source_ids:
            raise BusinessError("待合并的源客户列表不能为空，且不能仅包含目标客户")

        sources = list(
            db.session.scalars(
                self.customer_repo.base_query(company_id=company_id).where(
                    Customer.id.in_(source_ids)
                )
            ).all()
        )
        if len(sources) != len(source_ids):
            raise BusinessError("部分源客户不存在或已删除")

        try:
            migrated = self.customer_repo.reassign_customer_references(
                company_id=company_id,
                source_ids=source_ids,
                target_id=target.id,
            )
            for src in sources:
                src.status = 0
                src.soft_delete()

            order_cnt = db.session.scalar(
                select(func.count(OrderInfo.id)).where(
                    OrderInfo.company_id == company_id,
                    OrderInfo.customer_id == target.id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.is_exclude_stat == 0,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                )
            )
            target.order_count = int(order_cnt or 0)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        return {
            "target_customer_id": target.id,
            "merged_source_ids": source_ids,
            "migrated_counts": migrated,
            "target_order_count": target.order_count,
        }

    # --- Supplier & Quotes ---

    def create_supplier(
        self, *, company_id: int, payload: SupplierCreateSchema
    ) -> dict[str, Any]:
        if payload.is_global and not get_context().is_super_admin:
            raise PermissionDeniedError("仅管理员可创建全局共享供应商")
        target_company_id = GLOBAL_COMPANY_ID if payload.is_global else company_id
        dup = db.session.scalars(
            select(Supplier).where(
                Supplier.company_id == target_company_id,
                Supplier.supplier_code == payload.supplier_code,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dup is not None:
            raise ConflictError("该供应商编码已存在")
        data = payload.model_dump(exclude={"is_global"})
        data["taxpayer_type"] = payload.taxpayer_type.value
        supplier = Supplier(company_id=target_company_id, status=1, **data)
        db.session.add(supplier)
        db.session.commit()
        return supplier.to_dict()

    def list_suppliers(
        self, *, company_id: int, query: SupplierQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(Supplier).where(
            Supplier.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
            Supplier.deleted_at == DELETED_AT_ZERO,
        )
        if query.keyword:
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                Supplier.supplier_code.ilike(like)
                | Supplier.supplier_name.ilike(like)
                | Supplier.credit_code.ilike(like)
                | Supplier.contact_phone.ilike(like)
            )
        if query.taxpayer_type is not None:
            stmt = stmt.where(Supplier.taxpayer_type == query.taxpayer_type.value)
        if query.status is not None:
            stmt = stmt.where(Supplier.status == query.status)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(Supplier.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return [r.to_dict() for r in rows], total

    def get_supplier_detail(self, *, company_id: int, supplier_id: int) -> dict[str, Any]:
        sup = db.session.scalars(
            select(Supplier).where(
                Supplier.id == supplier_id,
                Supplier.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sup is None:
            raise NotFoundError("供应商不存在")
        contacts = self.list_contacts(
            company_id=company_id, rel_type=ContactRelType.SUPPLIER, rel_id=supplier_id
        )
        quotes = db.session.scalars(
            select(SupplierQuote)
            .where(
                SupplierQuote.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                SupplierQuote.supplier_id == supplier_id,
                SupplierQuote.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(SupplierQuote.id.desc())
        ).all()
        data = sup.to_dict()
        data["contacts"] = contacts
        data["quotes"] = [q.to_dict() for q in quotes]
        return data

    def update_supplier(
        self,
        *,
        company_id: int,
        supplier_id: int,
        payload: SupplierUpdateSchema,
    ) -> dict[str, Any]:
        sup = db.session.scalars(
            select(Supplier).where(
                Supplier.id == supplier_id,
                Supplier.company_id == company_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sup is None:
            raise NotFoundError("租户私有供应商不存在（全局共享供应商禁止跨租户修改）")
        if payload.supplier_code is not None and payload.supplier_code != sup.supplier_code:
            dup = db.session.scalars(
                select(Supplier).where(
                    Supplier.company_id == company_id,
                    Supplier.supplier_code == payload.supplier_code,
                    Supplier.id != sup.id,
                    Supplier.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if dup is not None:
                raise ConflictError("该供应商编码已存在")
        for k, v in payload.model_dump(exclude_none=True).items():
            if k == "taxpayer_type":
                setattr(sup, k, v.value)
            else:
                setattr(sup, k, v)
        db.session.commit()
        return sup.to_dict()

    def delete_supplier(self, *, company_id: int, supplier_id: int) -> None:
        from app.core.constants import PurchaseStatus
        from app.models.inventory import InventoryBatch
        from app.models.purchase import PurchaseOrder

        sup = db.session.scalars(
            select(Supplier).where(
                Supplier.id == supplier_id,
                Supplier.company_id == company_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sup is None:
            raise NotFoundError("租户私有供应商不存在（全局共享供应商禁止跨租户删除）")

        remaining_stock = db.session.scalar(
            select(func.coalesce(func.sum(InventoryBatch.stock_qty), 0)).where(
                InventoryBatch.company_id == company_id,
                InventoryBatch.supplier_id == supplier_id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
        )
        if Decimal(remaining_stock or 0) > 0:
            raise BusinessError(
                f"该供应商仍有在库批次库存（{Decimal(remaining_stock):.2f}），请先出库或报废清零后再删除"
            )

        open_po_cnt = db.session.scalar(
            select(func.count(PurchaseOrder.id)).where(
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.supplier_id == supplier_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                PurchaseOrder.status.in_(
                    (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
                ),
            )
        )
        if open_po_cnt:
            raise BusinessError("该供应商存在未完成入库的在途采购单，请先收货完结或取消采购单后再删除")

        sup.status = 0
        sup.soft_delete()
        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="delete_supplier",
            biz_id=sup.id,
            detail={"supplier_code": sup.supplier_code, "supplier_name": sup.supplier_name},
        )
        db.session.commit()

    def create_supplier_quote(
        self, *, company_id: int, payload: SupplierQuoteCreateSchema
    ) -> dict[str, Any]:
        if payload.is_global and not get_context().is_super_admin:
            raise PermissionDeniedError("仅管理员可创建全局通用报价")
        target_company_id = GLOBAL_COMPANY_ID if payload.is_global else company_id
        allowed_cids = [GLOBAL_COMPANY_ID] if payload.is_global else [GLOBAL_COMPANY_ID, company_id]
        sup_exists = db.session.scalar(
            select(Supplier.id).where(
                Supplier.id == payload.supplier_id,
                Supplier.company_id.in_(allowed_cids),
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        )
        if sup_exists is None:
            raise NotFoundError("供应商不存在或无权引用")
        sku_exists = db.session.scalar(
            select(ProductSku.id).where(
                ProductSku.id == payload.sku_id,
                ProductSku.company_id.in_(allowed_cids),
                ProductSku.deleted_at == DELETED_AT_ZERO,
            )
        )
        if sku_exists is None:
            raise NotFoundError("SKU 不存在或无权引用")
        today = today_business()
        quote = SupplierQuote(
            company_id=target_company_id,
            quote_no=next_doc_no(company_id=target_company_id, prefix=DocPrefix.QUOTE.value),
            supplier_id=payload.supplier_id,
            sku_id=payload.sku_id,
            quote_price=payload.quote_price,
            is_tax_included=payload.is_tax_included,
            min_order_qty=payload.min_order_qty,
            quote_date=payload.quote_date or today,
            valid_start_date=payload.valid_start_date or today,
            valid_end_date=payload.valid_end_date,
            status=1,
            remark=payload.remark,
        )
        db.session.add(quote)
        db.session.commit()
        return quote.to_dict()

    def create_supplier_quotes_batch(
        self, *, company_id: int, payload: SupplierQuoteBatchCreateSchema
    ) -> dict[str, Any]:
        """Batch-create multiple SKU quotes for a supplier under one shared quote sheet prefix."""
        if payload.is_global and not get_context().is_super_admin:
            raise PermissionDeniedError("仅管理员可创建全局通用报价")
        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError("所选供应商不存在")

        sku_ids = [it.sku_id for it in payload.items]
        existing_skus = set(
            db.session.scalars(
                select(ProductSku.id).where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        missing = [sid for sid in sku_ids if sid not in existing_skus]
        if missing:
            raise NotFoundError(f"部分 SKU 不存在: {missing}")

        target_company_id = GLOBAL_COMPANY_ID if payload.is_global else company_id
        today = today_business()
        quote_date = payload.quote_date or today
        valid_start = payload.valid_start_date or today
        base_no = next_doc_no(company_id=target_company_id, prefix=DocPrefix.QUOTE.value)
        total_items = len(payload.items)

        created: list[SupplierQuote] = []
        for idx, item in enumerate(payload.items, start=1):
            quote_no = base_no if total_items == 1 else f"{base_no}-{idx:02d}"
            item_remark = (item.remark or "").strip()
            header_remark = (payload.remark or "").strip()
            combined_remark = (
                f"{header_remark}；{item_remark}"
                if header_remark and item_remark
                else (item_remark or header_remark)
            )[:500]
            q = SupplierQuote(
                company_id=target_company_id,
                quote_no=quote_no,
                supplier_id=payload.supplier_id,
                sku_id=item.sku_id,
                quote_price=item.quote_price,
                is_tax_included=(
                    item.is_tax_included
                    if item.is_tax_included is not None
                    else payload.is_tax_included
                ),
                min_order_qty=item.min_order_qty,
                quote_date=quote_date,
                valid_start_date=valid_start,
                valid_end_date=payload.valid_end_date,
                status=1,
                remark=combined_remark,
            )
            db.session.add(q)
            created.append(q)

        db.session.flush()
        AuthService.record_audit(
            company_id=company_id,
            module="partner",
            action="create_supplier_quotes",
            biz_id=base_no,
            detail={
                "supplier_id": payload.supplier_id,
                "supplier_name": supplier.supplier_name,
                "batch_quote_no": base_no,
                "sku_count": total_items,
                "sku_ids": sku_ids,
            },
        )
        db.session.commit()
        return {
            "batch_quote_no": base_no,
            "count": len(created),
            "items": [
                {**q.to_dict(), "supplier_name": supplier.supplier_name}
                for q in created
            ],
        }

    def list_supplier_quotes(
        self, *, company_id: int, query: SupplierQuoteQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SupplierQuote).where(
            SupplierQuote.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
            SupplierQuote.deleted_at == DELETED_AT_ZERO,
        )
        if query.supplier_id is not None:
            stmt = stmt.where(SupplierQuote.supplier_id == query.supplier_id)
        if query.sku_id is not None:
            stmt = stmt.where(SupplierQuote.sku_id == query.sku_id)
        if query.keyword:
            like = f"%{query.keyword.strip()}%"
            stmt = stmt.where(
                SupplierQuote.quote_no.ilike(like)
                | SupplierQuote.remark.ilike(like)
            )
        if query.active_only:
            today = today_business()
            stmt = stmt.where(
                SupplierQuote.status == 1,
                SupplierQuote.valid_start_date <= today,
                (SupplierQuote.valid_end_date.is_(None))
                | (SupplierQuote.valid_end_date >= today),
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(SupplierQuote.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        supplier_ids = {r.supplier_id for r in rows if r.supplier_id}
        supplier_map: dict[int, str] = {}
        if supplier_ids:
            sup_rows = db.session.execute(
                select(Supplier.id, Supplier.supplier_name).where(
                    Supplier.id.in_(supplier_ids),
                    Supplier.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                )
            ).all()
            supplier_map = {int(sid): str(name) for sid, name in sup_rows if name}
        items = []
        for r in rows:
            d = r.to_dict()
            d["supplier_name"] = supplier_map.get(r.supplier_id, "") if r.supplier_id else ""
            items.append(d)
        return items, total

    def update_supplier_quote(
        self,
        *,
        company_id: int,
        quote_id: int,
        payload: SupplierQuoteUpdateSchema,
    ) -> dict[str, Any]:
        quote = db.session.scalars(
            select(SupplierQuote).where(
                SupplierQuote.id == quote_id,
                SupplierQuote.company_id == company_id,
                SupplierQuote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if quote is None:
            raise NotFoundError("租户私有报价不存在（全局报价禁止跨租户修改）")
        for k, v in payload.model_dump(exclude_none=True).items():
            setattr(quote, k, v)
        db.session.commit()
        return quote.to_dict()

    def void_supplier_quote(self, *, company_id: int, quote_id: int) -> dict[str, Any]:
        quote = db.session.scalars(
            select(SupplierQuote).where(
                SupplierQuote.id == quote_id,
                SupplierQuote.company_id == company_id,
                SupplierQuote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if quote is None:
            raise NotFoundError("租户私有报价不存在（全局报价禁止跨租户作废）")
        quote.status = 0
        db.session.commit()
        return quote.to_dict()
