"""Unified application exception hierarchy and Flask error handlers."""

from __future__ import annotations

import logging
from typing import Any

from flask import Flask
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import DataError, IntegrityError
from werkzeug.exceptions import HTTPException

from app.core.response import fail
from app.extensions import db

logger = logging.getLogger(__name__)


def _safe_rollback() -> None:
    """Ensure uncommitted dirty state and row locks are rolled back on any request error."""
    try:
        db.session.rollback()
    except Exception:
        logger.debug("Session rollback skipped or failed during error handling", exc_info=True)


class AppError(Exception):
    """Base application exception."""

    code: int = 40000
    http_status: int = 400
    message: str = "请求处理失败"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: int | None = None,
        http_status: int | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.details = details


class BusinessError(AppError):
    """General business rule violation."""

    code = 40001
    http_status = 400


class ValidationError(AppError):
    """Request input validation failure."""

    code = 42200
    http_status = 422
    message = "参数校验失败"


class AuthError(AppError):
    """Authentication failure (invalid or missing credentials)."""

    code = 40100
    http_status = 401
    message = "未登录或登录凭证已失效"


class PermissionDeniedError(AppError):
    """Authorization failure."""

    code = 40300
    http_status = 403
    message = "无权限执行该操作"


class NotFoundError(AppError):
    """Requested resource does not exist."""

    code = 40400
    http_status = 404
    message = "请求的资源不存在"


class ConflictError(AppError):
    """Duplicate or conflicting state."""

    code = 40900
    http_status = 409
    message = "资源状态冲突或记录已存在"


class StockShortageError(BusinessError):
    """Insufficient available inventory for FEFO deduction."""

    code = 40910
    http_status = 409
    message = "可用批次库存不足"


def register_error_handlers(app: Flask) -> None:
    """Attach global error handlers to the Flask application."""

    @app.errorhandler(AppError)
    def handle_app_error(err: AppError):
        _safe_rollback()
        logger.warning("AppError[%s]: %s", err.code, err.message)
        return fail(
            message=err.message,
            code=err.code,
            status_code=err.http_status,
            details=err.details,
        )

    @app.errorhandler(PydanticValidationError)
    def handle_pydantic_error(err: PydanticValidationError):
        _safe_rollback()
        details = [
            {
                "loc": ".".join(str(part) for part in item.get("loc", ())),
                "msg": item.get("msg", ""),
                "type": item.get("type", ""),
            }
            for item in err.errors()
        ]
        logger.warning("ValidationError: %s", details)
        # 把首个字段级错误带进 message，前端 toast 能直接看到是哪个字段不合法
        first = details[0] if details else None
        message = "请求参数格式错误"
        if first:
            message = f"请求参数格式错误：{first['loc']} {first['msg']}"
        return fail(
            message=message,
            code=ValidationError.code,
            status_code=422,
            details=details,
        )

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(err: IntegrityError):
        _safe_rollback()
        logger.warning("IntegrityError: %s", err)
        return fail(
            message="数据唯一性冲突或关联约束校验失败，请勿重复提交",
            code=ConflictError.code,
            status_code=409,
        )

    @app.errorhandler(DataError)
    def handle_data_error(err: DataError):
        _safe_rollback()
        logger.warning("DataError: %s", err)
        return fail(
            message="字段数值溢出或数据格式超出范围，请核对输入",
            code=ValidationError.code,
            status_code=422,
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        _safe_rollback()
        status = err.code or 500
        return fail(
            message=err.description or err.name,
            code=status * 100,
            status_code=status,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(err: Exception):
        _safe_rollback()
        logger.exception("Unhandled exception: %s", err)
        return fail(
            message="服务器内部错误，请稍后重试",
            code=50000,
            status_code=500,
        )
