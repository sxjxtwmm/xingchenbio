"""Customer repository aligned with `customer`, `company_contact`, `customer_shop_rel`."""

from __future__ import annotations

from sqlalchemy import delete, or_, select, update

from app.core.constants import ContactRelType
from app.extensions import db
from app.models.finance import MonthlyStatement
from app.models.fulfillment import SalesReturnNote, SampleOrder
from app.models.order import OrderInfo
from app.models.partner import CompanyContact, Customer, CustomerFollowUp, CustomerShopRel
from app.repositories.base import BaseRepository


class CustomerRepository(BaseRepository[Customer]):
    """Deduplication and transactional merge updates over `customer`."""

    def __init__(self) -> None:
        super().__init__(Customer)

    def find_duplicates(
        self,
        *,
        company_id: int,
        customer_name: str,
        credit_code: str = "",
        phone: str = "",
    ) -> list[Customer]:
        conditions = [Customer.customer_name == customer_name]
        if credit_code:
            conditions.append(Customer.credit_code == credit_code)
        if phone:
            conditions.append(Customer.phone == phone)

        stmt = self.base_query(company_id=company_id).where(or_(*conditions))
        return list(db.session.scalars(stmt).all())

    def reassign_customer_references(
        self,
        *,
        company_id: int,
        source_ids: list[int],
        target_id: int,
    ) -> dict[str, int]:
        """Batch-reassign all business records from source customers to target customer."""
        counts: dict[str, int] = {}

        # 1. Unified contact table (rel_type = 'CUSTOMER')
        res_contacts = db.session.execute(
            update(CompanyContact)
            .where(
                CompanyContact.company_id == company_id,
                CompanyContact.rel_type == ContactRelType.CUSTOMER.value,
                CompanyContact.rel_id.in_(source_ids),
            )
            .values(rel_id=target_id)
        )
        counts["contacts"] = int(res_contacts.rowcount or 0)

        # 2. Direct customer_id tables
        for label, model_cls in [
            ("orders", OrderInfo),
            ("sales_returns", SalesReturnNote),
            ("samples", SampleOrder),
            ("follow_ups", CustomerFollowUp),
            ("monthly_statements", MonthlyStatement),
        ]:
            res = db.session.execute(
                update(model_cls)
                .where(
                    model_cls.company_id == company_id,
                    model_cls.customer_id.in_(source_ids),
                )
                .values(customer_id=target_id)
            )
            counts[label] = int(res.rowcount or 0)

        # 3. Merge customer_shop_rel respecting uk_customer_shop (company_id, customer_id, shop_id)
        existing_shop_ids = {
            row[0]
            for row in db.session.execute(
                select(CustomerShopRel.shop_id).where(
                    CustomerShopRel.company_id == company_id,
                    CustomerShopRel.customer_id == target_id,
                )
            ).all()
        }
        source_rels = list(
            db.session.scalars(
                select(CustomerShopRel).where(
                    CustomerShopRel.company_id == company_id,
                    CustomerShopRel.customer_id.in_(source_ids),
                )
            ).all()
        )
        migrated_shops = 0
        duplicate_rel_ids: list[int] = []
        for rel in source_rels:
            if rel.shop_id in existing_shop_ids:
                duplicate_rel_ids.append(rel.id)
            else:
                rel.customer_id = target_id
                existing_shop_ids.add(rel.shop_id)
                migrated_shops += 1
        if duplicate_rel_ids:
            db.session.execute(
                delete(CustomerShopRel).where(CustomerShopRel.id.in_(duplicate_rel_ids))
            )
        counts["shop_links"] = migrated_shops
        return counts
