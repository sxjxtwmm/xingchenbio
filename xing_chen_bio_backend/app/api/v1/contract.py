from __future__ import annotations

import math

from flask import Blueprint, g, request, send_file

from app.core.context import get_context
from app.core.decorators import (
    require_auth,
    validate_body,
    validate_query,
)
from app.core.exceptions import ValidationError
from app.core.response import ok
from app.schemas.contract import (
    ContractApproveSchema,
    ContractCompleteSchema,
    ContractCreateSchema,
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
)
from app.services.contract_service import ContractService

bp = Blueprint("contract", __name__, url_prefix="/contracts")
_service = ContractService()


@bp.get("/templates")
@require_auth
@validate_query(ContractTemplateQuerySchema)
def list_contract_templates():
    data = _service.list_templates(query=g.query, ctx=get_context())
    return ok(data)


@bp.post("/templates")
@require_auth
@validate_body(ContractTemplateCreateSchema)
def create_contract_template():
    data = _service.create_template(payload=g.body, ctx=get_context())
    return ok(data, status_code=201, message="合同模板已创建")


@bp.put("/templates/<int:template_id>")
@require_auth
@validate_body(ContractTemplateUpdateSchema)
def update_contract_template(template_id: int):
    data = _service.update_template(
        template_id=template_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同模板已更新")


@bp.get("")
@require_auth
@validate_query(ContractQuerySchema)
def list_contracts():
    query: ContractQuerySchema = g.query
    items, total, summary = _service.list_contracts(query=query, ctx=get_context())
    return ok(
        {
            "items": items,
            "summary": summary,
            "pagination": {
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
                "total_pages": math.ceil(total / query.page_size) if query.page_size else 0,
            },
        }
    )


@bp.post("")
@require_auth
@validate_body(ContractCreateSchema)
def create_contract():
    data = _service.create_contract(payload=g.body, ctx=get_context())
    return ok(data, status_code=201, message="合同草稿已创建")


@bp.get("/<int:contract_id>")
@require_auth
def get_contract(contract_id: int):
    return ok(_service.get_contract_detail(contract_id=contract_id, ctx=get_context()))


@bp.put("/<int:contract_id>")
@require_auth
@validate_body(ContractUpdateSchema)
def update_contract(contract_id: int):
    data = _service.update_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同草稿已更新")


@bp.post("/<int:contract_id>/duplicate")
@require_auth
def duplicate_contract(contract_id: int):
    data = _service.duplicate_contract(contract_id=contract_id, ctx=get_context())
    return ok(data, status_code=201, message="已复制为新合同草稿")


@bp.post("/<int:contract_id>/submit")
@require_auth
@validate_body(ContractSubmitSchema)
def submit_contract(contract_id: int):
    data = _service.submit_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    msg = (
        "合同已提交审核，待主管复核"
        if data.get("status") == "PENDING_REVIEW"
        else "合同已定稿生效"
    )
    return ok(data, message=msg)


@bp.post("/<int:contract_id>/approve")
@require_auth
@validate_body(ContractApproveSchema)
def approve_contract(contract_id: int):
    data = _service.approve_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同审核通过并定稿")


@bp.post("/<int:contract_id>/reject")
@require_auth
@validate_body(ContractRejectSchema)
def reject_contract(contract_id: int):
    data = _service.reject_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同已驳回至草稿")


@bp.post("/<int:contract_id>/mark-sent")
@require_auth
@validate_body(ContractMarkSentSchema)
def mark_contract_sent(contract_id: int):
    data = _service.mark_sent(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="已标记发送对方")


@bp.post("/<int:contract_id>/mark-signed")
@require_auth
@validate_body(ContractMarkSignedSchema)
def mark_contract_signed(contract_id: int):
    data = _service.mark_signed(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="已标记双签生效")


@bp.post("/<int:contract_id>/complete")
@require_auth
@validate_body(ContractCompleteSchema)
def complete_contract(contract_id: int):
    data = _service.complete_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同已标记履约完成")


@bp.post("/<int:contract_id>/void")
@require_auth
@validate_body(ContractVoidSchema)
def void_contract(contract_id: int):
    data = _service.void_contract(
        contract_id=contract_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="合同已作废")


@bp.post("/<int:contract_id>/signed-file")
@require_auth
def upload_contract_signed_file(contract_id: int):
    uploaded = request.files.get("file")
    if uploaded is None or not (uploaded.filename or "").strip():
        raise ValidationError("请选择要上传的合同签章扫描件（file）")
    raw_bytes = uploaded.read()
    raw_flag = (
        request.form.get("mark_signed")
        or request.args.get("mark_signed")
        or ""
    ).strip().lower()
    mark_signed = raw_flag in {"1", "true", "yes", "on"}
    data = _service.upload_signed_file(
        contract_id=contract_id,
        filename=uploaded.filename or "",
        file_bytes=raw_bytes,
        mark_signed=mark_signed,
        ctx=get_context(),
    )
    return ok(data, message="签章扫描件已归档")


@bp.get("/<int:contract_id>/signed-file")
@require_auth
def download_contract_signed_file(contract_id: int):
    full_path, mime, download_name = _service.get_signed_file(
        contract_id=contract_id, ctx=get_context()
    )
    as_attachment = (request.args.get("download") or "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    return send_file(
        full_path,
        mimetype=mime,
        as_attachment=as_attachment,
        download_name=download_name,
    )
