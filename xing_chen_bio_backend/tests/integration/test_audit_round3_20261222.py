"""第三轮审计修复回归（2026-12-22）。

覆盖：
- P2-2 登录 IP 维度失败限流（无 Redis 时进程内兜底）；
- P3-5 客户合并的数据范围校验（SELF 不能合并他人客户）；
- P3-6 订单收货字段长度与明细行数上限。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.constants import DataScope
from app.core.context import RequestContext
from app.core.exceptions import PermissionDeniedError
from app.extensions import db
from app.models.auth import IdempotencyRecord
from app.models.partner import Customer
from app.schemas.customer import CustomerMergeSchema
from app.schemas.order import (
    BrushCostQuerySchema,
    MonthlyStatementQuerySchema,
    OrderCreateSchema,
    PaymentQuerySchema,
    RefundQuerySchema,
)
from app.services.auth_service import AuthService
from app.services.customer_service import CustomerService
from app.services.finance_service import FinanceService
from app.services.idempotency_service import IdempotencyService


@pytest.fixture()
def ip_limit(app):
    """开启一个极小阈值的 IP 限流，并在前后清空进程内计数。"""
    AuthService._ip_fail_mem.clear()
    AuthService._ip_lock_mem.clear()
    app.config["LOGIN_IP_LIMIT_ENABLED"] = True
    app.config["LOGIN_IP_MAX_FAILURES"] = 3
    app.config["LOGIN_IP_WINDOW_SECONDS"] = 600
    app.config["LOGIN_IP_LOCK_SECONDS"] = 600
    yield
    AuthService._ip_fail_mem.clear()
    AuthService._ip_lock_mem.clear()


def test_login_ip_lock_blocks_even_correct_password(client, ip_limit):
    # 连续 3 次对“不存在的用户名”失败登录（避免锁定真实 admin 账号）
    for _ in range(3):
        resp = client.post(
            "/api/v1/auth/login",
            json={"username": "nobody", "password": "wrong-pass"},
        )
        assert resp.status_code == 401

    # IP 已被锁定：即便第 4 次使用正确密码，也应在密码校验前被拦截
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "Password123!"},
    )
    assert resp.status_code == 401
    body = resp.get_json() or {}
    message = body.get("message") or body.get("msg") or ""
    assert "网络环境" in message or "过多" in message


def test_merge_customers_denied_for_other_owner(app):
    with app.app_context():
        target = Customer(customer_name="目标客户", owner_employee_id=999, status=1)
        source = Customer(customer_name="源客户", owner_employee_id=999, status=1)
        db.session.add_all([target, source])
        db.session.commit()
        target_id, source_id = target.id, source.id

        # SELF 范围、归属员工 123，与客户归属 999 不一致
        ctx = RequestContext(
            user_id=123,
            employee_id=123,
            username="sales_a",
            roles=[],
            permissions={"customer:merge"},
            data_scope=DataScope.SELF.value,
            is_super_admin=False,
        )

        with pytest.raises(PermissionDeniedError):
            CustomerService().merge_customers(
                payload=CustomerMergeSchema(
                    target_customer_id=target_id,
                    source_customer_ids=[source_id],
                ),
                ctx=ctx,
            )

        # 拒绝发生在迁移/软删之前，两个客户都应保持原样
        remaining = db.session.query(Customer).filter(Customer.id.in_([target_id, source_id])).count()
        assert remaining == 2


def _order_payload(items):
    return {
        "shop_id": 1,
        "customer_id": 1,
        "consignee": "张三",
        "consignee_phone": "13800000000",
        "consignee_address": "某地",
        "items": items,
    }


def _item():
    return {"sku_id": 1, "quantity": "1", "unit_price": "10.00"}


def test_order_consignee_length_capped():
    payload = _order_payload([_item()])
    payload["consignee"] = "张" * 51  # 模型列长 50
    with pytest.raises(ValidationError):
        OrderCreateSchema(**payload)


def test_order_items_row_count_capped():
    payload = _order_payload([_item() for _ in range(501)])
    with pytest.raises(ValidationError):
        OrderCreateSchema(**payload)


def test_order_valid_payload_within_limits():
    payload = _order_payload([_item()])
    schema = OrderCreateSchema(**payload)
    assert len(schema.items) == 1
    assert schema.consignee == "张三"


# --- P2-1 财务数据范围 ---


def _scope_ctx(scope: str, **kw) -> RequestContext:
    return RequestContext(
        user_id=kw.get("user_id", 1),
        employee_id=kw.get("employee_id", 1),
        username="u",
        roles=[],
        permissions=set(),
        data_scope=scope,
        shop_ids=kw.get("shop_ids", []),
        is_super_admin=False,
    )


def test_finance_order_scope_assertion():
    svc = FinanceService()
    order = SimpleNamespace(employee_id=7, shop_id=3)

    # SELF 只能操作本人订单
    with pytest.raises(PermissionDeniedError):
        svc._assert_order_in_scope(order, _scope_ctx(DataScope.SELF.value, employee_id=8))
    svc._assert_order_in_scope(order, _scope_ctx(DataScope.SELF.value, employee_id=7))

    # SHOP 只能操作所属店铺订单
    with pytest.raises(PermissionDeniedError):
        svc._assert_order_in_scope(
            order, _scope_ctx(DataScope.SHOP.value, shop_ids=[9])
        )
    svc._assert_order_in_scope(
        order, _scope_ctx(DataScope.SHOP.value, shop_ids=[3])
    )

    # 公司范围 / 超管 / 内部无上下文放行
    svc._assert_order_in_scope(order, _scope_ctx(DataScope.COMPANY.value))
    svc._assert_order_in_scope(order, None)


def test_monthly_finance_is_company_level(app):
    svc = FinanceService()
    self_ctx = _scope_ctx(DataScope.SELF.value, employee_id=1)
    with pytest.raises(PermissionDeniedError):
        svc.list_monthly_statements(
            query=MonthlyStatementQuerySchema(), ctx=self_ctx
        )
    with pytest.raises(PermissionDeniedError):
        svc.settle_monthly_statement(
            statement_id=1,
            payload=SimpleNamespace(),  # 守卫在参数使用前抛出
            ctx=self_ctx,
        )


def test_finance_scoped_list_queries_run_on_empty_db(app):
    svc = FinanceService()
    ctx = _scope_ctx(DataScope.SELF.value, employee_id=999)
    # 空库 + SELF 过滤子查询应正常生成并执行，返回空分页而不是 SQL 错误
    assert svc.list_payments(query=PaymentQuerySchema(), ctx=ctx) == ([], 0)
    assert svc.list_refunds(query=RefundQuerySchema(), ctx=ctx) == ([], 0)
    assert svc.list_brush_costs(query=BrushCostQuerySchema(), ctx=ctx) == ([], 0)
    # 公司范围不附加订单子查询
    assert svc._scoped_order_id_select(_scope_ctx(DataScope.COMPANY.value)) is None
    assert svc._scoped_order_id_select(None) is None


# --- P2-7 幂等响应快照与请求指纹 ---


def test_idempotency_snapshot_fingerprint_replay(app):
    db.session.add(
        IdempotencyRecord(biz_type="unit_test", idempotency_key="k-fp-1", biz_id="1")
    )
    db.session.commit()

    IdempotencyService.save_response(
        biz_type="unit_test",
        effective_key="k-fp-1",
        response_data={"inbound_no": "IN-1"},
        request_fingerprint="fpA",
    )
    db.session.commit()

    # 同指纹重放返回首次结果
    assert IdempotencyService.replay_response(
        biz_type="unit_test", effective_key="k-fp-1", expected_fingerprint="fpA"
    ) == {"inbound_no": "IN-1"}

    # 同键不同体（指纹不同）不返回缓存，交由调用方按冲突处理
    assert (
        IdempotencyService.replay_response(
            biz_type="unit_test", effective_key="k-fp-1", expected_fingerprint="fpB"
        )
        is None
    )

    # 不校验指纹时（如历史快照）仍可读取
    assert IdempotencyService.replay_response(
        biz_type="unit_test", effective_key="k-fp-1"
    ) == {"inbound_no": "IN-1"}
