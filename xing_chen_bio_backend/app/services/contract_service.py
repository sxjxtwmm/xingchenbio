from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from flask import current_app
from sqlalchemy import false, func, select, update

from app.core.constants import (
    CONTRACT_TRANSITIONS,
    DELETED_AT_ZERO,
    ContactRelType,
    ContractDirection,
    ContractSettlementType,
    ContractStatus,
    ContractTaxMode,
    ContractType,
    CustomerFollowStage,
    DataScope,
    DocPrefix,
    OrderStatus,
    PurchaseStatus,
)
from app.core.context import RequestContext
from app.core.exceptions import (
    BusinessError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.core.permissions import SUPPLIER_SOURCE_VIEW_PERMS
from app.extensions import db
from app.models.base import _now_naive
from app.models.contract import Contract, ContractItem, ContractTemplate
from app.models.order import OrderInfo, OrderItem
from app.models.org import Employee, LegalEntity, Shop, Warehouse
from app.models.partner import CompanyContact, Customer, Supplier
from app.models.product import Product, ProductSku
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.schemas.contract import (
    ContractApproveSchema,
    ContractCompleteSchema,
    ContractCreateSchema,
    ContractItemInput,
    ContractMarkSentSchema,
    ContractMarkSignedSchema,
    ContractQuerySchema,
    ContractRejectSchema,
    ContractSubmitSchema,
    ContractTemplateCreateSchema,
    ContractTemplateQuerySchema,
    ContractTemplateUpdateSchema,
    ContractUpdateSchema,
    ContractVoidSchema,
    PartySnapshotOverrideInput,
)
from app.services.auth_service import AuthService
from app.utils.codegen import next_doc_no
from app.utils.contract_util import (
    BUILTIN_CONTRACT_TEMPLATES,
    clauses_differ_from_template,
    compute_contract_totals,
    evaluate_approval_reasons,
    tax_rate_for_mode,
    validate_signed_scan_bytes,
)
from app.utils.date_util import today_business
from app.utils.query_util import escape_like
from app.utils.tx_util import transactional

logger = logging.getLogger(__name__)

_SALES_VIEW_PERMS: frozenset[str] = frozenset(
    {
        "contract:write",
        "contract:approve",
        "order:write",
        "order:assign",
        "finance:read",
        "finance:write",
        "report:read",
    }
)
_PURCHASE_VIEW_PERMS: frozenset[str] = frozenset(
    {
        "contract:purchase_write",
        "contract:purchase_approve",
        "purchase:read",
        "purchase:write",
        "supplier:read",
        "finance:read",
        "finance:write",
    }
)

_DIRECTION_PERM_MATRIX: dict[str, dict[str, frozenset[str]]] = {
    ContractDirection.SALES.value: {
        "view": _SALES_VIEW_PERMS,
        "write": frozenset({"contract:write"}),
        "approve": frozenset({"contract:approve"}),
    },
    ContractDirection.PURCHASE.value: {
        "view": _PURCHASE_VIEW_PERMS,
        "write": frozenset({"contract:purchase_write"}),
        "approve": frozenset({"contract:purchase_approve"}),
    },
}

_SIGNED_FILE_ALLOWED_STATUSES: frozenset[str] = frozenset(
    {
        ContractStatus.APPROVED.value,
        ContractStatus.SENT.value,
        ContractStatus.SIGNED.value,
        ContractStatus.EXECUTING.value,
        ContractStatus.COMPLETED.value,
    }
)

_LINKABLE_CONTRACT_STATUSES: frozenset[str] = frozenset(
    {
        ContractStatus.APPROVED.value,
        ContractStatus.SENT.value,
        ContractStatus.SIGNED.value,
        ContractStatus.EXECUTING.value,
    }
)


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _build_sku_spec_text(sku: ProductSku, product: Product | None) -> str:
    parts: list[str] = []
    if sku.purity is not None and Decimal(sku.purity) > Decimal("0"):
        purity_s = format(Decimal(sku.purity).normalize(), "f")
        if "." in purity_s:
            purity_s = purity_s.rstrip("0").rstrip(".")
        parts.append(f"含量 {purity_s}%")
    mesh = (sku.mesh_size or (product.mesh_size if product else "") or "").strip()
    if mesh:
        parts.append(mesh)
    extract = (sku.extraction_method or "").strip()
    if extract:
        parts.append(extract)
    grade = (sku.grade or (product.grade if product else "") or "").strip()
    if grade:
        parts.append(grade)
    cas = (sku.cas_no or (product.cas_no if product else "") or "").strip()
    if cas:
        parts.append(f"CAS {cas}")
    return " / ".join(parts)


class ContractService:
    @staticmethod
    def _has_supplier_source_perm(ctx: RequestContext) -> bool:
        if ctx.is_super_admin:
            return True
        return any(ctx.has_permission(p) for p in SUPPLIER_SOURCE_VIEW_PERMS)

    @classmethod
    def _has_direction_perm(cls, ctx: RequestContext, direction: str, action: str) -> bool:
        if ctx.is_super_admin:
            return True
        if direction == ContractDirection.PURCHASE.value and not cls._has_supplier_source_perm(ctx):
            return False
        required = _DIRECTION_PERM_MATRIX.get(direction, {}).get(action, frozenset())
        return any(ctx.has_permission(p) for p in required)

    @classmethod
    def _assert_direction_perm(cls, ctx: RequestContext, direction: str, action: str) -> None:
        if cls._has_direction_perm(ctx, direction, action):
            return
        if direction == ContractDirection.PURCHASE.value:
            raise PermissionDeniedError("当前角色无权操作采购合同或查看供应商合同数据")
        raise PermissionDeniedError("当前角色无权操作销售合同数据")

    @classmethod
    def _assert_contract_access(
        cls,
        contract: Contract,
        ctx: RequestContext,
        action: str,
    ) -> None:
        cls._assert_direction_perm(ctx, contract.direction, action)
        if contract.direction == ContractDirection.SALES.value:
            AuthService.assert_record_in_scope(
                ctx=ctx,
                employee_id=contract.employee_id,
                shop_id=contract.shop_id,
            )

    @staticmethod
    def _transition_status(contract: Contract, target: ContractStatus) -> None:
        current = str(contract.status or ContractStatus.DRAFT.value)
        allowed = CONTRACT_TRANSITIONS.get(current, frozenset())
        if target.value not in allowed:
            raise BusinessError(
                f"合同当前状态为 {current}，不允许流转至 {target.value}"
            )
        contract.status = target.value

    @staticmethod
    def _get_contract_locked(contract_id: int) -> Contract:
        conditions = (
            Contract.id == contract_id,
            Contract.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(Contract).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(Contract)
                .where(*conditions)
                .values(updated_at=Contract.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        contract = db.session.scalars(stmt).first()
        if contract is None:
            raise NotFoundError("合同不存在")
        return contract

    @staticmethod
    def _is_same_maker(contract: Contract, ctx: RequestContext) -> bool:
        same_creator_emp = (
            contract.created_by is not None
            and ctx.employee_id is not None
            and int(contract.created_by) == int(ctx.employee_id)
        )
        same_submitter_emp = (
            contract.submitted_by is not None
            and ctx.employee_id is not None
            and int(contract.submitted_by) == int(ctx.employee_id)
        )
        same_creator_user = (
            contract.created_user_id is not None
            and ctx.user_id is not None
            and int(contract.created_user_id) == int(ctx.user_id)
        )
        same_submitter_user = (
            contract.submitted_user_id is not None
            and ctx.user_id is not None
            and int(contract.submitted_user_id) == int(ctx.user_id)
        )
        return bool(
            same_creator_emp
            or same_submitter_emp
            or same_creator_user
            or same_submitter_user
        )

    @staticmethod
    def ensure_builtin_templates(*, commit: bool = True) -> list[ContractTemplate]:
        existing = {
            t.template_code: t
            for t in db.session.scalars(
                select(ContractTemplate).where(
                    ContractTemplate.deleted_at == DELETED_AT_ZERO
                )
            ).all()
        }
        added = False
        for tpl_def in BUILTIN_CONTRACT_TEMPLATES:
            code = str(tpl_def["template_code"])
            if code in existing:
                continue
            tpl = ContractTemplate(
                template_code=code,
                template_name=str(tpl_def["template_name"]),
                direction=str(tpl_def["direction"]),
                contract_type=str(tpl_def["contract_type"]),
                title_text=str(tpl_def["title_text"]),
                default_tax_mode=str(tpl_def["default_tax_mode"]),
                clauses_json=json.dumps(tpl_def["clauses"], ensure_ascii=False),
                is_default=int(tpl_def.get("is_default", 0)),
                status=1,
            )
            db.session.add(tpl)
            existing[code] = tpl
            added = True
        if added:
            db.session.flush()
            if commit:
                db.session.commit()
        return list(existing.values())

    @staticmethod
    def _serialize_template(tpl: ContractTemplate) -> dict[str, Any]:
        d = tpl.to_dict(exclude={"clauses_json"})
        d["clauses"] = _safe_json_loads(tpl.clauses_json, [])
        return d

    def list_templates(
        self,
        *,
        query: ContractTemplateQuerySchema,
        ctx: RequestContext,
    ) -> list[dict[str, Any]]:
        self.ensure_builtin_templates(commit=True)

        if query.direction is not None:
            self._assert_direction_perm(ctx, query.direction.value, "view")
            allowed_dirs = [query.direction.value]
        else:
            allowed_dirs = [
                d
                for d in (
                    ContractDirection.SALES.value,
                    ContractDirection.PURCHASE.value,
                )
                if self._has_direction_perm(ctx, d, "view")
            ]
            if not allowed_dirs:
                raise PermissionDeniedError("当前角色无权查看合同模板")

        stmt = select(ContractTemplate).where(
            ContractTemplate.deleted_at == DELETED_AT_ZERO,
            ContractTemplate.direction.in_(allowed_dirs),
        )
        if query.contract_type is not None:
            stmt = stmt.where(ContractTemplate.contract_type == query.contract_type.value)
        if query.status is not None:
            stmt = stmt.where(ContractTemplate.status == query.status)
        rows = list(
            db.session.scalars(
                stmt.order_by(
                    ContractTemplate.direction.asc(),
                    ContractTemplate.is_default.desc(),
                    ContractTemplate.id.asc(),
                )
            ).all()
        )
        return [self._serialize_template(r) for r in rows]

    @transactional
    def create_template(
        self,
        *,
        payload: ContractTemplateCreateSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        self._assert_direction_perm(ctx, payload.direction.value, "approve")
        dup = db.session.scalars(
            select(ContractTemplate).where(
                ContractTemplate.template_code == payload.template_code,
                ContractTemplate.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dup is not None:
            raise ConflictError(f"模板编码「{payload.template_code}」已存在")

        if int(payload.is_default) == 1:
            db.session.execute(
                update(ContractTemplate)
                .where(
                    ContractTemplate.direction == payload.direction.value,
                    ContractTemplate.contract_type == payload.contract_type.value,
                    ContractTemplate.deleted_at == DELETED_AT_ZERO,
                )
                .values(is_default=0)
            )

        clauses_data = [{"title": c.title, "body": c.body} for c in payload.clauses]
        tpl = ContractTemplate(
            template_code=payload.template_code,
            template_name=payload.template_name,
            direction=payload.direction.value,
            contract_type=payload.contract_type.value,
            title_text=payload.title_text,
            default_tax_mode=payload.default_tax_mode.value,
            clauses_json=json.dumps(clauses_data, ensure_ascii=False),
            is_default=int(payload.is_default),
            status=int(payload.status),
            created_by=ctx.employee_id,
        )
        db.session.add(tpl)
        db.session.flush()
        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="create_template",
            biz_id=tpl.id,
            detail={
                "template_code": tpl.template_code,
                "direction": tpl.direction,
                "contract_type": tpl.contract_type,
            },
        )
        db.session.commit()
        return self._serialize_template(tpl)

    @transactional
    def update_template(
        self,
        *,
        template_id: int,
        payload: ContractTemplateUpdateSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        tpl = db.session.scalars(
            select(ContractTemplate).where(
                ContractTemplate.id == template_id,
                ContractTemplate.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if tpl is None:
            raise NotFoundError("合同模板不存在")
        self._assert_direction_perm(ctx, tpl.direction, "approve")

        if payload.template_name is not None:
            tpl.template_name = payload.template_name
        if payload.title_text is not None:
            tpl.title_text = payload.title_text
        if payload.default_tax_mode is not None:
            tpl.default_tax_mode = payload.default_tax_mode.value
        if payload.clauses is not None:
            tpl.clauses_json = json.dumps(
                [{"title": c.title, "body": c.body} for c in payload.clauses],
                ensure_ascii=False,
            )
        if payload.status is not None:
            tpl.status = int(payload.status)
        if payload.is_default is not None:
            if int(payload.is_default) == 1:
                db.session.execute(
                    update(ContractTemplate)
                    .where(
                        ContractTemplate.direction == tpl.direction,
                        ContractTemplate.contract_type == tpl.contract_type,
                        ContractTemplate.id != tpl.id,
                        ContractTemplate.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(is_default=0)
                )
            tpl.is_default = int(payload.is_default)

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="update_template",
            biz_id=tpl.id,
            detail={"template_code": tpl.template_code, "direction": tpl.direction},
        )
        db.session.commit()
        return self._serialize_template(tpl)

    @staticmethod
    def _entity_to_party_dict(entity: LegalEntity | None) -> dict[str, str]:
        if entity is None:
            return {
                "name": "",
                "credit_code": "",
                "legal_person": "",
                "contact_person": "",
                "phone": "",
                "address": "",
                "bank_name": "",
                "bank_account": "",
                "bank_cnaps": "",
                "taxpayer_type": "",
            }
        return {
            "name": str(entity.entity_name or ""),
            "credit_code": str(entity.tax_no or ""),
            "legal_person": str(entity.legal_person or ""),
            "contact_person": str(entity.contact_person or ""),
            "phone": str(entity.contact_phone or ""),
            "address": str(entity.address or ""),
            "bank_name": str(entity.bank_name or ""),
            "bank_account": str(entity.bank_account or ""),
            "bank_cnaps": str(entity.bank_cnaps or ""),
            "taxpayer_type": str(entity.taxpayer_type or ""),
        }

    @staticmethod
    def _customer_to_party_dict(
        customer: Customer, contact: CompanyContact | None
    ) -> dict[str, str]:
        return {
            "name": str((customer.license_name or "").strip() or customer.customer_name or ""),
            "credit_code": str(customer.credit_code or ""),
            "legal_person": "",
            "contact_person": str(
                (contact.contact_name if contact else "") or customer.contact_person or ""
            ),
            "phone": str(
                (contact.contact_phone if contact else "") or customer.phone or ""
            ),
            "address": "",
            "bank_name": "",
            "bank_account": "",
            "bank_cnaps": "",
            "taxpayer_type": "",
        }

    @staticmethod
    def _supplier_to_party_dict(
        supplier: Supplier, contact: CompanyContact | None
    ) -> dict[str, str]:
        return {
            "name": str(supplier.supplier_name or ""),
            "credit_code": str(supplier.credit_code or ""),
            "legal_person": "",
            "contact_person": str(
                (contact.contact_name if contact else "") or supplier.contact_person or ""
            ),
            "phone": str(
                (contact.contact_phone if contact else "") or supplier.contact_phone or ""
            ),
            "address": str(supplier.address or ""),
            "bank_name": str(supplier.bank_name or ""),
            "bank_account": str(supplier.bank_account or ""),
            "bank_cnaps": str(supplier.bank_cnaps or ""),
            "taxpayer_type": str(supplier.taxpayer_type or ""),
        }

    @staticmethod
    def _merge_party_override(
        base: dict[str, str],
        override: PartySnapshotOverrideInput | None,
    ) -> dict[str, str]:
        merged = dict(base)
        if override is None:
            return merged
        for k, v in override.model_dump(exclude_none=True).items():
            merged[k] = str(v)
        return merged

    def _resolve_legal_entity(
        self,
        *,
        entity_id: int | None,
        shop: Shop | None = None,
    ) -> LegalEntity | None:
        resolved_id = entity_id or (shop.entity_id if shop else None)
        if resolved_id is not None:
            entity = db.session.scalars(
                select(LegalEntity).where(
                    LegalEntity.id == resolved_id,
                    LegalEntity.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if entity is None:
                raise NotFoundError("所选我司经营主体不存在")
            if int(entity.status if entity.status is not None else 1) != 1:
                raise BusinessError("所选经营主体已停用")
            return entity
        return db.session.scalars(
            select(LegalEntity)
            .where(
                LegalEntity.deleted_at == DELETED_AT_ZERO,
                LegalEntity.status == 1,
            )
            .order_by(LegalEntity.id.asc())
        ).first()

    def _resolve_template(
        self,
        *,
        direction: str,
        contract_type: str,
        template_id: int | None,
        auto_default: bool,
    ) -> ContractTemplate | None:
        if template_id is not None:
            tpl = db.session.scalars(
                select(ContractTemplate).where(
                    ContractTemplate.id == template_id,
                    ContractTemplate.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if tpl is None:
                raise NotFoundError("所选合同模板不存在")
            if tpl.direction != direction:
                raise BusinessError("合同模板方向与当前合同方向不匹配")
            if int(tpl.status or 0) != 1:
                raise BusinessError("所选合同模板已停用")
            return tpl
        if not auto_default:
            return None
        self.ensure_builtin_templates(commit=False)
        tpl = db.session.scalars(
            select(ContractTemplate)
            .where(
                ContractTemplate.direction == direction,
                ContractTemplate.contract_type == contract_type,
                ContractTemplate.status == 1,
                ContractTemplate.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(ContractTemplate.is_default.desc(), ContractTemplate.id.asc())
        ).first()
        if tpl is not None:
            return tpl
        return db.session.scalars(
            select(ContractTemplate)
            .where(
                ContractTemplate.direction == direction,
                ContractTemplate.status == 1,
                ContractTemplate.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(ContractTemplate.is_default.desc(), ContractTemplate.id.asc())
        ).first()

    def _build_contract_items(
        self,
        *,
        items_in: list[ContractItemInput],
    ) -> list[dict[str, Any]]:
        if not items_in:
            return []
        sku_ids = {int(it.sku_id) for it in items_in if it.sku_id is not None}
        sku_map: dict[int, tuple[ProductSku, Product | None]] = {}
        if sku_ids:
            rows = db.session.execute(
                select(ProductSku, Product)
                .outerjoin(Product, Product.id == ProductSku.product_id)
                .where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
            sku_map = {int(sku.id): (sku, prod) for sku, prod in rows}
            missing = sorted(sku_ids - set(sku_map.keys()))
            if missing:
                raise NotFoundError(
                    f"合同商品 SKU 不存在或已删除: {', '.join(str(s) for s in missing)}"
                )

        built: list[dict[str, Any]] = []
        for idx, it in enumerate(items_in, start=1):
            sku_obj: ProductSku | None = None
            prod_obj: Product | None = None
            if it.sku_id is not None:
                sku_obj, prod_obj = sku_map[int(it.sku_id)]

            product_name = (it.product_name or "").strip()
            if not product_name and prod_obj is not None:
                product_name = str(prod_obj.product_name or "")
            if not product_name and sku_obj is not None:
                product_name = str(sku_obj.sku_code or "")
            if not product_name:
                raise ValidationError(f"第 {idx} 行合同明细缺少商品名称")

            spec_text = (it.spec_text or "").strip()
            if not spec_text and sku_obj is not None:
                spec_text = _build_sku_spec_text(sku_obj, prod_obj)

            package_size = (it.package_size or "").strip()
            if not package_size and sku_obj is not None:
                package_size = str(sku_obj.package_size or "")

            unit = (it.unit or "").strip()
            if not unit and sku_obj is not None:
                unit = str(sku_obj.base_unit or "kg")
            unit = unit or "kg"

            quality_standard = (it.quality_standard or "").strip()
            if not quality_standard and sku_obj is not None:
                tm = (sku_obj.test_method or (prod_obj.test_method if prod_obj else "") or "").strip()
                quality_standard = (
                    f"符合COA标准（检测方法：{tm}）" if tm else "符合出厂COA检验标准"
                )

            qty = Decimal(it.quantity).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            price = Decimal(it.unit_price).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            line_amount = (qty * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            built.append(
                {
                    "sort_order": idx,
                    "sku_id": int(it.sku_id) if it.sku_id is not None else None,
                    "product_name": product_name,
                    "spec_text": spec_text[:255],
                    "package_size": package_size[:100],
                    "unit": unit[:20],
                    "quantity": qty,
                    "unit_price": price,
                    "line_amount": line_amount,
                    "quality_standard": quality_standard[:255],
                    "item_remark": (it.item_remark or "").strip()[:255],
                }
            )
        return built

    def _items_from_sales_order(self, order_id: int) -> list[ContractItemInput]:
        oi_rows = list(
            db.session.scalars(
                select(OrderItem)
                .where(
                    OrderItem.order_id == order_id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(OrderItem.id.asc())
            ).all()
        )
        return [
            ContractItemInput(
                sku_id=int(oi.sku_id),
                unit=str(oi.unit or "kg"),
                quantity=Decimal(oi.quantity),
                unit_price=Decimal(oi.unit_price),
                item_remark=str(oi.line_reason or ""),
            )
            for oi in oi_rows
        ]

    def _items_from_purchase_order(self, purchase_id: int) -> list[ContractItemInput]:
        poi_rows = list(
            db.session.scalars(
                select(PurchaseOrderItem)
                .where(
                    PurchaseOrderItem.purchase_id == purchase_id,
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(PurchaseOrderItem.id.asc())
            ).all()
        )
        sku_ids = {int(i.sku_id) for i in poi_rows}
        unit_map: dict[int, str] = {}
        if sku_ids:
            unit_map = {
                int(sid): str(bu or "kg")
                for sid, bu in db.session.execute(
                    select(ProductSku.id, ProductSku.base_unit).where(
                        ProductSku.id.in_(sku_ids)
                    )
                ).all()
            }
        return [
            ContractItemInput(
                sku_id=int(poi.sku_id),
                unit=unit_map.get(int(poi.sku_id), "kg"),
                quantity=Decimal(poi.quantity),
                unit_price=Decimal(poi.unit_price),
                item_remark=str(poi.remark or ""),
            )
            for poi in poi_rows
        ]

    @transactional
    def create_contract(
        self,
        *,
        payload: ContractCreateSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        direction = payload.direction.value
        self._assert_direction_perm(ctx, direction, "write")

        customer: Customer | None = None
        supplier: Supplier | None = None
        contact: CompanyContact | None = None
        shop: Shop | None = None
        source_order: OrderInfo | None = None
        source_po: PurchaseOrder | None = None

        resolved_items_in = list(payload.items)
        resolved_shop_id = payload.shop_id
        resolved_employee_id = payload.employee_id
        delivery_address = (payload.delivery_address or "").strip()
        delivery_contact = (payload.delivery_contact or "").strip()
        delivery_phone = (payload.delivery_phone or "").strip()
        default_settlement_from_source: str | None = None

        if direction == ContractDirection.SALES.value:
            resolved_customer_id = payload.customer_id
            if payload.source_order_id is not None:
                source_order = db.session.scalars(
                    select(OrderInfo).where(
                        OrderInfo.id == payload.source_order_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if source_order is None:
                    raise NotFoundError("关联来源销售订单不存在")
                if source_order.order_status == OrderStatus.CANCELLED.value:
                    raise BusinessError("已取消的销售订单不能用于生成合同")
                AuthService.assert_record_in_scope(
                    ctx=ctx,
                    employee_id=source_order.employee_id,
                    shop_id=source_order.shop_id,
                )
                if source_order.customer_id is None:
                    raise BusinessError("来源销售订单缺少客户信息")
                if (
                    resolved_customer_id is not None
                    and int(resolved_customer_id) != int(source_order.customer_id)
                ):
                    raise BusinessError("合同客户与来源销售订单客户不一致")
                resolved_customer_id = int(source_order.customer_id)
                if resolved_shop_id is None:
                    resolved_shop_id = int(source_order.shop_id)
                if resolved_employee_id is None:
                    resolved_employee_id = source_order.employee_id
                if not delivery_contact:
                    delivery_contact = str(source_order.consignee or "")
                if not delivery_phone:
                    delivery_phone = str(source_order.consignee_phone or "")
                if not delivery_address:
                    delivery_address = str(source_order.consignee_address or "")
                if source_order.settlement_type == ContractSettlementType.MONTHLY.value:
                    default_settlement_from_source = ContractSettlementType.MONTHLY.value
                if not resolved_items_in:
                    resolved_items_in = self._items_from_sales_order(source_order.id)

            if resolved_customer_id is None:
                raise ValidationError("销售合同必须指定客户")
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == resolved_customer_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is None:
                raise NotFoundError("客户不存在")
            if int(customer.status if customer.status is not None else 1) != 1:
                raise BusinessError("该客户已停用，禁止起草销售合同")

            from app.services.customer_service import CustomerService

            CustomerService._assert_customer_owned(
                customer=customer, ctx=ctx, action_label="起草销售合同"
            )

            if resolved_shop_id is None:
                resolved_shop_id = customer.owner_shop_id or (
                    ctx.shop_ids[0] if ctx.shop_ids else None
                )
            if resolved_shop_id is not None:
                shop = db.session.scalars(
                    select(Shop).where(
                        Shop.id == resolved_shop_id,
                        Shop.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if shop is None:
                    raise NotFoundError("所属店铺不存在")
                if int(shop.status if shop.status is not None else 1) != 1:
                    raise BusinessError("所属店铺已停用")

            if not ctx.is_super_admin:
                if ctx.data_scope == DataScope.SHOP.value:
                    if resolved_shop_id is None or resolved_shop_id not in ctx.shop_ids:
                        raise PermissionDeniedError("无权在非负责店铺起草销售合同")
                elif ctx.data_scope == DataScope.SELF.value:
                    if (
                        resolved_shop_id is not None
                        and ctx.shop_ids
                        and resolved_shop_id not in ctx.shop_ids
                    ):
                        raise PermissionDeniedError("无权在非本人负责店铺起草销售合同")
                    if (
                        payload.employee_id is not None
                        and ctx.employee_id is not None
                        and payload.employee_id != ctx.employee_id
                    ):
                        raise PermissionDeniedError("销售员不能冒名替其他员工起草销售合同")
                    resolved_employee_id = ctx.employee_id

            if resolved_employee_id is None:
                resolved_employee_id = ctx.employee_id or customer.owner_employee_id

            if payload.contact_id is not None:
                contact = db.session.scalars(
                    select(CompanyContact).where(
                        CompanyContact.id == payload.contact_id,
                        CompanyContact.rel_type == ContactRelType.CUSTOMER.value,
                        CompanyContact.rel_id == customer.id,
                    )
                ).first()
                if contact is None:
                    raise NotFoundError("所选客户联系人不存在")

            if not delivery_contact:
                delivery_contact = (
                    str(contact.contact_name) if contact else str(customer.contact_person or "")
                )
            if not delivery_phone:
                delivery_phone = (
                    str(contact.contact_phone or "") if contact else str(customer.phone or "")
                )

        elif direction == ContractDirection.PURCHASE.value:
            resolved_supplier_id = payload.supplier_id
            if payload.source_purchase_id is not None:
                source_po = db.session.scalars(
                    select(PurchaseOrder).where(
                        PurchaseOrder.id == payload.source_purchase_id,
                        PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if source_po is None:
                    raise NotFoundError("关联来源采购单不存在")
                if source_po.status == PurchaseStatus.CANCELLED.value:
                    raise BusinessError("已取消的采购单不能用于生成采购合同")
                if (
                    resolved_supplier_id is not None
                    and int(resolved_supplier_id) != int(source_po.supplier_id)
                ):
                    raise BusinessError("合同供应商与来源采购单供应商不一致")
                resolved_supplier_id = int(source_po.supplier_id)
                if resolved_employee_id is None:
                    resolved_employee_id = source_po.employee_id
                if source_po.warehouse_id:
                    wh = db.session.scalars(
                        select(Warehouse).where(
                            Warehouse.id == source_po.warehouse_id,
                            Warehouse.deleted_at == DELETED_AT_ZERO,
                        )
                    ).first()
                    if wh is not None:
                        if not delivery_address:
                            delivery_address = str(wh.address or "")
                        if not delivery_contact:
                            delivery_contact = str(wh.contact or "")
                        if not delivery_phone:
                            delivery_phone = str(wh.phone or "")
                if not resolved_items_in:
                    resolved_items_in = self._items_from_purchase_order(source_po.id)

            if resolved_supplier_id is None:
                raise ValidationError("采购合同必须指定供应商")
            supplier = db.session.scalars(
                select(Supplier).where(
                    Supplier.id == resolved_supplier_id,
                    Supplier.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if supplier is None:
                raise NotFoundError("供应商不存在")
            if int(supplier.status if supplier.status is not None else 1) != 1:
                raise BusinessError("该供应商已停用，禁止起草采购合同")

            if resolved_employee_id is None:
                resolved_employee_id = ctx.employee_id
            resolved_shop_id = None

            if payload.contact_id is not None:
                contact = db.session.scalars(
                    select(CompanyContact).where(
                        CompanyContact.id == payload.contact_id,
                        CompanyContact.rel_type == ContactRelType.SUPPLIER.value,
                        CompanyContact.rel_id == supplier.id,
                    )
                ).first()
                if contact is None:
                    raise NotFoundError("所选供应商联系人不存在")

        else:
            raise ValidationError(f"不支持的合同方向: {direction}")

        if (
            payload.contract_type != ContractType.FRAMEWORK
            and not resolved_items_in
        ):
            raise ValidationError("现货或月结合同至少需要一条商品明细")

        entity = self._resolve_legal_entity(entity_id=payload.entity_id, shop=shop)
        template = self._resolve_template(
            direction=direction,
            contract_type=payload.contract_type.value,
            template_id=payload.template_id,
            auto_default=(payload.clauses is None),
        )

        template_clauses = _safe_json_loads(template.clauses_json, []) if template else []
        if payload.clauses is not None:
            final_clauses = [{"title": c.title, "body": c.body} for c in payload.clauses]
        else:
            final_clauses = list(template_clauses)

        if template is not None:
            is_modified = 1 if clauses_differ_from_template(final_clauses, template_clauses) else 0
        else:
            is_modified = 1 if bool(final_clauses) else 0

        title = (payload.title or "").strip()
        if not title:
            if template is not None:
                title = template.title_text
            else:
                title = "植物提取物购销合同" if direction == ContractDirection.SALES.value else "原料采购合同"

        tax_mode = (
            payload.tax_mode.value
            if payload.tax_mode is not None
            else (template.default_tax_mode if template else ContractTaxMode.TAX_INCLUDED_13.value)
        )
        try:
            tax_rate = tax_rate_for_mode(tax_mode, payload.tax_rate)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        if payload.settlement_type is not None:
            settlement_type = payload.settlement_type.value
        elif payload.contract_type == ContractType.MONTHLY:
            settlement_type = ContractSettlementType.MONTHLY.value
        elif default_settlement_from_source:
            settlement_type = default_settlement_from_source
        else:
            settlement_type = ContractSettlementType.PREPAID.value

        monthly_due_day = payload.monthly_due_day
        if settlement_type == ContractSettlementType.MONTHLY.value and monthly_due_day is None:
            monthly_due_day = (
                int(customer.monthly_due_day or 15) if customer is not None else 15
            )

        if direction == ContractDirection.SALES.value:
            assert customer is not None
            party_a_base = self._customer_to_party_dict(customer, contact)
            party_b_base = self._entity_to_party_dict(entity)
        else:
            assert supplier is not None
            party_a_base = self._entity_to_party_dict(entity)
            party_b_base = self._supplier_to_party_dict(supplier, contact)

        party_a = self._merge_party_override(party_a_base, payload.party_a_override)
        party_b = self._merge_party_override(party_b_base, payload.party_b_override)

        built_items = self._build_contract_items(items_in=resolved_items_in)
        total_qty, total_amount, total_amount_cn = compute_contract_totals(built_items)

        prefix = (
            DocPrefix.SALES_CONTRACT.value
            if direction == ContractDirection.SALES.value
            else DocPrefix.PURCHASE_CONTRACT.value
        )
        contract = Contract(
            contract_no=next_doc_no(prefix=prefix),
            direction=direction,
            contract_type=payload.contract_type.value,
            title=title,
            template_id=template.id if template is not None else None,
            status=ContractStatus.DRAFT.value,
            customer_id=customer.id if customer is not None else None,
            supplier_id=supplier.id if supplier is not None else None,
            contact_id=contact.id if contact is not None else None,
            shop_id=resolved_shop_id,
            entity_id=entity.id if entity is not None else None,
            employee_id=resolved_employee_id,
            source_order_id=source_order.id if source_order is not None else None,
            source_purchase_id=source_po.id if source_po is not None else None,
            sign_date=payload.sign_date or today_business(),
            valid_until=payload.valid_until,
            sign_place=(payload.sign_place or "").strip(),
            tax_mode=tax_mode,
            tax_rate=tax_rate,
            settlement_type=settlement_type,
            deposit_ratio=payload.deposit_ratio,
            monthly_due_day=monthly_due_day,
            freight_payer=payload.freight_payer.value,
            delivery_days=payload.delivery_days,
            delivery_address=delivery_address[:255],
            delivery_contact=delivery_contact[:50],
            delivery_phone=delivery_phone[:32],
            total_qty=total_qty,
            total_amount=total_amount,
            total_amount_cn=total_amount_cn,
            party_a_snapshot_json=json.dumps(party_a, ensure_ascii=False),
            party_b_snapshot_json=json.dumps(party_b, ensure_ascii=False),
            clauses_json=json.dumps(final_clauses, ensure_ascii=False),
            clauses_modified=is_modified,
            approval_required_reasons="",
            remark=(payload.remark or "").strip(),
            created_by=ctx.employee_id,
            created_user_id=ctx.user_id,
        )
        db.session.add(contract)
        db.session.flush()

        for item_data in built_items:
            db.session.add(ContractItem(contract_id=contract.id, **item_data))

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="create",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "contract_type": contract.contract_type,
                "total_amount": str(contract.total_amount),
                "clauses_modified": int(contract.clauses_modified),
                "source_order_id": contract.source_order_id,
                "source_purchase_id": contract.source_purchase_id,
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def update_contract(
        self,
        *,
        contract_id: int,
        payload: ContractUpdateSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "write")
        if contract.status != ContractStatus.DRAFT.value:
            raise BusinessError("仅草稿（DRAFT）状态的合同允许编辑")

        if payload.contract_type is not None:
            contract.contract_type = payload.contract_type.value
        if payload.title is not None:
            contract.title = payload.title

        if payload.shop_id is not None and contract.direction == ContractDirection.SALES.value:
            shop = db.session.scalars(
                select(Shop).where(
                    Shop.id == payload.shop_id,
                    Shop.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if shop is None:
                raise NotFoundError("所属店铺不存在")
            if not ctx.is_super_admin and ctx.data_scope == DataScope.SHOP.value:
                if payload.shop_id not in ctx.shop_ids:
                    raise PermissionDeniedError("无权将合同改派至非负责店铺")
            contract.shop_id = shop.id

        if payload.entity_id is not None:
            entity = self._resolve_legal_entity(entity_id=payload.entity_id)
            if entity is not None:
                contract.entity_id = entity.id
                entity_party = self._entity_to_party_dict(entity)
                if contract.direction == ContractDirection.SALES.value:
                    contract.party_b_snapshot_json = json.dumps(entity_party, ensure_ascii=False)
                else:
                    contract.party_a_snapshot_json = json.dumps(entity_party, ensure_ascii=False)

        if payload.employee_id is not None:
            if not ctx.is_super_admin and ctx.data_scope == DataScope.SELF.value:
                if ctx.employee_id is not None and payload.employee_id != ctx.employee_id:
                    raise PermissionDeniedError("销售员不能将合同归属改为其他员工")
            contract.employee_id = payload.employee_id

        if payload.contact_id is not None:
            rel_type = (
                ContactRelType.CUSTOMER.value
                if contract.direction == ContractDirection.SALES.value
                else ContactRelType.SUPPLIER.value
            )
            rel_id = (
                contract.customer_id
                if contract.direction == ContractDirection.SALES.value
                else contract.supplier_id
            )
            contact = db.session.scalars(
                select(CompanyContact).where(
                    CompanyContact.id == payload.contact_id,
                    CompanyContact.rel_type == rel_type,
                    CompanyContact.rel_id == rel_id,
                )
            ).first()
            if contact is None:
                raise NotFoundError("所选联系人不存在")
            contract.contact_id = contact.id

        if payload.sign_date is not None:
            contract.sign_date = payload.sign_date
        if payload.valid_until is not None:
            contract.valid_until = payload.valid_until
        if contract.sign_date and contract.valid_until and contract.valid_until < contract.sign_date:
            raise ValidationError("合同有效期截止日不能早于签约日期")
        if payload.sign_place is not None:
            contract.sign_place = payload.sign_place

        if payload.tax_mode is not None or payload.tax_rate is not None:
            new_mode = payload.tax_mode.value if payload.tax_mode is not None else contract.tax_mode
            try:
                contract.tax_rate = tax_rate_for_mode(new_mode, payload.tax_rate)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            contract.tax_mode = new_mode

        if payload.settlement_type is not None:
            contract.settlement_type = payload.settlement_type.value
        if payload.deposit_ratio is not None:
            contract.deposit_ratio = payload.deposit_ratio
        if payload.monthly_due_day is not None:
            contract.monthly_due_day = payload.monthly_due_day
        if payload.freight_payer is not None:
            contract.freight_payer = payload.freight_payer.value
        if payload.delivery_days is not None:
            contract.delivery_days = payload.delivery_days
        if payload.delivery_address is not None:
            contract.delivery_address = payload.delivery_address
        if payload.delivery_contact is not None:
            contract.delivery_contact = payload.delivery_contact
        if payload.delivery_phone is not None:
            contract.delivery_phone = payload.delivery_phone
        if payload.remark is not None:
            contract.remark = payload.remark

        if payload.party_a_override is not None:
            cur_a = _safe_json_loads(contract.party_a_snapshot_json, {})
            contract.party_a_snapshot_json = json.dumps(
                self._merge_party_override(cur_a, payload.party_a_override),
                ensure_ascii=False,
            )
        if payload.party_b_override is not None:
            cur_b = _safe_json_loads(contract.party_b_snapshot_json, {})
            contract.party_b_snapshot_json = json.dumps(
                self._merge_party_override(cur_b, payload.party_b_override),
                ensure_ascii=False,
            )

        tpl: ContractTemplate | None = None
        if payload.template_id is not None:
            tpl = self._resolve_template(
                direction=contract.direction,
                contract_type=contract.contract_type,
                template_id=payload.template_id,
                auto_default=False,
            )
            contract.template_id = tpl.id if tpl is not None else None
        elif contract.template_id is not None:
            tpl = db.session.scalars(
                select(ContractTemplate).where(
                    ContractTemplate.id == contract.template_id,
                    ContractTemplate.deleted_at == DELETED_AT_ZERO,
                )
            ).first()

        if payload.clauses is not None:
            final_clauses = [{"title": c.title, "body": c.body} for c in payload.clauses]
            contract.clauses_json = json.dumps(final_clauses, ensure_ascii=False)
            if tpl is not None:
                tpl_clauses = _safe_json_loads(tpl.clauses_json, [])
                contract.clauses_modified = (
                    1 if clauses_differ_from_template(final_clauses, tpl_clauses) else 0
                )
            else:
                contract.clauses_modified = 1 if bool(final_clauses) else 0
        elif payload.template_id is not None and tpl is not None:
            cur_clauses = _safe_json_loads(contract.clauses_json, [])
            tpl_clauses = _safe_json_loads(tpl.clauses_json, [])
            contract.clauses_modified = (
                1 if clauses_differ_from_template(cur_clauses, tpl_clauses) else 0
            )

        if payload.items is not None:
            if (
                contract.contract_type != ContractType.FRAMEWORK.value
                and len(payload.items) == 0
            ):
                raise ValidationError("现货或月结合同至少需要一条商品明细")
            now = _now_naive()
            db.session.execute(
                update(ContractItem)
                .where(
                    ContractItem.contract_id == contract.id,
                    ContractItem.deleted_at == DELETED_AT_ZERO,
                )
                .values(deleted_at=now)
            )
            built_items = self._build_contract_items(items_in=payload.items)
            for item_data in built_items:
                db.session.add(ContractItem(contract_id=contract.id, **item_data))
            total_qty, total_amount, total_amount_cn = compute_contract_totals(built_items)
            contract.total_qty = total_qty
            contract.total_amount = total_amount
            contract.total_amount_cn = total_amount_cn

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="update",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "total_amount": str(contract.total_amount),
                "clauses_modified": int(contract.clauses_modified),
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def duplicate_contract(
        self,
        *,
        contract_id: int,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        src = self._get_contract_locked(contract_id)
        self._assert_contract_access(src, ctx, "view")
        self._assert_direction_perm(ctx, src.direction, "write")

        src_items = list(
            db.session.scalars(
                select(ContractItem)
                .where(
                    ContractItem.contract_id == src.id,
                    ContractItem.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(ContractItem.sort_order.asc(), ContractItem.id.asc())
            ).all()
        )
        prefix = (
            DocPrefix.SALES_CONTRACT.value
            if src.direction == ContractDirection.SALES.value
            else DocPrefix.PURCHASE_CONTRACT.value
        )
        cloned = Contract(
            contract_no=next_doc_no(prefix=prefix),
            direction=src.direction,
            contract_type=src.contract_type,
            title=src.title,
            template_id=src.template_id,
            status=ContractStatus.DRAFT.value,
            customer_id=src.customer_id,
            supplier_id=src.supplier_id,
            contact_id=src.contact_id,
            shop_id=src.shop_id,
            entity_id=src.entity_id,
            employee_id=ctx.employee_id if ctx.employee_id is not None else src.employee_id,
            sign_date=today_business(),
            valid_until=src.valid_until,
            sign_place=src.sign_place,
            tax_mode=src.tax_mode,
            tax_rate=src.tax_rate,
            settlement_type=src.settlement_type,
            deposit_ratio=src.deposit_ratio,
            monthly_due_day=src.monthly_due_day,
            freight_payer=src.freight_payer,
            delivery_days=src.delivery_days,
            delivery_address=src.delivery_address,
            delivery_contact=src.delivery_contact,
            delivery_phone=src.delivery_phone,
            total_qty=src.total_qty,
            total_amount=src.total_amount,
            total_amount_cn=src.total_amount_cn,
            party_a_snapshot_json=src.party_a_snapshot_json,
            party_b_snapshot_json=src.party_b_snapshot_json,
            clauses_json=src.clauses_json,
            clauses_modified=src.clauses_modified,
            approval_required_reasons="",
            remark=src.remark,
            created_by=ctx.employee_id,
            created_user_id=ctx.user_id,
        )
        db.session.add(cloned)
        db.session.flush()
        for it in src_items:
            db.session.add(
                ContractItem(
                    contract_id=cloned.id,
                    sort_order=it.sort_order,
                    sku_id=it.sku_id,
                    product_name=it.product_name,
                    spec_text=it.spec_text,
                    package_size=it.package_size,
                    unit=it.unit,
                    quantity=it.quantity,
                    unit_price=it.unit_price,
                    line_amount=it.line_amount,
                    quality_standard=it.quality_standard,
                    item_remark=it.item_remark,
                )
            )
        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="duplicate",
            biz_id=cloned.id,
            detail={
                "source_contract_id": src.id,
                "source_contract_no": src.contract_no,
                "contract_no": cloned.contract_no,
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=cloned.id, ctx=ctx)

    @transactional
    def submit_contract(
        self,
        *,
        contract_id: int,
        payload: ContractSubmitSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "write")
        if contract.status != ContractStatus.DRAFT.value:
            raise BusinessError("仅草稿状态的合同可以提交")

        item_count = int(
            db.session.scalar(
                select(func.count(ContractItem.id)).where(
                    ContractItem.contract_id == contract.id,
                    ContractItem.deleted_at == DELETED_AT_ZERO,
                )
            )
            or 0
        )
        if contract.contract_type != ContractType.FRAMEWORK.value and item_count == 0:
            raise BusinessError("合同缺少标的明细，无法提交")

        customer_credit_limit: Decimal | None = None
        customer_unpaid: Decimal | None = None
        if (
            contract.direction == ContractDirection.SALES.value
            and contract.settlement_type == ContractSettlementType.MONTHLY.value
            and contract.customer_id is not None
        ):
            cust = db.session.scalars(
                select(Customer).where(
                    Customer.id == contract.customer_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if cust is not None:
                from app.services.customer_service import CustomerService

                credit = CustomerService.compute_credit_summaries(customers=[cust]).get(cust.id)
                if credit is not None:
                    customer_credit_limit = Decimal(credit["credit_limit"])
                    customer_unpaid = Decimal(credit["unpaid_amount"])

        threshold = current_app.config.get("CONTRACT_APPROVAL_THRESHOLD", Decimal("50000.00"))
        reasons = evaluate_approval_reasons(
            direction=contract.direction,
            settlement_type=contract.settlement_type,
            total_amount=Decimal(contract.total_amount),
            clauses_modified=bool(contract.clauses_modified),
            approval_threshold=threshold,
            customer_credit_limit=customer_credit_limit,
            customer_unpaid=customer_unpaid,
        )

        now = _now_naive()
        contract.submitted_by = ctx.employee_id
        contract.submitted_user_id = ctx.user_id
        contract.submitted_at = now
        if payload.remark:
            contract.remark = (
                f"{contract.remark}；{payload.remark}".strip("；")[:500]
                if contract.remark
                else payload.remark[:500]
            )

        if reasons:
            self._transition_status(contract, ContractStatus.PENDING_REVIEW)
            contract.approval_required_reasons = "；".join(reasons)[:500]
            contract.review_remark = ""
        else:
            self._transition_status(contract, ContractStatus.APPROVED)
            contract.approval_required_reasons = ""
            contract.reviewed_by = None
            contract.reviewed_at = now
            contract.review_remark = "标准条款免审自动定稿"

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="submit",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "new_status": contract.status,
                "approval_reasons": reasons,
                "total_amount": str(contract.total_amount),
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def approve_contract(
        self,
        *,
        contract_id: int,
        payload: ContractApproveSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "approve")
        if contract.status != ContractStatus.PENDING_REVIEW.value:
            raise BusinessError("仅待审核（PENDING_REVIEW）状态的合同可以审批通过")

        same_maker = self._is_same_maker(contract, ctx)
        if same_maker and not ctx.is_super_admin:
            raise PermissionDeniedError("合同审核人与制单人/提交人不能为同一人（禁止自审）")

        now = _now_naive()
        self._transition_status(contract, ContractStatus.APPROVED)
        contract.reviewed_by = ctx.employee_id
        contract.reviewed_at = now
        contract.review_remark = (payload.remark or "").strip()[:500]

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="approve",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "review_remark": contract.review_remark,
                "self_approve_override": bool(same_maker and ctx.is_super_admin),
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def reject_contract(
        self,
        *,
        contract_id: int,
        payload: ContractRejectSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "approve")
        if contract.status != ContractStatus.PENDING_REVIEW.value:
            raise BusinessError("仅待审核（PENDING_REVIEW）状态的合同可以驳回")

        now = _now_naive()
        self._transition_status(contract, ContractStatus.DRAFT)
        contract.reviewed_by = ctx.employee_id
        contract.reviewed_at = now
        contract.review_remark = payload.remark.strip()[:500]

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="reject",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "review_remark": contract.review_remark,
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def mark_sent(
        self,
        *,
        contract_id: int,
        payload: ContractMarkSentSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "write")
        self._transition_status(contract, ContractStatus.SENT)
        contract.sent_at = _now_naive()
        if payload.remark:
            contract.remark = (
                f"{contract.remark}；{payload.remark}".strip("；")[:500]
                if contract.remark
                else payload.remark[:500]
            )
        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="mark_sent",
            biz_id=contract.id,
            detail={"contract_no": contract.contract_no, "direction": contract.direction},
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    def _apply_mark_signed_effects(
        self,
        *,
        contract: Contract,
        sign_date_override=None,
    ) -> None:
        self._transition_status(contract, ContractStatus.SIGNED)
        contract.signed_at = _now_naive()
        if sign_date_override is not None:
            contract.sign_date = sign_date_override
        if (
            contract.direction == ContractDirection.SALES.value
            and contract.customer_id is not None
        ):
            cust = db.session.scalars(
                select(Customer).where(
                    Customer.id == contract.customer_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if cust is not None:
                from app.services.customer_service import CustomerService

                CustomerService.advance_follow_stage_on_business_event(
                    customer=cust,
                    target_stage=CustomerFollowStage.NEGOTIATING,
                )

    @transactional
    def mark_signed(
        self,
        *,
        contract_id: int,
        payload: ContractMarkSignedSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "write")
        self._apply_mark_signed_effects(
            contract=contract,
            sign_date_override=payload.sign_date,
        )
        if payload.remark:
            contract.remark = (
                f"{contract.remark}；{payload.remark}".strip("；")[:500]
                if contract.remark
                else payload.remark[:500]
            )
        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="mark_signed",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "sign_date": contract.sign_date.isoformat() if contract.sign_date else None,
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @transactional
    def complete_contract(
        self,
        *,
        contract_id: int,
        payload: ContractCompleteSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        if not (
            self._has_direction_perm(ctx, contract.direction, "write")
            or self._has_direction_perm(ctx, contract.direction, "approve")
        ):
            self._assert_direction_perm(ctx, contract.direction, "write")
        if contract.direction == ContractDirection.SALES.value:
            AuthService.assert_record_in_scope(
                ctx=ctx,
                employee_id=contract.employee_id,
                shop_id=contract.shop_id,
            )

        self._transition_status(contract, ContractStatus.COMPLETED)
        contract.completed_at = _now_naive()
        if payload.remark:
            contract.remark = (
                f"{contract.remark}；{payload.remark}".strip("；")[:500]
                if contract.remark
                else payload.remark[:500]
            )
        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="complete",
            biz_id=contract.id,
            detail={"contract_no": contract.contract_no, "direction": contract.direction},
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    def _count_active_linked_docs(self, contract: Contract) -> int:
        if contract.direction == ContractDirection.SALES.value:
            return int(
                db.session.scalar(
                    select(func.count(OrderInfo.id)).where(
                        OrderInfo.contract_id == contract.id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                        OrderInfo.order_status != OrderStatus.CANCELLED.value,
                    )
                )
                or 0
            )
        return int(
            db.session.scalar(
                select(func.count(PurchaseOrder.id)).where(
                    PurchaseOrder.contract_id == contract.id,
                    PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                    PurchaseOrder.status != PurchaseStatus.CANCELLED.value,
                )
            )
            or 0
        )

    @transactional
    def void_contract(
        self,
        *,
        contract_id: int,
        payload: ContractVoidSchema,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        if contract.status == ContractStatus.DRAFT.value:
            if not (
                self._has_direction_perm(ctx, contract.direction, "write")
                or self._has_direction_perm(ctx, contract.direction, "approve")
            ):
                self._assert_direction_perm(ctx, contract.direction, "write")
            if contract.direction == ContractDirection.SALES.value:
                AuthService.assert_record_in_scope(
                    ctx=ctx,
                    employee_id=contract.employee_id,
                    shop_id=contract.shop_id,
                )
        else:
            self._assert_contract_access(contract, ctx, "approve")

        if contract.status in {
            ContractStatus.EXECUTING.value,
            ContractStatus.COMPLETED.value,
        }:
            raise BusinessError("执行中或已履约完成的合同不允许作废")

        active_linked = self._count_active_linked_docs(contract)
        if active_linked > 0:
            raise BusinessError(
                f"该合同已关联 {active_linked} 笔有效下游订单，不允许作废"
            )

        self._transition_status(contract, ContractStatus.VOIDED)
        contract.void_reason = payload.reason.strip()[:500]
        contract.voided_at = _now_naive()

        AuthService.record_audit(
            operator_id=ctx.employee_id,
            module="contract",
            action="void",
            biz_id=contract.id,
            detail={
                "contract_no": contract.contract_no,
                "direction": contract.direction,
                "void_reason": contract.void_reason,
            },
        )
        db.session.commit()
        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    @staticmethod
    def _upload_root() -> Path:
        raw_dir = str(current_app.config.get("CONTRACT_UPLOAD_DIR") or "").strip()
        if not raw_dir:
            raise BusinessError("未配置合同扫描件存储目录 CONTRACT_UPLOAD_DIR")
        return Path(raw_dir).resolve()

    @transactional
    def upload_signed_file(
        self,
        *,
        contract_id: int,
        filename: str,
        file_bytes: bytes,
        mark_signed: bool = False,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = self._get_contract_locked(contract_id)
        self._assert_contract_access(contract, ctx, "write")
        if contract.status not in _SIGNED_FILE_ALLOWED_STATUSES:
            raise BusinessError("仅已定稿及之后状态的合同允许上传双签扫描件")

        max_mb = max(int(current_app.config.get("CONTRACT_MAX_UPLOAD_MB", 10) or 10), 1)
        max_bytes = max_mb * 1024 * 1024
        try:
            safe_ext, mime = validate_signed_scan_bytes(filename, file_bytes, max_bytes)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        upload_root = self._upload_root()
        upload_root.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4().hex}{safe_ext}"
        dest_path = (upload_root / stored_name).resolve()
        if dest_path.parent != upload_root:
            raise BusinessError("文件路径校验失败")

        old_stored = (contract.signed_file_path or "").strip()
        dest_path.write_bytes(file_bytes)
        try:
            safe_display_name = Path(filename).name[:255]
            contract.signed_file_name = safe_display_name
            contract.signed_file_path = stored_name
            contract.signed_file_mime = mime
            contract.signed_file_size = len(file_bytes)

            if mark_signed and contract.status in {
                ContractStatus.APPROVED.value,
                ContractStatus.SENT.value,
            }:
                self._apply_mark_signed_effects(contract=contract)

            AuthService.record_audit(
                operator_id=ctx.employee_id,
                module="contract",
                action="upload_signed_file",
                biz_id=contract.id,
                detail={
                    "contract_no": contract.contract_no,
                    "direction": contract.direction,
                    "file_name": safe_display_name,
                    "mime": mime,
                    "size": len(file_bytes),
                    "mark_signed": bool(mark_signed),
                    "status": contract.status,
                },
            )
            db.session.commit()
        except Exception:
            try:
                dest_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Failed to cleanup contract upload file %s", dest_path)
            raise

        if old_stored and old_stored != stored_name:
            old_path = (upload_root / Path(old_stored).name).resolve()
            if old_path.parent == upload_root:
                try:
                    old_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Failed to remove replaced contract scan %s", old_path)

        return self.get_contract_detail(contract_id=contract.id, ctx=ctx)

    def get_signed_file(
        self,
        *,
        contract_id: int,
        ctx: RequestContext,
    ) -> tuple[Path, str, str]:
        contract = db.session.scalars(
            select(Contract).where(
                Contract.id == contract_id,
                Contract.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if contract is None:
            raise NotFoundError("合同不存在")
        self._assert_contract_access(contract, ctx, "view")

        stored = (contract.signed_file_path or "").strip()
        if not stored:
            raise NotFoundError("该合同尚未上传签章扫描件")

        upload_root = self._upload_root()
        full_path = (upload_root / Path(stored).name).resolve()
        if full_path.parent != upload_root or not full_path.is_file():
            raise NotFoundError("签章扫描件文件不存在或已被移除")

        mime = (contract.signed_file_mime or "application/octet-stream").strip()
        download_name = (contract.signed_file_name or full_path.name).strip()
        return full_path, mime, download_name

    @classmethod
    def bind_sales_order_contract(
        cls,
        *,
        contract_id: int,
        customer_id: int,
        ctx: RequestContext | None,
    ) -> Contract:
        contract = cls._get_contract_locked(contract_id)
        if contract.direction != ContractDirection.SALES.value:
            raise BusinessError("销售订单只能关联销售合同")
        if ctx is not None:
            cls._assert_contract_access(contract, ctx, "view")
        if contract.customer_id is None or int(contract.customer_id) != int(customer_id):
            raise BusinessError("关联销售合同的客户与当前订单客户不一致")
        if contract.status not in _LINKABLE_CONTRACT_STATUSES:
            raise BusinessError(
                f"销售合同当前状态为 {contract.status}，仅已定稿/已发送/已双签/执行中的合同可关联销售订单"
            )
        if contract.status in {
            ContractStatus.APPROVED.value,
            ContractStatus.SENT.value,
            ContractStatus.SIGNED.value,
        }:
            cls._transition_status(contract, ContractStatus.EXECUTING)
        return contract

    @classmethod
    def bind_purchase_order_contract(
        cls,
        *,
        contract_id: int,
        supplier_id: int,
    ) -> Contract:
        contract = cls._get_contract_locked(contract_id)
        if contract.direction != ContractDirection.PURCHASE.value:
            raise BusinessError("采购单只能关联采购合同")
        if contract.supplier_id is None or int(contract.supplier_id) != int(supplier_id):
            raise BusinessError("关联采购合同的供应商与当前采购单供应商不一致")
        if contract.status not in _LINKABLE_CONTRACT_STATUSES:
            raise BusinessError(
                f"采购合同当前状态为 {contract.status}，仅已定稿/已发送/已双签/执行中的合同可关联采购单"
            )
        if contract.status in {
            ContractStatus.APPROVED.value,
            ContractStatus.SENT.value,
            ContractStatus.SIGNED.value,
        }:
            cls._transition_status(contract, ContractStatus.EXECUTING)
        return contract

    def _enrich_contracts_summary(
        self,
        *,
        rows: list[Contract],
    ) -> list[dict[str, Any]]:
        if not rows:
            return []

        customer_ids = {int(r.customer_id) for r in rows if r.customer_id is not None}
        supplier_ids = {
            int(r.supplier_id)
            for r in rows
            if r.direction == ContractDirection.PURCHASE.value and r.supplier_id is not None
        }
        shop_ids = {int(r.shop_id) for r in rows if r.shop_id is not None}
        entity_ids = {int(r.entity_id) for r in rows if r.entity_id is not None}
        emp_ids = {
            int(eid)
            for r in rows
            for eid in (r.employee_id, r.created_by, r.submitted_by, r.reviewed_by)
            if eid is not None
        }
        tpl_ids = {int(r.template_id) for r in rows if r.template_id is not None}

        cust_map = (
            {
                int(cid): str(name or "")
                for cid, name in db.session.execute(
                    select(Customer.id, Customer.customer_name).where(Customer.id.in_(customer_ids))
                ).all()
            }
            if customer_ids
            else {}
        )
        sup_map = (
            {
                int(sid): str(name or "")
                for sid, name in db.session.execute(
                    select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(supplier_ids))
                ).all()
            }
            if supplier_ids
            else {}
        )
        shop_map = (
            {
                int(sid): str(name or "")
                for sid, name in db.session.execute(
                    select(Shop.id, Shop.shop_name).where(Shop.id.in_(shop_ids))
                ).all()
            }
            if shop_ids
            else {}
        )
        entity_map = (
            {
                int(eid): str(name or "")
                for eid, name in db.session.execute(
                    select(LegalEntity.id, LegalEntity.entity_name).where(
                        LegalEntity.id.in_(entity_ids)
                    )
                ).all()
            }
            if entity_ids
            else {}
        )
        emp_map = (
            {
                int(eid): str(name or "")
                for eid, name in db.session.execute(
                    select(Employee.id, Employee.name).where(Employee.id.in_(emp_ids))
                ).all()
            }
            if emp_ids
            else {}
        )
        tpl_map = (
            {
                int(tid): str(name or "")
                for tid, name in db.session.execute(
                    select(ContractTemplate.id, ContractTemplate.template_name).where(
                        ContractTemplate.id.in_(tpl_ids)
                    )
                ).all()
            }
            if tpl_ids
            else {}
        )

        sales_ids = [r.id for r in rows if r.direction == ContractDirection.SALES.value]
        purchase_ids = [r.id for r in rows if r.direction == ContractDirection.PURCHASE.value]

        executed_map: dict[int, Decimal] = {}
        linked_cnt_map: dict[int, int] = {}
        if sales_ids:
            for cid, cnt, amt in db.session.execute(
                select(
                    OrderInfo.contract_id,
                    func.count(OrderInfo.id),
                    func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")),
                )
                .where(
                    OrderInfo.contract_id.in_(sales_ids),
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.is_exclude_stat == 0,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                )
                .group_by(OrderInfo.contract_id)
            ).all():
                if cid is not None:
                    linked_cnt_map[int(cid)] = int(cnt or 0)
                    executed_map[int(cid)] = Decimal(amt or Decimal("0.00")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
        if purchase_ids:
            for cid, cnt, amt in db.session.execute(
                select(
                    PurchaseOrder.contract_id,
                    func.count(PurchaseOrder.id),
                    func.coalesce(func.sum(PurchaseOrder.total_amount), Decimal("0.00")),
                )
                .where(
                    PurchaseOrder.contract_id.in_(purchase_ids),
                    PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                    PurchaseOrder.status != PurchaseStatus.CANCELLED.value,
                )
                .group_by(PurchaseOrder.contract_id)
            ).all():
                if cid is not None:
                    linked_cnt_map[int(cid)] = int(cnt or 0)
                    executed_map[int(cid)] = Decimal(amt or Decimal("0.00")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )

        result: list[dict[str, Any]] = []
        for r in rows:
            is_sales = r.direction == ContractDirection.SALES.value
            d = r.to_dict(
                exclude={
                    "party_a_snapshot_json",
                    "party_b_snapshot_json",
                    "clauses_json",
                    "signed_file_path",
                }
            )
            d["customer_name"] = (
                cust_map.get(int(r.customer_id), "") if (is_sales and r.customer_id is not None) else ""
            )
            d["supplier_id"] = None if is_sales else r.supplier_id
            d["supplier_name"] = (
                sup_map.get(int(r.supplier_id), "") if (not is_sales and r.supplier_id is not None) else ""
            )
            d["source_purchase_id"] = None if is_sales else r.source_purchase_id
            d["counterparty_name"] = d["customer_name"] if is_sales else d["supplier_name"]
            d["shop_name"] = shop_map.get(int(r.shop_id), "") if r.shop_id is not None else ""
            d["entity_name"] = entity_map.get(int(r.entity_id), "") if r.entity_id is not None else ""
            d["employee_name"] = emp_map.get(int(r.employee_id), "") if r.employee_id is not None else ""
            d["created_by_name"] = emp_map.get(int(r.created_by), "") if r.created_by is not None else ""
            d["submitted_by_name"] = emp_map.get(int(r.submitted_by), "") if r.submitted_by is not None else ""
            d["reviewed_by_name"] = emp_map.get(int(r.reviewed_by), "") if r.reviewed_by is not None else ""
            d["template_name"] = tpl_map.get(int(r.template_id), "") if r.template_id is not None else ""
            d["has_signed_file"] = bool((r.signed_file_path or "").strip())
            exec_amt = executed_map.get(r.id, Decimal("0.00"))
            total_amt = Decimal(r.total_amount or Decimal("0.00"))
            d["executed_amount"] = exec_amt
            d["linked_order_count"] = linked_cnt_map.get(r.id, 0)
            d["execution_rate"] = (
                ((exec_amt / total_amt) * Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if total_amt > Decimal("0.00")
                else Decimal("0.00")
            )
            result.append(d)
        return result

    def list_contracts(
        self,
        *,
        query: ContractQuerySchema,
        ctx: RequestContext,
    ) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
        if query.direction is not None:
            self._assert_direction_perm(ctx, query.direction.value, "view")
            allowed_dirs = [query.direction.value]
        else:
            allowed_dirs = [
                d
                for d in (
                    ContractDirection.SALES.value,
                    ContractDirection.PURCHASE.value,
                )
                if self._has_direction_perm(ctx, d, "view")
            ]
            if not allowed_dirs:
                raise PermissionDeniedError("当前角色无权查看合同列表")

        if query.supplier_id is not None and ContractDirection.PURCHASE.value not in allowed_dirs:
            raise PermissionDeniedError("当前角色无权按供应商筛选采购合同")

        contracts_without_status_filter = select(Contract).where(
            Contract.deleted_at == DELETED_AT_ZERO,
            Contract.direction.in_(allowed_dirs),
        )

        if (
            ContractDirection.SALES.value in allowed_dirs
            and not ctx.is_super_admin
            and ctx.data_scope != DataScope.COMPANY.value
        ):
            if ctx.data_scope == DataScope.SHOP.value:
                sales_scope = (
                    Contract.shop_id.in_(ctx.shop_ids) if ctx.shop_ids else false()
                )
            elif ctx.data_scope == DataScope.SELF.value:
                sales_scope = (
                    Contract.employee_id == ctx.employee_id
                    if ctx.employee_id is not None
                    else false()
                )
            else:
                sales_scope = false()

            if allowed_dirs == [ContractDirection.SALES.value]:
                contracts_without_status_filter = contracts_without_status_filter.where(
                    sales_scope
                )
            else:
                contracts_without_status_filter = contracts_without_status_filter.where(
                    (Contract.direction == ContractDirection.PURCHASE.value)
                    | ((Contract.direction == ContractDirection.SALES.value) & sales_scope)
                )

        if query.contract_type is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.contract_type == query.contract_type.value
            )
        if query.customer_id is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.customer_id == query.customer_id
            )
        if query.supplier_id is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.supplier_id == query.supplier_id
            )
        if query.shop_id is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.shop_id == query.shop_id
            )
        if query.employee_id is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.employee_id == query.employee_id
            )
        if query.start_date is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date is not None:
            contracts_without_status_filter = contracts_without_status_filter.where(
                Contract.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.keyword:
            like = escape_like(query.keyword)
            kw_clauses = [
                Contract.contract_no.ilike(like, escape="\\"),
                Contract.title.ilike(like, escape="\\"),
                Contract.remark.ilike(like, escape="\\"),
            ]
            if ContractDirection.SALES.value in allowed_dirs:
                cust_sq = select(Customer.id).where(
                    Customer.deleted_at == DELETED_AT_ZERO,
                    Customer.customer_name.ilike(like, escape="\\"),
                )
                kw_clauses.append(Contract.customer_id.in_(cust_sq))
            if ContractDirection.PURCHASE.value in allowed_dirs:
                sup_sq = select(Supplier.id).where(
                    Supplier.deleted_at == DELETED_AT_ZERO,
                    Supplier.supplier_name.ilike(like, escape="\\"),
                )
                kw_clauses.append(Contract.supplier_id.in_(sup_sq))
            from sqlalchemy import or_

            contracts_without_status_filter = contracts_without_status_filter.where(
                or_(*kw_clauses)
            )

        summary_subquery = contracts_without_status_filter.subquery()
        kpi_total = int(db.session.scalar(select(func.count(summary_subquery.c.id))) or 0)
        kpi_draft = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status == ContractStatus.DRAFT.value
                )
            )
            or 0
        )
        kpi_pending_review = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status == ContractStatus.PENDING_REVIEW.value
                )
            )
            or 0
        )
        kpi_awaiting_sign = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status.in_(
                        (ContractStatus.APPROVED.value, ContractStatus.SENT.value)
                    )
                )
            )
            or 0
        )
        kpi_signed = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status == ContractStatus.SIGNED.value
                )
            )
            or 0
        )
        kpi_executing = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status == ContractStatus.EXECUTING.value
                )
            )
            or 0
        )
        kpi_completed = int(
            db.session.scalar(
                select(func.count(summary_subquery.c.id)).where(
                    summary_subquery.c.status == ContractStatus.COMPLETED.value
                )
            )
            or 0
        )
        kpi_total_amount = Decimal(
            db.session.scalar(
                select(
                    func.coalesce(func.sum(summary_subquery.c.total_amount), Decimal("0.00"))
                ).where(
                    summary_subquery.c.status.notin_(
                        (ContractStatus.VOIDED.value, ContractStatus.EXPIRED.value)
                    )
                )
            )
            or Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        summary = {
            "total": kpi_total,
            "draft": kpi_draft,
            "pending_review": kpi_pending_review,
            "awaiting_sign": kpi_awaiting_sign,
            "signed": kpi_signed,
            "executing": kpi_executing,
            "completed": kpi_completed,
            "total_amount": str(kpi_total_amount),
        }

        stmt = contracts_without_status_filter
        if query.status is not None:
            stmt = stmt.where(Contract.status == query.status.value)

        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(Contract.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_contracts_summary(rows=rows), total, summary

    def get_contract_detail(
        self,
        *,
        contract_id: int,
        ctx: RequestContext,
    ) -> dict[str, Any]:
        contract = db.session.scalars(
            select(Contract).where(
                Contract.id == contract_id,
                Contract.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if contract is None:
            raise NotFoundError("合同不存在")
        self._assert_contract_access(contract, ctx, "view")

        data = self._enrich_contracts_summary(rows=[contract])[0]
        data["party_a"] = _safe_json_loads(contract.party_a_snapshot_json, {})
        data["party_b"] = _safe_json_loads(contract.party_b_snapshot_json, {})
        data["clauses"] = _safe_json_loads(contract.clauses_json, [])

        items = list(
            db.session.scalars(
                select(ContractItem)
                .where(
                    ContractItem.contract_id == contract.id,
                    ContractItem.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(ContractItem.sort_order.asc(), ContractItem.id.asc())
            ).all()
        )
        sku_ids = {int(i.sku_id) for i in items if i.sku_id is not None}
        sku_code_map: dict[int, str] = {}
        if sku_ids:
            sku_code_map = {
                int(sid): str(code or "")
                for sid, code in db.session.execute(
                    select(ProductSku.id, ProductSku.sku_code).where(
                        ProductSku.id.in_(sku_ids)
                    )
                ).all()
            }
        enriched_items = []
        for it in items:
            it_d = it.to_dict()
            it_d["sku_code"] = (
                sku_code_map.get(int(it.sku_id), "") if it.sku_id is not None else ""
            )
            enriched_items.append(it_d)
        data["items"] = enriched_items

        source_order_no = ""
        source_purchase_no = ""
        linked_orders: list[dict[str, Any]] = []
        linked_pos: list[dict[str, Any]] = []

        if contract.direction == ContractDirection.SALES.value:
            if contract.source_order_id is not None:
                source_order_no = str(
                    db.session.scalar(
                        select(OrderInfo.order_no).where(
                            OrderInfo.id == contract.source_order_id
                        )
                    )
                    or ""
                )
            orders = list(
                db.session.scalars(
                    select(OrderInfo)
                    .where(
                        OrderInfo.contract_id == contract.id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                    .order_by(OrderInfo.id.desc())
                ).all()
            )
            linked_orders = [
                {
                    "id": o.id,
                    "order_no": o.order_no,
                    "order_status": o.order_status,
                    "pay_amount": o.pay_amount,
                    "pay_status": o.pay_status,
                    "settlement_type": o.settlement_type,
                    "created_at": o.created_at,
                }
                for o in orders
            ]
        else:
            if contract.source_purchase_id is not None:
                source_purchase_no = str(
                    db.session.scalar(
                        select(PurchaseOrder.purchase_no).where(
                            PurchaseOrder.id == contract.source_purchase_id
                        )
                    )
                    or ""
                )
            pos = list(
                db.session.scalars(
                    select(PurchaseOrder)
                    .where(
                        PurchaseOrder.contract_id == contract.id,
                        PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                    )
                    .order_by(PurchaseOrder.id.desc())
                ).all()
            )
            linked_pos = [
                {
                    "id": p.id,
                    "purchase_no": p.purchase_no,
                    "status": p.status,
                    "total_amount": p.total_amount,
                    "shipping_fee": p.shipping_fee,
                    "warehouse_id": p.warehouse_id,
                    "expect_arrive_date": p.expect_arrive_date,
                    "created_at": p.created_at,
                }
                for p in pos
            ]

        data["source_order_no"] = source_order_no
        data["source_purchase_no"] = source_purchase_no
        data["orders"] = linked_orders
        data["purchase_orders"] = linked_pos

        has_write = self._has_direction_perm(ctx, contract.direction, "write")
        has_approve = self._has_direction_perm(ctx, contract.direction, "approve")
        same_maker = self._is_same_maker(contract, ctx)

        data["can_edit"] = bool(
            contract.status == ContractStatus.DRAFT.value and has_write
        )
        data["can_approve"] = bool(
            contract.status == ContractStatus.PENDING_REVIEW.value
            and has_approve
            and (ctx.is_super_admin or not same_maker)
        )
        return data
