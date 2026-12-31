from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from app.core.constants import (
    LOGISTICS_TERMINAL_STATES,
    LogisticsCompany,
    LogisticsTransitState,
)

_BUSINESS_TZ = timezone(timedelta(hours=8))

KUAIDI100_QUERY_URL = "https://poll.kuaidi100.com/poll/query.do"
KUAIDI100_SUBSCRIBE_URL = "https://poll.kuaidi100.com/poll"
KUAIDINIAO_QUERY_URL = "https://api.kdniao.com/Ebusiness/EbusinessOrderHandle.aspx"
DEFAULT_OFFICIAL_QUERY_URL = "https://www.kuaidi100.com/"


class LogisticsWebhookAuthError(ValueError):
    """Raised when a logistics webhook callback lacks a secret or fails signature verification."""


@dataclass(frozen=True)
class CarrierSpec:
    carrier_code: str
    display_name: str
    kuaidi100_code: str
    kuaidiniao_code: str
    needs_phone_tail: bool
    official_query_url: str


_SF_SPEC = CarrierSpec(
    carrier_code="SF",
    display_name=LogisticsCompany.SF.value,
    kuaidi100_code="shunfeng",
    kuaidiniao_code="SF",
    needs_phone_tail=True,
    official_query_url="https://www.sf-express.com/chn/sc/waybill/list",
)
_JD_SPEC = CarrierSpec(
    carrier_code="JD",
    display_name=LogisticsCompany.JD.value,
    kuaidi100_code="jd",
    kuaidiniao_code="JD",
    needs_phone_tail=False,
    official_query_url="https://www.jdl.com/orderSearch",
)
_DEPPON_SPEC = CarrierSpec(
    carrier_code="DEPPON",
    display_name=LogisticsCompany.DEPPON.value,
    kuaidi100_code="debangkuaidi",
    kuaidiniao_code="DBL",
    needs_phone_tail=False,
    official_query_url="https://www.deppon.com/mailTrack",
)
_ANE_SPEC = CarrierSpec(
    carrier_code="ANE",
    display_name=LogisticsCompany.ANE.value,
    kuaidi100_code="annengwuliu",
    kuaidiniao_code="ANE",
    needs_phone_tail=False,
    official_query_url="https://www.ane56.com/",
)
_ZTO_EXPRESS_SPEC = CarrierSpec(
    carrier_code="ZTO_EXPRESS",
    display_name=LogisticsCompany.ZTO_EXPRESS.value,
    kuaidi100_code="zhongtong",
    kuaidiniao_code="ZTO",
    needs_phone_tail=False,
    official_query_url="https://www.zto.com/express/expressCheck.html",
)
_ZTO_FREIGHT_SPEC = CarrierSpec(
    carrier_code="ZTO_FREIGHT",
    display_name=LogisticsCompany.ZTO_FREIGHT.value,
    kuaidi100_code="zhongtongkuaiyun",
    kuaidiniao_code="ZTOKY",
    needs_phone_tail=False,
    official_query_url="https://www.zto56.com/",
)

CARRIER_SPEC_MAP: dict[str, CarrierSpec] = {
    LogisticsCompany.SF.value: _SF_SPEC,
    "顺丰": _SF_SPEC,
    "顺丰快递": _SF_SPEC,
    "SF": _SF_SPEC,
    "shunfeng": _SF_SPEC,
    LogisticsCompany.JD.value: _JD_SPEC,
    "京东": _JD_SPEC,
    "京东物流": _JD_SPEC,
    "JD": _JD_SPEC,
    "jd": _JD_SPEC,
    LogisticsCompany.DEPPON.value: _DEPPON_SPEC,
    "德邦": _DEPPON_SPEC,
    "德邦物流": _DEPPON_SPEC,
    "DEPPON": _DEPPON_SPEC,
    "DBL": _DEPPON_SPEC,
    "debangkuaidi": _DEPPON_SPEC,
    "debangwuliu": _DEPPON_SPEC,
    LogisticsCompany.ANE.value: _ANE_SPEC,
    "安能": _ANE_SPEC,
    "安能快运": _ANE_SPEC,
    "ANE": _ANE_SPEC,
    "annengwuliu": _ANE_SPEC,
    LogisticsCompany.ZTO_EXPRESS.value: _ZTO_EXPRESS_SPEC,
    "中通": _ZTO_EXPRESS_SPEC,
    "中通快递": _ZTO_EXPRESS_SPEC,
    "ZTO": _ZTO_EXPRESS_SPEC,
    "ZTO_EXPRESS": _ZTO_EXPRESS_SPEC,
    "zhongtong": _ZTO_EXPRESS_SPEC,
    LogisticsCompany.ZTO_FREIGHT.value: _ZTO_FREIGHT_SPEC,
    "ZTO_FREIGHT": _ZTO_FREIGHT_SPEC,
    "ZTOKY": _ZTO_FREIGHT_SPEC,
    "zhongtongkuaiyun": _ZTO_FREIGHT_SPEC,
}

_CARRIER_SPEC_LOWER_INDEX: dict[str, CarrierSpec] = {
    k.strip().lower(): v for k, v in CARRIER_SPEC_MAP.items()
}

_ASCII_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_KUAIDI100_STATE_MAP: dict[str, str] = {
    "0": LogisticsTransitState.IN_TRANSIT.value,
    "1": LogisticsTransitState.PENDING_PICKUP.value,
    "2": LogisticsTransitState.EXCEPTION.value,
    "3": LogisticsTransitState.SIGNED.value,
    "4": LogisticsTransitState.RETURNED.value,
    "5": LogisticsTransitState.OUT_FOR_DELIVERY.value,
    "6": LogisticsTransitState.RETURNED.value,
    "7": LogisticsTransitState.IN_TRANSIT.value,
    "8": LogisticsTransitState.IN_TRANSIT.value,
    "14": LogisticsTransitState.EXCEPTION.value,
}

_KUAIDINIAO_STATE_MAP: dict[str, str] = {
    "0": LogisticsTransitState.UNKNOWN.value,
    "1": LogisticsTransitState.PENDING_PICKUP.value,
    "2": LogisticsTransitState.IN_TRANSIT.value,
    "3": LogisticsTransitState.SIGNED.value,
    "4": LogisticsTransitState.EXCEPTION.value,
}


def get_carrier_spec(carrier_name_or_code: str | None) -> CarrierSpec | None:
    """Resolve a carrier name/alias/code to its canonical CarrierSpec, or None if unknown."""
    raw = (carrier_name_or_code or "").strip()
    if not raw:
        return None
    return _CARRIER_SPEC_LOWER_INDEX.get(raw.lower())


def resolve_carrier_code(carrier_name_or_code: str) -> tuple[str, str, bool]:
    """Normalize name/alias/code to (canonical_code, display_name, needs_phone_tail)."""
    raw = (carrier_name_or_code or "").strip()
    if not raw:
        return ("OTHER", "", False)
    spec = _CARRIER_SPEC_LOWER_INDEX.get(raw.lower())
    if spec is not None:
        return (spec.carrier_code, spec.display_name, spec.needs_phone_tail)
    if _ASCII_CODE_RE.match(raw):
        return (raw.upper()[:32], raw[:50], False)
    return (raw[:32], raw[:50], False)


def resolve_official_query_url(carrier_name_or_code: str, tracking_no: str = "") -> str:
    """Return official carrier waybill search URL (falling back to Kuaidi100 portal)."""
    spec = get_carrier_spec(carrier_name_or_code)
    if spec is not None:
        return spec.official_query_url
    return DEFAULT_OFFICIAL_QUERY_URL


def extract_phone_tail(phone: str | None) -> str:
    """Strip non-digits and return the last 4 digits of a phone number, or empty string."""
    if not phone:
        return ""
    digits = "".join(ch for ch in str(phone) if ch.isascii() and ch.isdigit())
    if len(digits) < 4:
        return ""
    return digits[-4:]


def compute_next_poll_at(
    now: datetime, transit_state: str, fail_count: int
) -> datetime | None:
    if transit_state in LOGISTICS_TERMINAL_STATES:
        return None
    if fail_count > 0:
        backoff_minutes = min(60 * (2 ** min(int(fail_count), 4)), 1440)
        return now + timedelta(minutes=backoff_minutes)
    if transit_state == LogisticsTransitState.OUT_FOR_DELIVERY.value:
        return now + timedelta(minutes=30)
    if transit_state in {
        LogisticsTransitState.IN_TRANSIT.value,
        LogisticsTransitState.PENDING_PICKUP.value,
        LogisticsTransitState.EXCEPTION.value,
    }:
        return now + timedelta(minutes=120)
    return now + timedelta(minutes=60)


def parse_trace_datetime(raw: str | None) -> datetime | None:
    """Parse common courier timestamp strings into naive Beijing-local datetimes."""
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(_BUSINESS_TZ).replace(tzinfo=None)
        return dt.replace(microsecond=0)
    except ValueError:
        return None


@dataclass(frozen=True)
class TraceNode:
    time: str
    context: str
    location: str = ""
    status: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "time": self.time,
            "context": self.context,
            "location": self.location,
            "status": self.status,
        }


@dataclass(frozen=True)
class LogisticsQueryResult:
    provider: str
    carrier_code: str
    tracking_no: str
    transit_state: str = LogisticsTransitState.UNKNOWN.value
    traces: tuple[TraceNode, ...] = ()
    latest_context: str = ""
    latest_location: str = ""
    latest_node_time: datetime | None = None
    signed_at: datetime | None = None
    is_terminal: bool = False
    ok: bool = True
    error: str = ""


def _build_query_result(
    *,
    provider: str,
    carrier_code: str,
    tracking_no: str,
    transit_state: str,
    traces: list[TraceNode],
    ok: bool = True,
    error: str = "",
) -> LogisticsQueryResult:
    latest = traces[0] if traces else None
    latest_time = parse_trace_datetime(latest.time) if latest else None
    is_terminal = transit_state in LOGISTICS_TERMINAL_STATES
    signed_at = (
        latest_time
        if transit_state == LogisticsTransitState.SIGNED.value
        else None
    )
    return LogisticsQueryResult(
        provider=provider,
        carrier_code=carrier_code,
        tracking_no=tracking_no,
        transit_state=transit_state,
        traces=tuple(traces),
        latest_context=(latest.context if latest else "")[:500],
        latest_location=(latest.location if latest else "")[:100],
        latest_node_time=latest_time,
        signed_at=signed_at,
        is_terminal=is_terminal,
        ok=ok,
        error=error[:255],
    )


def _now_bj_naive() -> datetime:
    return datetime.now(_BUSINESS_TZ).replace(tzinfo=None, microsecond=0)


class LogisticsClient:
    def __init__(
        self,
        provider: str = "kuaidi100",
        app_key: str = "",
        customer_code: str = "",
        *,
        timeout: float = 3.0,
        webhook_url: str = "",
        webhook_secret: str = "",
    ) -> None:
        self.provider = (provider or "kuaidi100").strip().lower()
        self.app_key = (app_key or "").strip()
        self.customer_code = (customer_code or "").strip()
        self.timeout = float(timeout) if timeout and float(timeout) > 0 else 3.0
        self.webhook_url = (webhook_url or "").strip()
        self.webhook_secret = (webhook_secret or "").strip()

    def query_trace(
        self,
        *,
        carrier_code: str,
        tracking_no: str,
        phone_tail: str = "",
    ) -> LogisticsQueryResult:
        trimmed_no = (tracking_no or "").strip()
        canonical_code, display_name, _needs_tail = resolve_carrier_code(carrier_code)
        clean_tail = extract_phone_tail(phone_tail)
        if not trimmed_no:
            return LogisticsQueryResult(
                provider=self.provider,
                carrier_code=canonical_code,
                tracking_no="",
                ok=False,
                error="物流单号为空",
            )

        if self.provider == "kuaidi100":
            return self._query_kuaidi100(
                canonical_code=canonical_code,
                tracking_no=trimmed_no,
                phone_tail=clean_tail,
            )
        if self.provider == "kuaidiniao":
            return self._query_kuaidiniao(
                canonical_code=canonical_code,
                tracking_no=trimmed_no,
                phone_tail=clean_tail,
            )
        if self.provider == "mock":
            return self._query_mock(
                canonical_code=canonical_code,
                carrier_name=display_name or canonical_code,
                tracking_no=trimmed_no,
            )
        return LogisticsQueryResult(
            provider=self.provider,
            carrier_code=canonical_code,
            tracking_no=trimmed_no,
            ok=False,
            error=f"不支持的物流查询通道: {self.provider}",
        )

    def subscribe_push(
        self,
        *,
        carrier_code: str,
        tracking_no: str,
        phone_tail: str = "",
        callback_url: str = "",
        salt: str = "",
    ) -> tuple[bool, str]:
        """Register webhook push subscription for a waybill (best-effort)."""
        trimmed_no = (tracking_no or "").strip()
        cb = (callback_url or self.webhook_url).strip()
        secret = (salt or self.webhook_secret).strip()
        if not trimmed_no:
            return (False, "物流单号为空")
        if not cb:
            return (False, "未配置物流推送回调地址（LOGISTICS_WEBHOOK_URL）")

        canonical_code, _display_name, _needs_tail = resolve_carrier_code(carrier_code)
        clean_tail = extract_phone_tail(phone_tail)

        if self.provider == "mock":
            return (True, "")

        if self.provider == "kuaidi100":
            if not self.app_key:
                return (False, "未配置快递100凭证（LOGISTICS_APP_KEY / LOGISTICS_CUSTOMER_CODE）")
            spec = get_carrier_spec(canonical_code)
            kd100_code = spec.kuaidi100_code if spec else canonical_code.lower()
            param_obj: dict[str, Any] = {
                "company": kd100_code,
                "number": trimmed_no,
                "key": self.app_key,
                "parameters": {
                    "callbackurl": cb,
                    "salt": secret,
                    "phone": clean_tail,
                    "resultv2": "4",
                },
            }
            param_json = json.dumps(param_obj, separators=(",", ":"), ensure_ascii=False)
            try:
                resp = requests.post(
                    KUAIDI100_SUBSCRIBE_URL,
                    data={"schema": "json", "param": param_json},
                    timeout=self.timeout,
                )
                resp.raise_for_status()
                body = resp.json()
            except (requests.RequestException, ValueError) as exc:
                return (False, f"快递100推送订阅请求失败: {exc}")
            if body.get("result") is True or str(body.get("returnCode") or "") == "200":
                return (True, "")
            return (False, str(body.get("message") or "快递100推送订阅失败")[:255])

        return (False, f"物流通道 {self.provider} 暂未启用主动推送订阅")

    def verify_and_parse_webhook(
        self,
        payload_data: dict[str, Any],
        secret: str | None = None,
    ) -> LogisticsQueryResult:
        """Verify webhook signature and parse the first waybill result."""
        items = self.verify_and_parse_webhook_items(payload_data, secret=secret)
        if not items:
            raise ValueError("物流回调缺少有效路由数据")
        return items[0]

    def verify_and_parse_webhook_items(
        self,
        payload_data: dict[str, Any],
        secret: str | None = None,
    ) -> list[LogisticsQueryResult]:
        """Verify provider webhook signature and parse all waybill updates in the payload."""
        effective_secret = (secret if secret is not None else self.webhook_secret).strip()
        if not effective_secret:
            raise LogisticsWebhookAuthError("未配置物流回调签名密钥（LOGISTICS_WEBHOOK_SECRET）")
        if self.provider == "kuaidi100":
            return [self._verify_and_parse_kuaidi100_webhook(payload_data, effective_secret)]
        if self.provider == "kuaidiniao":
            return self._verify_and_parse_kuaidiniao_webhook(payload_data, effective_secret)
        raise ValueError(f"不支持的物流回调通道: {self.provider}")

    @staticmethod
    def sign_kuaidi100_query(param_json: str, app_key: str, customer_code: str) -> str:
        raw = f"{param_json}{app_key}{customer_code}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()

    @staticmethod
    def sign_kuaidi100_webhook(param_json: str, salt: str) -> str:
        raw = f"{param_json}{salt}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()

    def _query_kuaidi100(
        self,
        *,
        canonical_code: str,
        tracking_no: str,
        phone_tail: str,
    ) -> LogisticsQueryResult:
        if not self.app_key or not self.customer_code:
            return LogisticsQueryResult(
                provider="kuaidi100",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error="未配置快递100凭证（LOGISTICS_APP_KEY / LOGISTICS_CUSTOMER_CODE）",
            )

        spec = get_carrier_spec(canonical_code)
        kd100_code = spec.kuaidi100_code if spec else canonical_code.lower()
        param_obj = {
            "com": kd100_code,
            "num": tracking_no,
            "phone": phone_tail,
            "resultv2": "4",
        }
        param_json = json.dumps(param_obj, separators=(",", ":"), ensure_ascii=False)
        sign = self.sign_kuaidi100_query(param_json, self.app_key, self.customer_code)

        try:
            resp = requests.post(
                KUAIDI100_QUERY_URL,
                data={
                    "customer": self.customer_code,
                    "sign": sign,
                    "param": param_json,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            body = resp.json()
        except (requests.RequestException, ValueError) as exc:
            return LogisticsQueryResult(
                provider="kuaidi100",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error=f"快递100请求失败: {exc}"[:255],
            )

        if not isinstance(body, dict):
            return LogisticsQueryResult(
                provider="kuaidi100",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error="快递100返回格式异常",
            )

        return self._parse_kuaidi100_result(
            body,
            fallback_carrier_code=canonical_code,
            fallback_tracking_no=tracking_no,
        )

    def _parse_kuaidi100_result(
        self,
        body: dict[str, Any],
        *,
        fallback_carrier_code: str,
        fallback_tracking_no: str,
    ) -> LogisticsQueryResult:
        com_raw = str(body.get("com") or fallback_carrier_code)
        resolved_code, _name, _tail = resolve_carrier_code(com_raw)
        tracking_no = str(body.get("nu") or fallback_tracking_no).strip()

        status_str = str(body.get("status") or "")
        result_flag = body.get("result")
        raw_data = body.get("data")
        if result_flag is False or (status_str and status_str != "200" and not raw_data):
            err_msg = str(
                body.get("message")
                or f"快递100查询失败(code={body.get('returnCode') or status_str})"
            )
            return LogisticsQueryResult(
                provider="kuaidi100",
                carrier_code=resolved_code,
                tracking_no=tracking_no,
                ok=False,
                error=err_msg[:255],
            )

        state_code = str(body.get("state") or "")
        transit_state = _KUAIDI100_STATE_MAP.get(
            state_code, LogisticsTransitState.UNKNOWN.value
        )
        nodes: list[TraceNode] = []
        if isinstance(raw_data, list):
            for entry in raw_data:
                if not isinstance(entry, dict):
                    continue
                node_time = str(entry.get("ftime") or entry.get("time") or "").strip()
                context = str(entry.get("context") or "").strip()
                location = str(entry.get("areaName") or entry.get("location") or "").strip()
                node_status = str(entry.get("status") or "").strip()
                nodes.append(
                    TraceNode(
                        time=node_time,
                        context=context,
                        location=location,
                        status=node_status,
                    )
                )

        return _build_query_result(
            provider="kuaidi100",
            carrier_code=resolved_code,
            tracking_no=tracking_no,
            transit_state=transit_state,
            traces=nodes,
            ok=True,
        )

    def _verify_and_parse_kuaidi100_webhook(
        self, payload_data: dict[str, Any], secret: str
    ) -> LogisticsQueryResult:
        raw_param = payload_data.get("param")
        provided_sign = str(payload_data.get("sign") or "").strip()
        if raw_param is None or not provided_sign:
            raise LogisticsWebhookAuthError("快递100回调缺少 param 或 sign 参数")

        if isinstance(raw_param, dict):
            param_str = json.dumps(raw_param, separators=(",", ":"), ensure_ascii=False)
            parsed_param = raw_param
        else:
            param_str = str(raw_param)
            try:
                parsed_param = json.loads(param_str)
            except ValueError as exc:
                raise ValueError("快递100回调 param 不是合法 JSON") from exc

        expected_sign = self.sign_kuaidi100_webhook(param_str, secret)
        if not hmac.compare_digest(provided_sign.upper(), expected_sign):
            raise LogisticsWebhookAuthError("快递100回调签名校验失败")

        if not isinstance(parsed_param, dict):
            raise ValueError("快递100回调 param 格式无效")

        last_result = parsed_param.get("lastResult")
        if not isinstance(last_result, dict):
            raise ValueError("快递100回调缺少 lastResult 对象")

        tracking_no = str(last_result.get("nu") or "").strip()
        if not tracking_no:
            raise ValueError("快递100回调缺少物流单号 nu")

        return self._parse_kuaidi100_result(
            last_result,
            fallback_carrier_code=str(last_result.get("com") or "OTHER"),
            fallback_tracking_no=tracking_no,
        )

    @staticmethod
    def sign_kuaidiniao(request_data: str, app_key: str) -> str:
        md5_hex = hashlib.md5(f"{request_data}{app_key}".encode()).hexdigest()
        return base64.b64encode(md5_hex.encode("utf-8")).decode("ascii")

    def _query_kuaidiniao(
        self,
        *,
        canonical_code: str,
        tracking_no: str,
        phone_tail: str,
    ) -> LogisticsQueryResult:
        if not self.app_key or not self.customer_code:
            return LogisticsQueryResult(
                provider="kuaidiniao",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error="未配置快递鸟凭证（LOGISTICS_APP_KEY / LOGISTICS_CUSTOMER_CODE）",
            )

        spec = get_carrier_spec(canonical_code)
        kdn_code = spec.kuaidiniao_code if spec else canonical_code.upper()
        req_obj: dict[str, Any] = {
            "ShipperCode": kdn_code,
            "LogisticCode": tracking_no,
        }
        if phone_tail:
            req_obj["CustomerName"] = phone_tail
        request_data = json.dumps(req_obj, separators=(",", ":"), ensure_ascii=False)
        data_sign = self.sign_kuaidiniao(request_data, self.app_key)

        try:
            resp = requests.post(
                KUAIDINIAO_QUERY_URL,
                data={
                    "RequestData": request_data,
                    "EBusinessID": self.customer_code,
                    "RequestType": "1002",
                    "DataSign": data_sign,
                    "DataType": "2",
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            body = resp.json()
        except (requests.RequestException, ValueError) as exc:
            return LogisticsQueryResult(
                provider="kuaidiniao",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error=f"快递鸟请求失败: {exc}"[:255],
            )

        if not isinstance(body, dict):
            return LogisticsQueryResult(
                provider="kuaidiniao",
                carrier_code=canonical_code,
                tracking_no=tracking_no,
                ok=False,
                error="快递鸟返回格式异常",
            )

        return self._parse_kuaidiniao_item(
            body,
            fallback_carrier_code=canonical_code,
            fallback_tracking_no=tracking_no,
        )

    def _parse_kuaidiniao_item(
        self,
        body: dict[str, Any],
        *,
        fallback_carrier_code: str,
        fallback_tracking_no: str,
    ) -> LogisticsQueryResult:
        shipper_raw = str(body.get("ShipperCode") or fallback_carrier_code)
        resolved_code, _name, _tail = resolve_carrier_code(shipper_raw)
        tracking_no = str(body.get("LogisticCode") or fallback_tracking_no).strip()

        if body.get("Success") is False:
            reason = str(body.get("Reason") or "快递鸟查询失败")
            return LogisticsQueryResult(
                provider="kuaidiniao",
                carrier_code=resolved_code,
                tracking_no=tracking_no,
                ok=False,
                error=reason[:255],
            )

        state_code = str(body.get("State") or "0")
        state_ex = str(body.get("StateEx") or "")
        transit_state = _KUAIDINIAO_STATE_MAP.get(
            state_code, LogisticsTransitState.UNKNOWN.value
        )
        if state_code == "2" and state_ex == "202":
            transit_state = LogisticsTransitState.OUT_FOR_DELIVERY.value

        raw_traces = body.get("Traces")
        indexed_nodes: list[tuple[datetime | None, int, TraceNode]] = []
        if isinstance(raw_traces, list):
            for idx, entry in enumerate(raw_traces):
                if not isinstance(entry, dict):
                    continue
                t_str = str(entry.get("AcceptTime") or "").strip()
                station = str(entry.get("AcceptStation") or "").strip()
                location = str(entry.get("Location") or "").strip()
                action = str(entry.get("Action") or "").strip()
                indexed_nodes.append(
                    (
                        parse_trace_datetime(t_str),
                        idx,
                        TraceNode(
                            time=t_str,
                            context=station,
                            location=location,
                            status=action,
                        ),
                    )
                )

        # Kuaidiniao returns chronological oldest-first; normalize to newest-first.
        indexed_nodes.sort(
            key=lambda item: (item[0] is not None, item[0] or datetime.min, item[1]),
            reverse=True,
        )
        nodes = [item[2] for item in indexed_nodes]

        return _build_query_result(
            provider="kuaidiniao",
            carrier_code=resolved_code,
            tracking_no=tracking_no,
            transit_state=transit_state,
            traces=nodes,
            ok=True,
        )

    def _verify_and_parse_kuaidiniao_webhook(
        self, payload_data: dict[str, Any], secret: str
    ) -> list[LogisticsQueryResult]:
        raw_req = payload_data.get("RequestData")
        provided_sign = str(payload_data.get("DataSign") or "").strip()
        if raw_req is None or not provided_sign:
            raise LogisticsWebhookAuthError("快递鸟回调缺少 RequestData 或 DataSign 参数")

        if isinstance(raw_req, dict):
            req_str = json.dumps(raw_req, separators=(",", ":"), ensure_ascii=False)
            parsed = raw_req
        else:
            req_str = str(raw_req)
            try:
                parsed = json.loads(req_str)
            except ValueError as exc:
                raise ValueError("快递鸟回调 RequestData 不是合法 JSON") from exc

        expected_sign = self.sign_kuaidiniao(req_str, secret)
        if not hmac.compare_digest(provided_sign, expected_sign):
            raise LogisticsWebhookAuthError("快递鸟回调签名校验失败")

        if not isinstance(parsed, dict):
            raise ValueError("快递鸟回调 RequestData 格式无效")

        data_list = parsed.get("Data")
        if isinstance(data_list, list):
            items: list[LogisticsQueryResult] = []
            for entry in data_list:
                if isinstance(entry, dict) and str(entry.get("LogisticCode") or "").strip():
                    items.append(
                        self._parse_kuaidiniao_item(
                            entry,
                            fallback_carrier_code=str(entry.get("ShipperCode") or "OTHER"),
                            fallback_tracking_no=str(entry.get("LogisticCode") or "").strip(),
                        )
                    )
            if not items:
                raise ValueError("快递鸟回调 Data 中无有效运单数据")
            return items

        tracking_no = str(parsed.get("LogisticCode") or "").strip()
        if not tracking_no:
            raise ValueError("快递鸟回调缺少 LogisticCode")
        return [
            self._parse_kuaidiniao_item(
                parsed,
                fallback_carrier_code=str(parsed.get("ShipperCode") or "OTHER"),
                fallback_tracking_no=tracking_no,
            )
        ]

    def _query_mock(
        self,
        *,
        canonical_code: str,
        carrier_name: str,
        tracking_no: str,
    ) -> LogisticsQueryResult:
        upper_no = tracking_no.strip().upper()
        base_time = _now_bj_naive()
        t_pickup = (base_time - timedelta(hours=36)).strftime("%Y-%m-%d %H:%M:%S")
        t_transit = (base_time - timedelta(hours=18)).strftime("%Y-%m-%d %H:%M:%S")
        t_arrive = (base_time - timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")
        t_latest = (base_time - timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M:%S")

        if upper_no.endswith("S") or "SIGN" in upper_no:
            state = LogisticsTransitState.SIGNED.value
            nodes = [
                TraceNode(
                    time=t_latest,
                    context=f"【上海市】快件已签收，签收人：仓库收货组，感谢使用{carrier_name}",
                    location="上海市",
                    status="已签收",
                ),
                TraceNode(
                    time=t_arrive,
                    context="【上海市】派送员正在为您派件，请保持电话畅通",
                    location="上海市",
                    status="派送中",
                ),
                TraceNode(
                    time=t_transit,
                    context="【郑州市】中转发出，下一站【上海张江集散中心】",
                    location="郑州市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_pickup,
                    context="【西安市】已揽收，植物提取物原料完成揽件装车",
                    location="西安市",
                    status="已揽收",
                ),
            ]
        elif upper_no.endswith("R") or "RETURN" in upper_no:
            state = LogisticsTransitState.RETURNED.value
            nodes = [
                TraceNode(
                    time=t_latest,
                    context="【西安市】快件已退回寄件人并签收",
                    location="西安市",
                    status="已退回",
                ),
                TraceNode(
                    time=t_transit,
                    context="【郑州市】原路退回中转发出",
                    location="郑州市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_pickup,
                    context="【西安市】已揽收",
                    location="西安市",
                    status="已揽收",
                ),
            ]
        elif upper_no.endswith("P") or "PAISONG" in upper_no:
            state = LogisticsTransitState.OUT_FOR_DELIVERY.value
            nodes = [
                TraceNode(
                    time=t_latest,
                    context="【上海市】快递员正在派送中，请保持电话畅通",
                    location="上海市",
                    status="派送中",
                ),
                TraceNode(
                    time=t_transit,
                    context="【郑州市】中转发出",
                    location="郑州市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_pickup,
                    context="【西安市】已揽收",
                    location="西安市",
                    status="已揽收",
                ),
            ]
        elif upper_no.endswith("E") or "ERR" in upper_no:
            state = LogisticsTransitState.EXCEPTION.value
            nodes = [
                TraceNode(
                    time=t_latest,
                    context="【郑州市】物流异常：收件地址待核实，客服已介入跟进",
                    location="郑州市",
                    status="物流异常",
                ),
                TraceNode(
                    time=t_transit,
                    context="【郑州市】中转分拨处理中",
                    location="郑州市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_pickup,
                    context="【西安市】已揽收",
                    location="西安市",
                    status="已揽收",
                ),
            ]
        else:
            state = LogisticsTransitState.IN_TRANSIT.value
            nodes = [
                TraceNode(
                    time=t_arrive,
                    context="【上海市】已到达张江集散中心",
                    location="上海市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_transit,
                    context="【郑州市】中转发出",
                    location="郑州市",
                    status="运输中",
                ),
                TraceNode(
                    time=t_pickup,
                    context="【西安市】已揽收",
                    location="西安市",
                    status="已揽收",
                ),
            ]

        return _build_query_result(
            provider="mock",
            carrier_code=canonical_code,
            tracking_no=tracking_no,
            transit_state=state,
            traces=nodes,
            ok=True,
        )
