"""Centralized server-side idempotency token issuance & request deduplication service."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import hashlib
import hmac
import json
import re
import secrets
from typing import Any

from flask import current_app, has_app_context, has_request_context, request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import BusinessError, ConflictError
from app.extensions import db
from app.models.auth import IdempotencyRecord
from app.models.base import _now_naive

DEFAULT_AUTO_WINDOW_SECONDS = 30
_BIZ_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
# 与 issue_token 生成格式严格一致：srv-{slug}-{24位hex nonce}-{10位hex mac}
_SERVER_TOKEN_RE = re.compile(r"^srv-[a-z0-9_-]{1,14}-[0-9a-f]{24}-[0-9a-f]{10}$")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        # Canonicalize Decimal representation so "100.0" and "100.00" produce the same fingerprint
        normalized = obj.normalize()
        return format(normalized, "f")
    return str(obj)


class IdempotencyService:
    """Handles server-issued idempotency tokens, explicit keys, and automatic payload dedup."""

    @staticmethod
    def _signing_secret() -> bytes:
        if has_app_context():
            secret = (
                current_app.config.get("JWT_SECRET_KEY")
                or current_app.config.get("SECRET_KEY")
                or "xingchenbio-idempotency"
            )
            return str(secret).encode("utf-8")
        return b"xingchenbio-idempotency"

    @staticmethod
    def _auto_window_seconds() -> int:
        if has_app_context():
            raw = current_app.config.get("IDEMPOTENCY_AUTO_WINDOW_SECONDS")
            if raw is not None:
                return max(int(raw), 0)
        return DEFAULT_AUTO_WINDOW_SECONDS

    @staticmethod
    def _require_explicit_key() -> bool:
        if has_app_context():
            return bool(current_app.config.get("REQUIRE_IDEMPOTENCY_KEY", False))
        return False

    @classmethod
    def issue_token(
        cls,
        *,
        user_id: int | None = None,
        biz_type: str = "generic",
    ) -> dict[str, Any]:
        """Issue a server-signed idempotency key (<= 64 chars) for frontend write forms."""
        slug = _BIZ_SLUG_RE.sub("", (biz_type or "generic").strip().lower())[:14] or "generic"
        nonce = secrets.token_hex(12)  # 24 hex chars
        body = f"srv-{slug}-{nonce}"
        mac = hmac.new(
            cls._signing_secret(),
            f"{user_id or 0}:{body}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:10]
        token = f"{body}-{mac}"[:64]
        return {
            "idempotency_key": token,
            "biz_type": slug,
            "issued_at": _now_naive().isoformat(),
        }

    @classmethod
    def verify_server_token(
        cls,
        *,
        token: str,
        user_id: int | None,
    ) -> bool:
        """校验服务端签发令牌的 HMAC 是否与当前登录用户绑定。

        仅对符合服务端签发格式（srv-{slug}-{nonce}-{mac}）的令牌做校验；
        调用方自定义的普通幂等键（如 srv-p1-payment-replay-0001）不在校验范围。
        """
        key = (token or "").strip()
        if not _SERVER_TOKEN_RE.match(key):
            return True
        body, mac = key.rsplit("-", 1)
        expected = hmac.new(
            cls._signing_secret(),
            f"{user_id or 0}:{body}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:10]
        return hmac.compare_digest(mac, expected)

    @classmethod
    def resolve_explicit_key(cls, body_key: str | None) -> str:
        """Resolve explicit idempotency key from body or `X-Idempotency-Key` request header."""
        key = (body_key or "").strip()
        if not key and has_request_context():
            key = (request.headers.get("X-Idempotency-Key") or "").strip()
        if len(key) > 64:
            raise BusinessError("幂等键(idempotency_key)长度不能超过 64 位")
        if key and has_request_context():
            # 服务端签发令牌与用户绑定：防止他人拿到令牌后冒用重放/读取结果。
            try:
                from app.core.context import get_context

                current_user_id = get_context().user_id
            except Exception:  # pragma: no cover - 非标准请求环境不拦截
                current_user_id = None
            if not cls.verify_server_token(token=key, user_id=current_user_id):
                raise BusinessError(
                    "幂等令牌无效或不属于当前登录用户，请重新调用令牌接口获取"
                )
        return key

    @classmethod
    def build_auto_key(
        cls,
        *,
        biz_type: str,
        fingerprint_payload: Any,
    ) -> str:
        """Build a deterministic server-side dedup key from canonical request payload."""
        canonical = json.dumps(
            {"b": biz_type, "p": fingerprint_payload},
            sort_keys=True,
            separators=(",", ":"),
            default=_json_default,
            ensure_ascii=False,
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:48]
        return f"auto:{digest}"

    @classmethod
    def check_key(
        cls,
        *,
        biz_type: str,
        explicit_key: str,
        fingerprint_payload: Any | None = None,
        conflict_label: str = "当前操作",
    ) -> tuple[str, int | None, bool]:
        """Inspect idempotency state BEFORE executing a write.

        Returns `(effective_key, existing_biz_id, is_explicit)`:
        - If `explicit_key` is provided: looks up permanent `IdempotencyRecord` and returns `existing_biz_id`.
        - If `explicit_key` is omitted:
          - In strict mode (`REQUIRE_IDEMPOTENCY_KEY=True`): raises `BusinessError`.
          - Otherwise: computes server-side payload fingerprint (`auto:...`) and raises `ConflictError`
            if an identical submission already succeeded within `IDEMPOTENCY_AUTO_WINDOW_SECONDS`.
        """
        key = (explicit_key or "").strip()
        if key:
            existing_raw = db.session.scalar(
                select(IdempotencyRecord.biz_id).where(
                    IdempotencyRecord.biz_type == biz_type,
                    IdempotencyRecord.idempotency_key == key,
                )
            )
            # biz_id 多数场景是数值主键，但批量入库等场景会存字符串单号
            # （如 shared_inbound_no）；不能无条件 int()，否则网络重试回放必崩 500。
            # 数值转 int，非数字原样保留为 str，由需要主键的调用方自行处理。
            if existing_raw in (None, ""):
                existing_id = None
            else:
                try:
                    existing_id = int(existing_raw)
                except (TypeError, ValueError):
                    existing_id = str(existing_raw)
            return key, existing_id, True

        if cls._require_explicit_key():
            raise BusinessError(
                f"{conflict_label}缺少幂等键(idempotency_key)，请先调用服务端令牌接口或携带 X-Idempotency-Key"
            )

        window = cls._auto_window_seconds()
        if window <= 0 or fingerprint_payload is None:
            return "", None, False

        auto_key = cls.build_auto_key(
            biz_type=biz_type,
            fingerprint_payload=fingerprint_payload,
        )
        rec = db.session.scalars(
            select(IdempotencyRecord).where(
                IdempotencyRecord.biz_type == biz_type,
                IdempotencyRecord.idempotency_key == auto_key,
            )
        ).first()
        if rec is not None:
            cutoff = _now_naive() - timedelta(seconds=window)
            if rec.created_at is not None and rec.created_at >= cutoff:
                raise ConflictError(
                    f"{conflict_label}检测到短时间内重复提交完全相同的请求，服务端已自动拦截防重；"
                    "如确需连续执行相同操作，请携带服务端签发的幂等令牌(idempotency_key)"
                )
        return auto_key, None, False

    @classmethod
    def get_record(
        cls,
        *,
        biz_type: str,
        effective_key: str,
    ) -> IdempotencyRecord | None:
        """Return an existing idempotency registry row, if any."""
        key = (effective_key or "").strip()
        if not key:
            return None
        return db.session.scalars(
            select(IdempotencyRecord).where(
                IdempotencyRecord.biz_type == biz_type,
                IdempotencyRecord.idempotency_key == key,
            )
        ).first()

    @classmethod
    def load_response(cls, record: IdempotencyRecord | None) -> Any | None:
        """Decode a previously stored response payload."""
        if record is None or not record.response_json:
            return None
        try:
            envelope = json.loads(record.response_json)
        except (TypeError, ValueError):
            return None
        if isinstance(envelope, dict) and "data" in envelope:
            return envelope.get("data")
        return envelope

    @classmethod
    def replay_response(
        cls,
        *,
        biz_type: str,
        effective_key: str,
        expected_fingerprint: str | None = None,
    ) -> Any | None:
        """显式幂等键重放时返回首次成功响应快照。

        - 无记录/无响应快照返回 None（调用方按冲突或继续执行处理）；
        - 若保存时记录了请求指纹，而本次请求指纹不一致（同键不同体的误用），返回 None，
          由调用方按 409 冲突处理，避免把 A 请求的结果当作 B 请求的成功响应。
        """
        key = (effective_key or "").strip()
        if not key:
            return None
        rec = cls.get_record(biz_type=biz_type, effective_key=key)
        if rec is None or not rec.response_json:
            return None
        try:
            envelope = json.loads(rec.response_json)
        except (TypeError, ValueError):
            return None
        if expected_fingerprint is not None and isinstance(envelope, dict):
            stored_fp = envelope.get("fp")
            if stored_fp and stored_fp != expected_fingerprint:
                return None
        if isinstance(envelope, dict):
            # 仅存了指纹（没有响应快照）的记录不能作为可重放缓存返回。
            return envelope.get("data") if "data" in envelope else None
        return envelope

    @classmethod
    def fingerprint_matches(
        cls,
        *,
        biz_type: str,
        effective_key: str,
        expected_fingerprint: str | None,
    ) -> bool:
        """校验显式幂等键重放时的请求指纹。

        - 本次未提供指纹，或历史记录未保存指纹（升级前的旧数据）：放行（True）；
        - 历史指纹与本次不一致：返回 False，由调用方按 409 同键不同体拦截。
        """
        if expected_fingerprint is None:
            return True
        rec = cls.get_record(biz_type=biz_type, effective_key=effective_key)
        if rec is None or not rec.response_json:
            return True
        try:
            envelope = json.loads(rec.response_json)
        except (TypeError, ValueError):
            return True
        if not isinstance(envelope, dict):
            return True
        stored_fp = envelope.get("fp")
        if not stored_fp:
            return True
        return stored_fp == expected_fingerprint

    @classmethod
    def save_response(
        cls,
        *,
        biz_type: str,
        effective_key: str,
        response_data: Any,
        request_fingerprint: str | None = None,
    ) -> None:
        """业务成功后把响应快照写回此前占位的幂等记录（与业务变更在同一事务提交）。"""
        key = (effective_key or "").strip()
        if not key or response_data is None:
            return
        rec = cls.get_record(biz_type=biz_type, effective_key=key)
        if rec is None:
            return
        envelope: dict[str, Any] = {"data": response_data}
        if request_fingerprint is not None:
            envelope["fp"] = request_fingerprint
        rec.response_json = json.dumps(
            envelope,
            default=_json_default,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        db.session.flush()

    @classmethod
    def record_key(
        cls,
        *,
        biz_type: str,
        effective_key: str,
        biz_id: int | str,
        is_explicit: bool = True,
        conflict_label: str = "幂等键",
        response_data: Any | None = None,
        request_fingerprint: str | None = None,
    ) -> None:
        """Persist explicit or auto-fingerprint idempotency record inside current transaction."""
        key = (effective_key or "").strip()
        if not key:
            return

        # response_json 承载两件事：响应快照（data）与请求指纹（fp）。
        # 即使业务不缓存整包响应（如创建订单/发货只回查主键），也保存请求指纹，
        # 供同幂等键不同请求体的重放校验使用，避免把 A 请求结果当 B 请求成功返回。
        envelope: dict[str, Any] | None = None
        if response_data is not None:
            envelope = {"data": response_data}
        if request_fingerprint is not None:
            envelope = envelope or {}
            envelope["fp"] = request_fingerprint
        response_json: str | None = (
            json.dumps(
                envelope,
                default=_json_default,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if envelope is not None
            else None
        )

        if not is_explicit:
            # Refresh expired auto-dedup record in place so future identical requests outside window work cleanly
            existing = cls.get_record(
                biz_type=biz_type, effective_key=key
            )
            if existing is not None:
                window = cls._auto_window_seconds()
                cutoff = _now_naive() - timedelta(seconds=window)
                if existing.created_at is not None and existing.created_at >= cutoff:
                    raise ConflictError(
                        f"{conflict_label}检测到短时间内重复提交完全相同的请求，服务端已自动拦截防重"
                    )
                existing.biz_id = str(biz_id)
                existing.response_json = response_json
                existing.created_at = _now_naive()
                db.session.flush()
                return

        try:
            with db.session.begin_nested():
                db.session.add(
                    IdempotencyRecord(
                        biz_type=biz_type,
                        idempotency_key=key,
                        biz_id=str(biz_id),
                        response_json=response_json,
                    )
                )
                db.session.flush()
        except IntegrityError as exc:
            if is_explicit:
                raise ConflictError(f"{conflict_label}「{key}」已处理，已拦截重复提交") from exc
            raise ConflictError(
                f"{conflict_label}检测到并发重复提交完全相同的请求，服务端已自动拦截防重"
            ) from exc

    @classmethod
    def release_auto_keys(
        cls,
        *,
        biz_types: tuple[str, ...],
        biz_id: str | int,
    ) -> None:
        db.session.execute(
            delete(IdempotencyRecord).where(
                IdempotencyRecord.biz_type.in_(biz_types),
                IdempotencyRecord.biz_id == str(biz_id),
                IdempotencyRecord.idempotency_key.like("auto:%"),
            )
        )
