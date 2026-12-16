"""Authoritative RBAC permission catalog and preset role templates for B2B trading companies."""

from __future__ import annotations

from app.core.constants import DataScope

# Tuple format: (perm_code, perm_name, resource, action)
BUILTIN_PERMISSIONS: list[tuple[str, str, str, str]] = [
    ("order:write", "销售订单新建/编辑/取消", "order", "write"),
    ("order:assign", "销售订单指派归属销售", "order", "assign"),
    ("fulfillment:ship", "订单发货与签收", "fulfillment", "ship"),
    ("fulfillment:return", "销售退货登记与处理", "fulfillment", "return"),
    ("fulfillment:sample", "客户打样申请与跟进", "fulfillment", "sample"),
    ("inventory:write", "库存手动入库与锁库解锁", "inventory", "write"),
    ("purchase:read", "采购单与采购进价查看", "purchase", "read"),
    ("purchase:write", "采购单新建/编辑/取消/删除", "purchase", "write"),
    ("purchase:receive", "采购收货入库", "purchase", "receive"),
    ("customer:write", "客户档案与多联系人维护", "customer", "write"),
    ("customer:merge", "客户合并（不可逆）", "customer", "merge"),
    ("supplier:read", "供应商与报价台账查看", "supplier", "read"),
    ("supplier:write", "供应商档案、联系人与报价维护", "supplier", "write"),
    ("product:write", "原料商品 SPU / SKU 维护", "product", "write"),
    ("finance:read", "财务收款/退款/刷单流水查看", "finance", "read"),
    ("finance:write", "财务收款/退款登记与刷单结算", "finance", "write"),
    ("report:read", "经营看板、业绩排行与报表导出", "report", "read"),
    ("org:read", "员工隐私信息与组织管理查看", "org", "read"),
    ("org:write", "公司主体、店铺、仓库、员工与字典维护", "org", "write"),
    ("auth:manage", "登录账号与角色权限管理", "auth", "manage"),
    ("auth:audit", "安全审计日志查看", "auth", "audit"),
]

# Preset role templates for trading companies (seeded automatically on tenant bootstrap)
PRESET_ROLE_TEMPLATES: list[dict[str, object]] = [
    {
        "role_code": "sales",
        "role_name": "销售员",
        "data_scope": DataScope.SELF.value,
        "remark": "仅查看和维护本人名下销售订单、客户及打样申请",
        "perms": ["order:write", "fulfillment:sample", "customer:write"],
    },
    {
        "role_code": "shop_manager",
        "role_name": "店长",
        "data_scope": DataScope.SHOP.value,
        "remark": "管理所负责店铺的全部订单、发货退货、客户及本店经营报表",
        "perms": [
            "order:write",
            "order:assign",
            "fulfillment:ship",
            "fulfillment:return",
            "fulfillment:sample",
            "customer:write",
            "report:read",
        ],
    },
    {
        "role_code": "sales_manager",
        "role_name": "经理",
        "data_scope": DataScope.COMPANY.value,
        "remark": "查看和管理全公司全部店铺客户、订单、发货退货及经营报表",
        "perms": [
            "order:write",
            "order:assign",
            "fulfillment:ship",
            "fulfillment:return",
            "fulfillment:sample",
            "customer:write",
            "customer:merge",
            "report:read",
            "org:read",
        ],
    },
    {
        "role_code": "purchaser",
        "role_name": "采购员",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责供应商开发、报价维护、原料建档及采购下单",
        "perms": [
            "purchase:read",
            "purchase:write",
            "supplier:read",
            "supplier:write",
            "product:write",
            "inventory:write",
        ],
    },
    {
        "role_code": "warehouse",
        "role_name": "仓管员",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责采购收货入库、批次效期锁库解锁、订单发货及退货质检回库",
        "perms": [
            "inventory:write",
            "purchase:read",
            "purchase:receive",
            "fulfillment:ship",
            "fulfillment:return",
            "fulfillment:sample",
        ],
    },
    {
        "role_code": "finance",
        "role_name": "财务",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责收退款登记、刷单费用结算、采购成本核对与全公司经营报表导出",
        "perms": [
            "finance:read",
            "finance:write",
            "report:read",
            "purchase:read",
            "supplier:read",
            "org:read",
        ],
    },
]

DATA_SCOPE_RANK: dict[str, int] = {
    DataScope.SELF.value: 1,
    DataScope.SHOP.value: 2,
    DataScope.COMPANY.value: 3,
}


def merge_data_scopes(scopes: list[str]) -> str:
    """Return the broadest DataScope among user and assigned roles (COMPANY > SHOP > SELF)."""
    best = DataScope.SELF.value
    best_rank = 1
    for sc in scopes:
        rank = DATA_SCOPE_RANK.get(sc, 1)
        if rank > best_rank:
            best = sc
            best_rank = rank
    return best
