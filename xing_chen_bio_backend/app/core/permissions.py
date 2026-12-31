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
    ("purchase:return", "退供应商单新建/出库/签收登记", "purchase", "return"),
    ("purchase:return_approve", "退供应商单审批/驳回/结案", "purchase", "return_approve"),
    ("claim:read", "供应商索赔扣款台账查看", "claim", "read"),
    ("claim:manage", "供应商索赔登记与作废", "claim", "manage"),
    ("claim:settle", "供应商索赔核销/货款扣款确认", "claim", "settle"),
    ("customer:write", "客户档案与多联系人维护", "customer", "write"),
    ("customer:merge", "客户合并（不可逆）", "customer", "merge"),
    ("supplier:read", "供应商与报价台账查看", "supplier", "read"),
    ("supplier:write", "供应商档案、联系人与报价维护", "supplier", "write"),
    ("product:write", "原料商品 SPU / SKU 维护", "product", "write"),
    ("finance:read", "财务收款/退款/刷单流水查看", "finance", "read"),
    ("finance:write", "财务收款/退款登记与刷单结算", "finance", "write"),
    ("finance:approve", "大额退款审批通过/驳回（管理员复核）", "finance", "approve"),
    ("report:read", "经营看板、业绩排行与报表导出", "report", "read"),
    ("org:read", "员工隐私信息与组织管理查看", "org", "read"),
    ("org:write", "公司主体、店铺、仓库、员工与字典维护", "org", "write"),
    # 注意：auth:manage 仅用于权限目录展示/超管权限全集，账号与角色管理接口在路由层
    # 强制“仅超级管理员”（非超管即使被授予该码仍返回 403，见账号越权回归测试）。
    # 因此它不是可下放给自定义角色的有效业务权限，勿据此码放行账号管理接口。
    ("auth:manage", "登录账号与角色权限管理（仅超级管理员实际生效）", "auth", "manage"),
    ("auth:audit", "安全审计日志查看", "auth", "audit"),
    ("contract:write", "销售合同制作、编辑、提交、双签归档与转订单", "contract", "write"),
    ("contract:approve", "销售合同审核定稿、驳回、作废与模板维护", "contract", "approve"),
    ("contract:purchase_write", "采购合同制作、编辑、提交、双签归档与转采购单", "contract", "purchase_write"),
    ("contract:purchase_approve", "采购合同审核定稿、驳回、作废与采购模板维护", "contract", "purchase_approve"),
]

# 可在库存批次、发货单等业务单据中查看“供应商身份/采购来源关联”的权限集合。
# 口径（2026-12-23 老板确认）：销售可查看采购底价/成本，但不应知道货从哪个供应商采购；
# 因此纯销售(sales)不在此集合内。采购/供应商/收货/仓库/代发发货/财务对账为履职必需，予以放行。
SUPPLIER_SOURCE_VIEW_PERMS: tuple[str, ...] = (
    "supplier:read",
    "supplier:write",
    "purchase:read",
    "purchase:write",
    "purchase:receive",
    "purchase:return",
    "purchase:return_approve",
    "claim:read",
    "claim:manage",
    "claim:settle",
    "inventory:write",
    "fulfillment:ship",
    "finance:read",
    "finance:write",
    "finance:approve",
    "contract:purchase_write",
    "contract:purchase_approve",
)


# Preset role templates for trading companies (seeded automatically on tenant bootstrap)
PRESET_ROLE_TEMPLATES: list[dict[str, object]] = [
    {
        "role_code": "sales",
        "role_name": "销售员",
        "data_scope": DataScope.SELF.value,
        "remark": "仅查看和维护本人名下销售订单、销售合同、客户及打样申请",
        "perms": ["order:write", "fulfillment:sample", "customer:write", "contract:write"],
    },
    {
        "role_code": "shop_manager",
        "role_name": "店长",
        "data_scope": DataScope.SHOP.value,
        "remark": "管理所负责店铺的订单、销售合同、退货、客户及本店经营报表；订单发货/签收与供应商代发由仓管负责",
        "perms": [
            "order:write",
            "order:assign",
            "fulfillment:return",
            "fulfillment:sample",
            "customer:write",
            "report:read",
            "contract:write",
            "contract:approve",
        ],
    },
    {
        "role_code": "sales_manager",
        "role_name": "经理",
        "data_scope": DataScope.COMPANY.value,
        "remark": "查看和管理全公司全部店铺客户、订单、销售合同、退货及经营报表；订单发货/签收与供应商代发由仓管负责",
        "perms": [
            "order:write",
            "order:assign",
            "fulfillment:return",
            "fulfillment:sample",
            "customer:write",
            "customer:merge",
            "report:read",
            "org:read",
            "contract:write",
            "contract:approve",
        ],
    },
    {
        "role_code": "purchaser",
        "role_name": "采购员",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责供应商开发、报价维护、原料建档、采购合同与采购下单及退货发起；实物收货入库与库存操作由仓管负责，退货审批与索赔核销由财务/管理员负责",
        "perms": [
            "purchase:read",
            "purchase:write",
            "purchase:return",
            "claim:read",
            "claim:manage",
            "supplier:read",
            "supplier:write",
            "product:write",
            "contract:purchase_write",
        ],
    },
    {
        "role_code": "warehouse",
        "role_name": "仓管员",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责采购收货入库、批次效期锁库解锁、订单发货、退货质检回库及退供应商出库签收",
        "perms": [
            "inventory:write",
            "purchase:read",
            "purchase:receive",
            "purchase:return",
            "fulfillment:ship",
            "fulfillment:return",
            "fulfillment:sample",
        ],
    },
    {
        "role_code": "finance",
        "role_name": "财务",
        "data_scope": DataScope.COMPANY.value,
        "remark": "负责收退款登记、刷单费用结算、采购成本核对、采购退货审批、供应商索赔核销与全公司经营报表导出",
        "perms": [
            "finance:read",
            "finance:write",
            "report:read",
            "purchase:read",
            "purchase:return_approve",
            "claim:read",
            "claim:manage",
            "claim:settle",
            "supplier:read",
            "org:read",
            "contract:purchase_approve",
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
