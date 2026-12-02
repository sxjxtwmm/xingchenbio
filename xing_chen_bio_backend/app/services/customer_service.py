"""Partner service: full CRUD for customer, contacts, shop links, merge, supplier, quotes."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, select

from app.core.constants import (
    DELETED_AT_ZERO,
    GLOBAL_COMPANY_ID,
    ContactRelType,
    DocPrefix,
    OrderStatus,
)
from app.core.context import get_context
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, PermissionDeniedError
from app.extensions import db
from app.models.order import OrderInfo
from app.models.org import Shop
from app.models.partner import (
    CompanyContact,
    Customer,
    CustomerShopRel,
    Supplier,
    SupplierQuote,
)
from app.repositories.customer_repo import CustomerRepository
from app.repositories.order_repo import OrderRepository
from app.schemas.customer import (
    CompanyContactInput,
    CompanyContactUpdateSchema,
    CustomerCreateSchema,
    CustomerMergeSchema,
    CustomerQuerySchema,
    CustomerShopBindSchema,
    CustomerUpdateSchema,
    SupplierCreateSchema,
    SupplierQuerySchema,
    SupplierQuoteCreateSchema,
    SupplierQuoteQuerySchema,
    SupplierQuoteUpdateSchema,
    SupplierUpdateSchema,
)
from app.utils.codegen import generate_doc_no
from app.utils.date_util import today_utc


class CustomerService:
    """B2B customer, unified contacts, cross-shop stats, merge, supplier & quotes."""

    def __init__(self) -> None:
        self.customer_repo = CustomerRepository()
        self.order_repo = OrderRepository()

    # --- Customer ---

    def create_customer(
        self,
        *,
        company_id: int,
        payload: CustomerCreateSchema,
    ) -> dict[str, Any]:
        duplicates = self.customer_repo.find_duplicates(
            company_id=company_id,
            customer_name=payload.customer_name,
            credit_code=payload.credit_code,
            phone=payload.phone,
        )
        if duplicates:
            dup_names = ", ".join(f"{c.customer_name}(ID={c.id})" for c in duplicates[:3])
            raise ConflictError(f"疑似重复客户，请核对后再建档: {dup_names}")

        customer = Customer(
            company_id=company_id,
            customer_type=int(payload.customer_type),
            customer_name=payload.customer_name,
            license_name=payload.license_name,
            credit_code=payload.credit_code,
            contact_person=payload.contact_person,
            phone=payload.phone,
            level=payload.level.value,
            order_count=0,
            status=1,
        )
        db.session.add(customer)
        db.session.flush()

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

        db.session.commit()
        data = customer.to_dict()
        data["contacts"] = [c.to_dict() for c in contacts]
        return data

    def list_customers(
        self,
        *,
        company_id: int,
        query: CustomerQuerySchema,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = self.customer_repo.base_query(company_id=company_id)
        if query.keyword:
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                Customer.customer_name.ilike(like)
                | Customer.license_name.ilike(like)
                | Customer.phone.ilike(like)
                | Customer.credit_code.ilike(like)
            )
        if query.customer_type is not None:
            stmt = stmt.where(Customer.customer_type == query.customer_type)
        if query.level:
            stmt = stmt.where(Customer.level == query.level)
        if query.status is not None:
            stmt = stmt.where(Customer.status == query.status)
        stmt = stmt.order_by(Customer.id.desc())
        rows, total = self.customer_repo.paginate(stmt, page=query.page, page_size=query.page_size)
        return [r.to_dict() for r in rows], total

    def get_customer_detail(self, *, company_id: int, customer_id: int) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        contacts = self.list_contacts(
            company_id=company_id, rel_type=ContactRelType.CUSTOMER, rel_id=customer_id
        )
        shops = db.session.execute(
            select(CustomerShopRel.shop_id, Shop.shop_name, Shop.platform, CustomerShopRel.created_at)
            .join(Shop, Shop.id == CustomerShopRel.shop_id)
            .where(
                CustomerShopRel.company_id == company_id,
                CustomerShopRel.customer_id == customer_id,
            )
        ).mappings().all()
        data = customer.to_dict()
        data["contacts"] = contacts
        data["shops"] = [dict(s) for s in shops]
        return data

    def update_customer(
        self,
        *,
        company_id: int,
        customer_id: int,
        payload: CustomerUpdateSchema,
    ) -> dict[str, Any]:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        for k, v in payload.model_dump(exclude_none=True).items():
            if k == "customer_type":
                setattr(customer, k, int(v))
            elif k == "level":
                setattr(customer, k, v.value)
            else:
                setattr(customer, k, v)
        db.session.commit()
        return customer.to_dict()

    def delete_customer(self, *, company_id: int, customer_id: int) -> None:
        customer = self.customer_repo.get_by_id(customer_id, company_id=company_id)
        if customer is None:
            raise NotFoundError("客户不存在")
        customer.status = 0
        customer.soft_delete()
        db.session.commit()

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
            if self.customer_repo.get_by_id(rel_id, company_id=company_id) is None:
                raise NotFoundError("客户不存在")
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

    def update_contact(
        self,
        *,
        company_id: int,
        contact_id: int,
        payload: CompanyContactUpdateSchema,
    ) -> dict[str, Any]:
        contact = db.session.scalars(
            select(CompanyContact).where(
                CompanyContact.id == contact_id,
                CompanyContact.company_id == company_id,
            )
        ).first()
        if contact is None:
            raise NotFoundError("联系人不存在")
        for k, v in payload.model_dump(exclude_none=True).items():
            setattr(contact, k, v)
        db.session.commit()
        return contact.to_dict()

    def delete_contact(self, *, company_id: int, contact_id: int) -> None:
        contact = db.session.scalars(
            select(CompanyContact).where(
                CompanyContact.id == contact_id,
                CompanyContact.company_id == company_id,
            )
        ).first()
        if contact is None:
            raise NotFoundError("联系人不存在")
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
        if self.customer_repo.get_by_id(customer_id, company_id=company_id) is None:
            raise NotFoundError("客户不存在")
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
                Supplier.supplier_name.ilike(like)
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
        for k, v in payload.model_dump(exclude_none=True).items():
            if k == "taxpayer_type":
                setattr(sup, k, v.value)
            else:
                setattr(sup, k, v)
        db.session.commit()
        return sup.to_dict()

    def delete_supplier(self, *, company_id: int, supplier_id: int) -> None:
        sup = db.session.scalars(
            select(Supplier).where(
                Supplier.id == supplier_id,
                Supplier.company_id == company_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sup is None:
            raise NotFoundError("租户私有供应商不存在（全局共享供应商禁止跨租户删除）")
        sup.status = 0
        sup.soft_delete()
        db.session.commit()

    def create_supplier_quote(
        self, *, company_id: int, payload: SupplierQuoteCreateSchema
    ) -> dict[str, Any]:
        if payload.is_global and not get_context().is_super_admin:
            raise PermissionDeniedError("仅管理员可创建全局通用报价")
        target_company_id = GLOBAL_COMPANY_ID if payload.is_global else company_id
        today = today_utc()
        quote = SupplierQuote(
            company_id=target_company_id,
            quote_no=generate_doc_no(DocPrefix.QUOTE.value),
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
        if query.active_only:
            today = today_utc()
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
                select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(supplier_ids))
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
