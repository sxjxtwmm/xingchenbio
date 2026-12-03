"""Seed a realistic demo dataset into the local development database.

Usage (from ``xing_chen_bio_backend/``):

    .venv/bin/python scripts/seed_demo.py            # seed if tenant absent
    .venv/bin/python scripts/seed_demo.py --reset    # wipe tenant demo data, reseed

The script is intentionally standalone: it creates the tenant, RBAC, master data,
inventory batches, purchase orders, sales orders (with delivery / payment / refund
/ sample / brush-order flows) so that every page of the Vue admin console has data
to render.

Demo login: company code ``XC001`` / username ``admin`` / password from ``XC_DEMO_ADMIN_PASSWORD``
(if unset, a random strong password is generated and printed at the end).
"""

from __future__ import annotations

import argparse
import os
import random
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select

from app import create_app
from app.core.constants import (
    DELETED_AT_ZERO,
    CustomerLevel,
    CustomerType,
    DataScope,
    DeliveryStatus,
    DeliveryType,
    OrderStatus,
    OrderType,
    PlatformType,
    PurchaseStatus,
    QualityStatus,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SampleStatus,
)
from app.extensions import db
from app.models import (
    BrushOrderCost,
    Company,
    CompanyContact,
    Customer,
    CustomerShopRel,
    DeliveryItem,
    DeliveryNote,
    Employee,
    EmployeeShopCharge,
    InventoryBatch,
    InventoryLog,
    OrderInfo,
    OrderItem,
    OrderItemBatch,
    OrderPayment,
    Permission,
    Product,
    ProductSku,
    PurchaseOrder,
    PurchaseOrderItem,
    Refund,
    Role,
    RolePermission,
    SalesReturnItem,
    SalesReturnNote,
    SampleItem,
    SampleOrder,
    Shop,
    Supplier,
    SupplierQuote,
    UserAccount,
    UserRole,
    Warehouse,
)
from app.services.auth_service import AuthService
from scripts.init_dicts import seed_global_dicts

COMPANY_CODE = "XC001"
COMPANY_NAME = "星尘生物"
# 演示超管密码：优先读环境变量，否则每次随机生成强密码并在结束时打印，杜绝固定弱口令
ADMIN_PASSWORD = os.getenv("XC_DEMO_ADMIN_PASSWORD") or f"Xc{secrets.token_urlsafe(9)}9"

NOW = datetime.now().replace(microsecond=0)
TODAY = NOW.date()

RNG = random.Random(20261201)

# ---------------------------------------------------------------------------
# Static demo content
# ---------------------------------------------------------------------------

EMPLOYEES: list[tuple[str, str]] = [
    ("陈星辰", "13800138000"),
    ("李思远", "13800138001"),
    ("王梦琪", "13800138002"),
    ("赵文博", "13800138003"),
    ("孙雨桐", "13800138004"),
    ("周子涵", "13800138005"),
    ("吴嘉豪", "13800138006"),
    ("郑晓雯", "13800138007"),
]

# (username, password, employee_name, is_super_admin, data_scope, role_code)
USERS: list[tuple[str, str, str, int, str, str]] = [
    ("admin", ADMIN_PASSWORD, "陈星辰", 1, DataScope.COMPANY.value, "ADMIN"),
    ("lisiyuan", "sales123", "李思远", 0, DataScope.SHOP.value, "SALES"),
    ("wangmengqi", "sales123", "王梦琪", 0, DataScope.SHOP.value, "SALES"),
    ("wujiahao", "sales123", "吴嘉豪", 0, DataScope.SHOP.value, "SALES"),
    ("zhouzihan", "cs123", "周子涵", 0, DataScope.SHOP.value, "SALES"),
    ("zhaowenbo", "buyer123", "赵文博", 0, DataScope.COMPANY.value, "PURCHASER"),
    ("sunyutong", "wh123", "孙雨桐", 0, DataScope.COMPANY.value, "WAREHOUSE"),
    ("zhengxiaowen", "fin123", "郑晓雯", 0, DataScope.COMPANY.value, "FINANCE"),
]

PERMISSIONS: list[tuple[str, str, str, str]] = [
    ("report:view", "查看经营看板", "report", "view"),
    ("order:view", "查看销售订单", "order", "view"),
    ("order:create", "新建销售订单", "order", "create"),
    ("order:ship", "订单发货", "order", "ship"),
    ("order:finish", "订单完结", "order", "finish"),
    ("customer:view", "查看客户", "customer", "view"),
    ("customer:manage", "维护客户", "customer", "manage"),
    ("supplier:view", "查看供应商", "supplier", "view"),
    ("supplier:manage", "维护供应商与报价", "supplier", "manage"),
    ("product:view", "查看商品库", "product", "view"),
    ("product:manage", "维护商品库", "product", "manage"),
    ("inventory:view", "查看库存", "inventory", "view"),
    ("inventory:manage", "维护库存", "inventory", "manage"),
    ("purchase:view", "查看采购", "purchase", "view"),
    ("purchase:manage", "维护采购", "purchase", "manage"),
    ("finance:view", "查看财务流水", "finance", "view"),
    ("finance:manage", "维护财务流水", "finance", "manage"),
    ("org:manage", "维护组织与字典", "org", "manage"),
    ("system:manage", "维护账号权限", "system", "manage"),
]

# role_code: (role_name, data_scope, permission codes)
ROLES: dict[str, tuple[str, str, list[str]]] = {
    "ADMIN": ("系统管理员", DataScope.COMPANY.value, [p[0] for p in PERMISSIONS]),
    "SALES": (
        "销售专员",
        DataScope.SHOP.value,
        [
            "report:view",
            "order:view",
            "order:create",
            "order:finish",
            "customer:view",
            "customer:manage",
            "product:view",
            "inventory:view",
        ],
    ),
    "PURCHASER": (
        "采购专员",
        DataScope.COMPANY.value,
        ["product:view", "supplier:view", "purchase:view", "purchase:manage", "inventory:view"],
    ),
    "WAREHOUSE": (
        "仓储专员",
        DataScope.COMPANY.value,
        ["order:view", "order:ship", "inventory:view", "inventory:manage", "purchase:view"],
    ),
    "FINANCE": (
        "财务专员",
        DataScope.COMPANY.value,
        ["report:view", "order:view", "finance:view", "finance:manage"],
    ),
}

# (shop_name, platform, shop_url)
SHOPS: list[tuple[str, str, str]] = [
    ("星晨生物 1688 官方旗舰店", PlatformType.ALIBABA_1688.value, "https://shop1688.example.com/xc"),
    ("星晨生物天猫旗舰店", PlatformType.TMALL.value, "https://xingchen.tmall.com"),
    ("星晨生物抖音小店", PlatformType.DOUYIN.value, "https://douyin.example.com/xc"),
    ("华东线下大客户部", PlatformType.OFFLINE.value, ""),
    ("华南线下大客户部", PlatformType.OFFLINE.value, ""),
]

# (warehouse_code, warehouse_name, address, contact, phone)
WAREHOUSES: list[tuple[str, str, str, str, str]] = [
    ("WH-SH", "上海中心仓", "上海市浦东新区川沙路 1688 号 3 号库", "孙雨桐", "13800138004"),
    ("WH-GZ", "广州分仓", "广州市白云区太和镇物流园 8 栋", "孙雨桐", "13800138004"),
    ("WH-CD", "成都分仓", "成都市双流区空港物流园 3 号库", "孙雨桐", "13800138004"),
]

# (employee_name, shop_index, start_days_ago)
SHOP_CHARGES: list[tuple[str, int, int]] = [
    ("李思远", 0, 300),
    ("李思远", 3, 300),
    ("王梦琪", 1, 240),
    ("王梦琪", 2, 180),
    ("吴嘉豪", 4, 150),
    ("周子涵", 0, 120),
]

# (supplier_name, contact, phone, address, bank, account, credit_code, capital)
SUPPLIERS: list[tuple[str, str, str, str, str, str, str, str]] = [
    (
        "华东化工原料有限公司",
        "张建国",
        "13900139001",
        "江苏省苏州市吴中区经济开发区化工路 18 号",
        "中国工商银行苏州分行",
        "1102020009000123456",
        "91320506MA1X8K2P3A",
        "5000 万元",
    ),
    (
        "江南精细化工股份有限公司",
        "沈雅琴",
        "13900139002",
        "浙江省杭州市临平区精细化工园区 6 号",
        "中国建设银行杭州分行",
        "3305010009000876543",
        "91330110MA2B7R9L4C",
        "8000 万元",
    ),
    (
        "华南生物科技有限公司",
        "黄志强",
        "13900139003",
        "广东省广州市黄埔区科学城生物谷 12 栋",
        "招商银行广州分行",
        "1209050009000456789",
        "91440101MA5C2T8N6D",
        "3000 万元",
    ),
    (
        "齐鲁医药原料有限公司",
        "刘德海",
        "13900139004",
        "山东省济南市高新区药谷产业园 9 号",
        "中国银行济南分行",
        "3701010009000321654",
        "91370100MA3D5V7Q8E",
        "1.2 亿元",
    ),
    (
        "川渝植物提取有限公司",
        "杨春梅",
        "13900139005",
        "四川省成都市温江区海峡科技园 5 号",
        "农业银行成都分行",
        "5105010009000765432",
        "91510115MA6E9W3K5F",
        "1500 万元",
    ),
    (
        "长三角试剂供应有限公司",
        "徐立新",
        "13900139006",
        "上海市松江区新桥镇试剂产业园 2 号",
        "交通银行上海分行",
        "3106010009000987654",
        "91310117MA1F4Y6R7G",
        "2000 万元",
    ),
]

# Each product: name, alias, CAS, category, subcategory, source, SKU list
# SKU: (sku_code, package_size, purity, base_unit, aux_unit, conversion, color, cost)
PRODUCTS: list[dict] = [
    {
        "name": "食品级植酸",
        "alias": "植酸",
        "cas": "83-86-3",
        "category": "食品添加剂",
        "subcategory": "酸度调节剂",
        "source": "玉米发酵提取",
        "skus": [
            ("XC-FA-1001", "25kg/桶", "98.00", "kg", "桶", 25, "无色透明", "28.50"),
            ("XC-FA-1001S", "1kg/瓶", "98.00", "kg", "瓶", 1, "无色透明", "32.00"),
        ],
    },
    {
        "name": "维生素C（L-抗坏血酸）",
        "alias": "维C",
        "cas": "50-81-7",
        "category": "食品添加剂",
        "subcategory": "营养强化剂",
        "source": "合成",
        "skus": [("XC-FA-1002", "25kg/箱", "99.00", "kg", "箱", 25, "白色结晶", "26.00")],
    },
    {
        "name": "柠檬酸一水物",
        "alias": "柠檬酸",
        "cas": "5949-29-1",
        "category": "食品添加剂",
        "subcategory": "酸度调节剂",
        "source": "发酵法",
        "skus": [("XC-FA-1003", "25kg/袋", "99.50", "kg", "袋", 25, "白色粉末", "6.80")],
    },
    {
        "name": "芦荟提取物 100:1",
        "alias": "芦荟粉",
        "cas": "",
        "category": "植物提取物",
        "subcategory": "芦荟系列",
        "source": "云南元江种植基地",
        "skus": [("XC-PE-2001", "10kg/袋", None, "kg", "袋", 10, "淡黄色粉末", "85.00")],
    },
    {
        "name": "茶多酚 98%",
        "alias": "茶多酚",
        "cas": "84650-60-2",
        "category": "植物提取物",
        "subcategory": "茶叶提取",
        "source": "福建安溪茶园",
        "skus": [("XC-PE-2002", "5kg/袋", "98.00", "kg", "袋", 5, "淡黄色粉末", "120.00")],
    },
    {
        "name": "透明质酸钠",
        "alias": "玻尿酸钠",
        "cas": "9067-32-7",
        "category": "化妆品原料",
        "subcategory": "保湿剂",
        "source": "微生物发酵",
        "skus": [("XC-CO-3001", "1kg/瓶", "99.00", "kg", "瓶", 1, "白色粉末", "1450.00")],
    },
    {
        "name": "甘油葡糖苷",
        "alias": "甘油葡糖苷 50%",
        "cas": "",
        "category": "化妆品原料",
        "subcategory": "保湿剂",
        "source": "生物酶法",
        "skus": [("XC-CO-3002", "5kg/桶", "50.00", "kg", "桶", 5, "无色液体", "860.00")],
    },
    {
        "name": "对羟基苯乙酮",
        "alias": "HAP",
        "cas": "99-93-4",
        "category": "化妆品原料",
        "subcategory": "防腐剂",
        "source": "合成",
        "skus": [("XC-CO-3003", "25kg/桶", "99.00", "kg", "桶", 25, "白色结晶", "95.00")],
    },
    {
        "name": "阿莫西林中间体 6-APA",
        "alias": "6-APA",
        "cas": "551-16-6",
        "category": "医药中间体",
        "subcategory": "青霉素类",
        "source": "合成",
        "skus": [("XC-PH-4001", "25kg/桶", "99.00", "kg", "桶", 25, "白色粉末", "168.00")],
    },
    {
        "name": "布洛芬",
        "alias": "异丁苯丙酸",
        "cas": "15687-27-1",
        "category": "医药原料",
        "subcategory": "解热镇痛",
        "source": "合成",
        "skus": [("XC-PH-4002", "25kg/袋", "99.00", "kg", "袋", 25, "白色粉末", "88.00")],
    },
    {
        "name": "薄荷脑",
        "alias": "薄荷醇",
        "cas": "2216-51-5",
        "category": "香精香料",
        "subcategory": "天然香料",
        "source": "薄荷种植提取",
        "skus": [("XC-FL-5001", "25kg/桶", "99.00", "kg", "桶", 25, "白色晶体", "210.00")],
    },
    {
        "name": "乙基香兰素",
        "alias": "乙基香兰素",
        "cas": "121-32-4",
        "category": "香精香料",
        "subcategory": "合成香料",
        "source": "合成",
        "skus": [("XC-FL-5002", "25kg/袋", "99.00", "kg", "袋", 25, "白色结晶", "135.00")],
    },
]

# (customer_name, license_name, credit_code, contact, phone, level, customer_type)
CUSTOMERS: list[tuple[str, str, str, str, str, str, int]] = [
    ("杭州康源食品有限公司", "杭州康源食品有限公司", "91330106MA2GX1K9T", "沈立群", "13700137001", CustomerLevel.VIP.value, CustomerType.FACTORY.value),
    ("上海美研化妆品有限公司", "上海美研化妆品有限公司", "91310115MA1H7Y2W3U", "陆晓彤", "13700137002", CustomerLevel.SVIP.value, CustomerType.FACTORY.value),
    ("广州本草生物科技有限公司", "广州本草生物科技有限公司", "91440101MA5D8Q4R6V", "梁俊杰", "13700137003", CustomerLevel.VIP.value, CustomerType.FACTORY.value),
    ("苏州禾润医药有限公司", "苏州禾润医药有限公司", "91320594MA1W9E7T2X", "顾一凡", "13700137004", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    ("南京同仁堂健康产业有限公司", "南京同仁堂健康产业有限公司", "91320100MA1N3B5V8Y", "周礼", "13700137005", CustomerLevel.VIP.value, CustomerType.FACTORY.value),
    ("成都蜀香食品有限公司", "成都蜀香食品有限公司", "91510107MA6C4Z2A9Z", "罗小燕", "13700137006", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    ("北京华熙生物科技有限公司", "北京华熙生物科技有限公司", "91110108MA01T6K3B2", "谭雅文", "13700137007", CustomerLevel.SVIP.value, CustomerType.FACTORY.value),
    ("深圳兰亭化妆品有限公司", "深圳兰亭化妆品有限公司", "91440300MA5F2L8C4D", "何俊", "13700137008", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    ("青岛海大生物产业园", "青岛海大生物产业园有限公司", "91370212MA3R7M5E6F", "赵海涛", "13700137009", CustomerLevel.NORMAL.value, CustomerType.INDIVIDUAL.value),
    ("武汉同济医药有限公司", "武汉同济医药有限公司", "91420100MA4K9N2G7H", "余婉清", "13700137010", CustomerLevel.VIP.value, CustomerType.FACTORY.value),
    ("西安天美生物科技有限公司", "西安天美生物科技有限公司", "91610131MA6U8P4J9K", "马骁", "13700137011", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    ("厦门海沧香料有限公司", "厦门海沧香料有限公司", "91350200MA2Y5R7L1M", "林嘉怡", "13700137012", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    # 两个只打过样、尚未成交的潜在客户（用于让打样转化率更真实）
    ("杭州云栖生物科技有限公司", "杭州云栖生物科技有限公司", "91330106MA2H8K7L3N", "许文静", "13700137013", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
    ("合肥合美日化有限公司", "合肥合美日化有限公司", "91340100MA2R6T9P4Q", "方磊", "13700137014", CustomerLevel.NORMAL.value, CustomerType.FACTORY.value),
]

CUSTOMER_ADDRESSES = [
    "浙江省杭州市西湖区文三路 90 号东部软件园 6 幢",
    "上海市浦东新区张江路 88 号 2 号楼",
    "广东省广州市黄埔区科学城揽月路 3 号",
    "江苏省苏州市工业园区星湖街 218 号",
    "江苏省南京市建邺区江东中路 289 号",
    "四川省成都市高新区天府大道 666 号",
    "北京市海淀区中关村南大街 12 号",
    "广东省深圳市南山区科技园科苑路 15 号",
    "山东省青岛市崂山区松岭路 169 号",
    "湖北省武汉市东湖高新区光谷大道 77 号",
    "陕西省西安市高新区锦业路 69 号",
    "福建省厦门市海沧区新阳工业区 9 号",
]

# Purchase orders: (supplier_idx, warehouse_idx, days_ago, status, shipping_fee,
#                  items[(sku_idx, quantity, unit_price)])
PURCHASE_SPECS: list[tuple[int, int, int, int, str, list[tuple[int, int, str]]]] = [
    (0, 0, 78, PurchaseStatus.ALL_INBOUND.value, "120.00", [(0, 300, "28.50"), (3, 200, "85.00"), (4, 250, "120.00"), (5, 120, "1450.00")]),
    (1, 0, 62, PurchaseStatus.ALL_INBOUND.value, "80.00", [(1, 400, "26.00"), (2, 800, "6.80")]),
    (2, 1, 35, PurchaseStatus.PARTIAL_INBOUND.value, "60.00", [(6, 60, "860.00"), (7, 80, "95.00")]),
    (3, 0, 18, PurchaseStatus.PENDING_INBOUND.value, "70.00", [(8, 150, "168.00"), (9, 200, "88.00")]),
    (4, 2, 90, PurchaseStatus.ALL_INBOUND.value, "50.00", [(4, 150, "118.00"), (10, 100, "210.00")]),
    (5, 1, 24, PurchaseStatus.PARTIAL_INBOUND.value, "90.00", [(11, 300, "135.00"), (12, 200, "210.00")]),
    (2, 0, 6, PurchaseStatus.PENDING_INBOUND.value, "65.00", [(10, 120, "208.00"), (11, 150, "133.00"), (12, 100, "208.00")]),
    (1, 2, 44, PurchaseStatus.CANCELLED.value, "0.00", [(3, 100, "85.00")]),
]

LOGISTICS = ["顺丰速运", "京东物流", "中通快递", "德邦物流"]
PAY_METHODS = ["ALIPAY", "WECHAT", "BANK_TRANSFER"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def d2(value: object) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def d4(value: object) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"))


def dt_days_ago(days: int, hour: int = 10, minute: int = 0) -> datetime:
    return (NOW - timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)


class DocSeq:
    """Per-day document number generator (unique within a day/prefix)."""

    def __init__(self) -> None:
        self._counters: dict[tuple[str, str], int] = {}

    def next(self, prefix: str, when: datetime) -> str:
        day = when.strftime("%Y%m%d")
        key = (prefix, day)
        seq = self._counters.get(key, 0) + 1
        self._counters[key] = seq
        return f"{prefix}{day}{seq:04d}"


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------

TENANT_TABLES = [
    Refund,
    OrderPayment,
    BrushOrderCost,
    SalesReturnItem,
    SalesReturnNote,
    DeliveryItem,
    DeliveryNote,
    OrderItemBatch,
    OrderItem,
    SampleItem,
    SampleOrder,
    OrderInfo,
    InventoryLog,
    InventoryBatch,
    PurchaseOrderItem,
    PurchaseOrder,
    SupplierQuote,
    CustomerShopRel,
    CompanyContact,
    Customer,
    ProductSku,
    Product,
    Supplier,
    EmployeeShopCharge,
    Shop,
    Warehouse,
    UserRole,
    RolePermission,
    UserAccount,
    Role,
    Employee,
]


def reset_tenant(company_id: int) -> None:
    """Remove all tenant-scoped demo rows (child tables first, MySQL-safe)."""
    for model in TENANT_TABLES:
        db.session.execute(delete(model).where(model.company_id == company_id))
    db.session.execute(delete(Company).where(Company.id == company_id))
    db.session.commit()
    print(f"  - reset tenant id={company_id}")


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_demo(reset: bool = False) -> None:
    existing = db.session.scalars(
        select(Company).where(
            Company.company_code == COMPANY_CODE,
            Company.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if existing is not None:
        if not reset:
            print(f"Company {COMPANY_CODE} already exists (id={existing.id}); nothing to do.")
            print("Re-run with --reset to wipe tenant demo data and reseed.")
            return
        reset_tenant(existing.id)

    seq = DocSeq()

    # --- Tenant & RBAC -----------------------------------------------------
    company = Company(
        company_code=COMPANY_CODE,
        company_name=COMPANY_NAME,
        short_name="星晨生物",
        contact_person="陈星辰",
        contact_phone="13800138000",
        legal_person="陈星辰",
        address="上海市浦东新区张江高科技园区碧波路 690 号",
        tax_no="91310115MA1K4X8X2Y",
        status=1,
    )
    db.session.add(company)
    db.session.flush()
    cid = company.id

    employees: dict[str, Employee] = {}
    employee_rows: list[Employee] = []
    for name, phone in EMPLOYEES:
        emp = Employee(company_id=cid, name=name, phone=phone, status=1)
        db.session.add(emp)
        employee_rows.append(emp)
        employees[name] = emp
    db.session.flush()

    permission_map: dict[str, Permission] = {}
    for code, name, resource, action in PERMISSIONS:
        perm = db.session.scalars(
            select(Permission).where(Permission.perm_code == code)
        ).first()
        if perm is None:
            perm = Permission(perm_code=code, perm_name=name, resource=resource, action=action)
            db.session.add(perm)
        permission_map[code] = perm
    db.session.flush()

    role_map: dict[str, Role] = {}
    for role_code, (role_name, scope, _perm_codes) in ROLES.items():
        role = Role(
            company_id=cid,
            role_code=role_code,
            role_name=role_name,
            data_scope=scope,
            remark=f"{role_name}（演示数据）",
        )
        db.session.add(role)
        role_map[role_code] = role
    db.session.flush()

    for role_code, (_name, _scope, perm_codes) in ROLES.items():
        for code in perm_codes:
            db.session.add(
                RolePermission(
                    company_id=cid,
                    role_id=role_map[role_code].id,
                    permission_id=permission_map[code].id,
                )
            )

    user_map: dict[str, UserAccount] = {}
    for username, password, emp_name, is_super, scope, role_code in USERS:
        user = UserAccount(
            company_id=cid,
            username=username,
            employee_id=employees[emp_name].id,
            is_super_admin=is_super,
            data_scope=scope,
            status=1,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(company_id=cid, user_id=user.id, role_id=role_map[role_code].id))
        user_map[username] = user
    db.session.flush()

    # --- Organization ------------------------------------------------------
    shops: list[Shop] = []
    for shop_name, platform, url in SHOPS:
        shop = Shop(company_id=cid, shop_name=shop_name, platform=platform, shop_url=url, status=1)
        db.session.add(shop)
        shops.append(shop)
    db.session.flush()

    warehouses: list[Warehouse] = []
    for code, name, address, contact, phone in WAREHOUSES:
        wh = Warehouse(
            company_id=cid,
            warehouse_code=code,
            warehouse_name=name,
            address=address,
            contact=contact,
            phone=phone,
            is_enable=1,
            remark="演示仓库",
        )
        db.session.add(wh)
        warehouses.append(wh)
    db.session.flush()

    for emp_name, shop_idx, start_days in SHOP_CHARGES:
        db.session.add(
            EmployeeShopCharge(
                company_id=cid,
                employee_id=employees[emp_name].id,
                shop_id=shops[shop_idx].id,
                start_date=TODAY - timedelta(days=start_days),
                end_date=None,
                is_valid=1,
            )
        )
    db.session.flush()

    # --- Suppliers ---------------------------------------------------------
    suppliers: list[Supplier] = []
    for sup_name, contact, phone, address, bank, account, credit, capital in SUPPLIERS:
        supplier = Supplier(
            company_id=cid,
            supplier_name=sup_name,
            contact_person=contact,
            contact_phone=phone,
            address=address,
            bank_name=bank,
            bank_account=account,
            bank_cnaps="",
            credit_code=credit,
            registered_capital=capital,
            status=1,
        )
        db.session.add(supplier)
        suppliers.append(supplier)
    db.session.flush()

    for idx, supplier in enumerate(suppliers):
        db.session.add(
            CompanyContact(
                company_id=cid,
                rel_type="SUPPLIER",
                rel_id=supplier.id,
                contact_name=supplier.contact_person or "",
                contact_phone=supplier.contact_phone or "",
                position="业务经理",
                is_default=1 if idx % 2 == 0 else 0,
                remark="演示联系人",
            )
        )

    # --- Products & SKUs ---------------------------------------------------
    products: list[Product] = []
    skus: list[ProductSku] = []
    sku_meta: list[dict] = []  # {sku, product, cost, product_idx}
    for p_idx, spec in enumerate(PRODUCTS):
        product = Product(
            company_id=cid,
            product_name=spec["name"],
            product_alias=spec["alias"],
            source=spec["source"],
            mesh_size="",
            cas_no=spec["cas"],
            category=spec["category"],
            subcategory=spec["subcategory"],
            status=1,
        )
        db.session.add(product)
        products.append(product)
        db.session.flush()
        for sku_code, package, purity, base_unit, aux_unit, conv, color, cost in spec["skus"]:
            sku = ProductSku(
                company_id=cid,
                product_id=product.id,
                package_size=package,
                sku_code=sku_code,
                base_unit=base_unit,
                aux_unit=aux_unit,
                unit_conversion=Decimal(str(conv)),
                product_color=color,
                purity=Decimal(purity) if purity else None,
                status=1,
            )
            db.session.add(sku)
            skus.append(sku)
            sku_meta.append(
                {
                    "sku": sku,
                    "product": product,
                    "cost": d4(cost),
                    "product_idx": p_idx,
                }
            )
    db.session.flush()

    # Supplier quotes: primary supplier cycles, plus a secondary quote for some.
    for s_idx, meta in enumerate(sku_meta):
        sku = meta["sku"]
        primary = s_idx % len(suppliers)
        quote_date = TODAY - timedelta(days=20 + s_idx)
        db.session.add(
            SupplierQuote(
                company_id=cid,
                quote_no=seq.next("QT", dt_days_ago(20 + s_idx)),
                supplier_id=suppliers[primary].id,
                sku_id=sku.id,
                quote_price=meta["cost"],
                is_tax_included=1,
                min_order_qty=Decimal("5.0000"),
                quote_date=quote_date,
                valid_start_date=TODAY - timedelta(days=60),
                valid_end_date=TODAY + timedelta(days=300),
                status=1,
                remark="主供应商报价",
            )
        )
        if s_idx % 2 == 0:
            secondary = (primary + 1) % len(suppliers)
            db.session.add(
                SupplierQuote(
                    company_id=cid,
                    quote_no=seq.next("QT", dt_days_ago(18 + s_idx)),
                    supplier_id=suppliers[secondary].id,
                    sku_id=sku.id,
                    quote_price=(meta["cost"] * Decimal("1.03")).quantize(Decimal("0.0001")),
                    is_tax_included=1,
                    min_order_qty=Decimal("10.0000"),
                    quote_date=TODAY - timedelta(days=18 + s_idx),
                    valid_start_date=TODAY - timedelta(days=60),
                    valid_end_date=TODAY + timedelta(days=240),
                    status=1,
                    remark="备选供应商报价",
                )
            )
    db.session.flush()

    # --- Customers ---------------------------------------------------------
    customers: list[Customer] = []
    for idx, (name, license_name, credit, contact, phone, level, ctype) in enumerate(CUSTOMERS):
        customer = Customer(
            company_id=cid,
            customer_type=ctype,
            customer_name=name,
            license_name=license_name,
            credit_code=credit,
            contact_person=contact,
            phone=phone,
            level=level,
            order_count=0,
            status=1,
        )
        db.session.add(customer)
        customers.append(customer)
    db.session.flush()

    for idx, customer in enumerate(customers):
        db.session.add(
            CompanyContact(
                company_id=cid,
                rel_type="CUSTOMER",
                rel_id=customer.id,
                contact_name=customer.contact_person or "",
                contact_phone=customer.phone or "",
                position="采购经理" if idx % 3 else "供应链总监",
                is_default=1,
                remark="演示联系人",
            )
        )
        db.session.add(
            CustomerShopRel(
                company_id=cid,
                customer_id=customer.id,
                shop_id=shops[idx % len(shops)].id,
            )
        )

    # --- Purchase orders ---------------------------------------------------
    purchase_orders: list[PurchaseOrder] = []
    purchase_items: list[PurchaseOrderItem] = []
    po_for_sku: dict[int, tuple[PurchaseOrder, PurchaseOrderItem]] = {}
    for p_idx, (sup_idx, wh_idx, days, status, shipping, items) in enumerate(PURCHASE_SPECS):
        created = dt_days_ago(days, 10, 30)
        po = PurchaseOrder(
            company_id=cid,
            purchase_no=seq.next("PO", created),
            supplier_id=suppliers[sup_idx].id,
            warehouse_id=warehouses[wh_idx].id,
            employee_id=employees["赵文博"].id,
            shipping_fee=d2(shipping),
            status=status,
            expect_arrive_date=(created + timedelta(days=7)).date(),
            remark="演示采购单",
            created_at=created,
            updated_at=created,
        )
        db.session.add(po)
        db.session.flush()
        total = Decimal("0.00")
        for sku_idx, qty, unit in items:
            quantity = Decimal(str(qty))
            unit_price = d4(unit)
            total_price = (quantity * unit_price).quantize(Decimal("0.01"))
            if status == PurchaseStatus.ALL_INBOUND.value:
                inbound_qty = quantity
            elif status == PurchaseStatus.PARTIAL_INBOUND.value:
                inbound_qty = (quantity * Decimal("0.6")).quantize(Decimal("0.0001"))
            else:
                inbound_qty = Decimal("0.0000")
            item = PurchaseOrderItem(
                company_id=cid,
                purchase_id=po.id,
                sku_id=skus[sku_idx].id,
                quantity=quantity,
                unit_price=unit_price,
                total_price=total_price,
                inbound_qty=inbound_qty,
                remark="",
            )
            db.session.add(item)
            purchase_items.append(item)
            total += total_price
            if inbound_qty > 0 and sku_idx not in po_for_sku:
                po_for_sku[sku_idx] = (po, item)
        po.total_amount = total
        purchase_orders.append(po)
    db.session.flush()

    # --- Inventory batches -------------------------------------------------
    # Expiry offsets create a realistic mix: expired / within 30 / 60 / 90 days / long shelf life.
    expiry_offsets = [-12, 12, 28, 55, 75, 88, 180, 240, 300, 365, 420, 540, 660]
    batches: list[InventoryBatch] = []
    batch_by_sku: dict[int, InventoryBatch] = {}
    for s_idx, meta in enumerate(sku_meta):
        sku = meta["sku"]
        primary_supplier = suppliers[s_idx % len(suppliers)]
        wh = warehouses[s_idx % len(warehouses)]
        expire = TODAY + timedelta(days=expiry_offsets[s_idx % len(expiry_offsets)])
        production = expire - timedelta(days=730)
        po_link = po_for_sku.get(s_idx)
        qty = Decimal(str(800 + (s_idx * 137) % 2200))
        batch = InventoryBatch(
            company_id=cid,
            warehouse_id=wh.id,
            sku_id=sku.id,
            batch_no=seq.next("BAT", dt_days_ago(60 + s_idx)),
            supplier_id=po_link[0].supplier_id if po_link else primary_supplier.id,
            purchase_order_id=po_link[0].id if po_link else None,
            purchase_item_id=po_link[1].id if po_link else None,
            production_date=production,
            expire_date=expire,
            purchase_price=meta["cost"],
            stock_qty=qty,
            available_qty=qty,
            locked_qty=Decimal("0.0000"),
        )
        db.session.add(batch)
        batches.append(batch)
        batch_by_sku[s_idx] = batch

        # A second batch for the first few SKUs in another warehouse.
        if s_idx < 6:
            wh2 = warehouses[(s_idx + 1) % len(warehouses)]
            expire2 = TODAY + timedelta(days=200 + s_idx * 40)
            qty2 = Decimal(str(300 + s_idx * 55))
            batch2 = InventoryBatch(
                company_id=cid,
                warehouse_id=wh2.id,
                sku_id=sku.id,
                batch_no=seq.next("BAT", dt_days_ago(30 + s_idx)),
                supplier_id=primary_supplier.id,
                production_date=expire2 - timedelta(days=730),
                expire_date=expire2,
                purchase_price=meta["cost"],
                stock_qty=qty2,
                available_qty=qty2 - Decimal("50.0000"),
                locked_qty=Decimal("50.0000"),
            )
            db.session.add(batch2)
            batches.append(batch2)
    db.session.flush()

    # --- Customers get one shop relationship each (already) ---
    # --- Sales orders ------------------------------------------------------
    shop_owner = {
        0: "李思远",
        1: "王梦琪",
        2: "王梦琪",
        3: "李思远",
        4: "吴嘉豪",
    }
    shop_warehouse = {0: 0, 1: 0, 2: 1, 3: 2, 4: 1}
    # 前 12 个是已成交客户，最后 2 个是只打样未成交的潜在客户。
    order_customers = customers[:12]
    status_pool = (
        [OrderStatus.FINISHED.value] * 23
        + [OrderStatus.DELIVERED.value] * 10
        + [OrderStatus.PAID.value] * 8
        + [OrderStatus.PENDING.value] * 5
        + [OrderStatus.CANCELLED.value] * 3
    )
    RNG.shuffle(status_pool)

    orders: list[OrderInfo] = []
    order_items_map: dict[int, list[OrderItem]] = {}
    finished_orders: list[OrderInfo] = []
    delivered_orders: list[OrderInfo] = []

    def pick_batch(sku_idx: int) -> InventoryBatch | None:
        return batch_by_sku.get(sku_idx)

    for i, status in enumerate(status_pool):
        days_ago = RNG.randint(1, 89)
        created = dt_days_ago(days_ago, RNG.randint(9, 19), RNG.choice([0, 10, 20, 30, 40, 50]))
        shop_idx = RNG.randint(0, len(shops) - 1)
        shop = shops[shop_idx]
        customer = order_customers[RNG.randint(0, len(order_customers) - 1)]
        emp_name = shop_owner[shop_idx]
        platform = shop.platform
        platform_order_no = (
            f"{platform}{created:%Y%m%d}{i:05d}"
            if platform in {PlatformType.ALIBABA_1688.value, PlatformType.TMALL.value, PlatformType.DOUYIN.value}
            else ""
        )

        order = OrderInfo(
            company_id=cid,
            shop_id=shop.id,
            platform_order_no=platform_order_no,
            order_no=seq.next("ORD", created),
            order_type=OrderType.NORMAL.value,
            customer_id=customer.id,
            employee_id=employees[emp_name].id,
            consignee=customer.contact_person or "收货人",
            consignee_phone=customer.phone or "13800000000",
            consignee_address=CUSTOMER_ADDRESSES[RNG.randint(0, len(CUSTOMER_ADDRESSES) - 1)],
            pay_amount=Decimal("0.00"),
            order_status=status,
            pay_status=1 if status in {OrderStatus.PAID.value, OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value} else 0,
            is_exclude_stat=0,
            remark="演示订单",
            shipping_cost=Decimal("0.00"),
            created_at=created,
            updated_at=created,
        )
        db.session.add(order)
        db.session.flush()

        line_count = RNG.randint(1, 3)
        chosen = RNG.sample(range(len(sku_meta)), line_count)
        total = Decimal("0.00")
        items: list[OrderItem] = []
        for sku_idx in chosen:
            meta = sku_meta[sku_idx]
            qty = Decimal(str(RNG.choice([10, 20, 25, 50, 100, 150, 200, 300, 500])))
            unit_price = d4(meta["cost"] * Decimal(str(round(RNG.uniform(1.12, 1.45), 4))))
            total_price = (qty * unit_price).quantize(Decimal("0.01"))
            item = OrderItem(
                company_id=cid,
                order_id=order.id,
                sku_id=meta["sku"].id,
                quantity=qty,
                unit_price=unit_price,
                cost_price_snapshot=meta["cost"],
                cost_source="QUOTE",
                total_price=total_price,
            )
            db.session.add(item)
            items.append(item)
            total += total_price
        order_items_map[order.id] = items
        order.pay_amount = total

        if status in {OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value}:
            shipping = d2(RNG.choice([0, 15, 25, 35, 50]))
            order.shipping_cost = shipping
            order.delivery_time = created + timedelta(days=1, hours=2)
            if status == OrderStatus.FINISHED.value:
                order.finish_time = created + timedelta(days=3, hours=5)
            order.pay_time = created + timedelta(hours=RNG.randint(1, 6))

            delivery = DeliveryNote(
                company_id=cid,
                warehouse_id=warehouses[shop_warehouse[shop_idx]].id,
                shop_id=shop.id,
                delivery_no=seq.next("DN", created + timedelta(days=1)),
                order_id=order.id,
                logistics_company=RNG.choice(LOGISTICS),
                tracking_no=f"SF{created:%y%m%d}{1000 + i:04d}",
                shipping_cost=shipping,
                status=DeliveryStatus.SIGNED.value if status == OrderStatus.FINISHED.value else DeliveryStatus.SHIPPED.value,
                delivery_type=DeliveryType.SELF.value,
                supplier_id=None,
                remark="演示发货单",
                ship_time=created + timedelta(days=1),
                sign_time=created + timedelta(days=2) if status == OrderStatus.FINISHED.value else None,
            )
            db.session.add(delivery)
            db.session.flush()

            d_items: list[DeliveryItem] = []
            for item in items:
                d_item = DeliveryItem(
                    company_id=cid,
                    warehouse_id=delivery.warehouse_id,
                    shop_id=shop.id,
                    delivery_id=delivery.id,
                    order_item_id=item.id,
                    quantity=item.quantity,
                )
                db.session.add(d_item)
                d_items.append(d_item)
            db.session.flush()

            for item, d_item in zip(items, d_items):
                meta = next(m for m in sku_meta if m["sku"].id == item.sku_id)
                batch = pick_batch(sku_meta.index(meta))
                db.session.add(
                    OrderItemBatch(
                        company_id=cid,
                        shop_id=shop.id,
                        warehouse_id=delivery.warehouse_id,
                        order_item_id=item.id,
                        delivery_item_id=d_item.id,
                        batch_id=batch.id if batch else None,
                        quantity=item.quantity,
                        cost_price=item.cost_price_snapshot,
                    )
                )
            delivered_orders.append(order)
        if status == OrderStatus.FINISHED.value:
            finished_orders.append(order)

        if status in {OrderStatus.PAID.value, OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value}:
            pay_time = order.pay_time or created + timedelta(hours=2)
            db.session.add(
                OrderPayment(
                    company_id=cid,
                    pay_no=seq.next("PAY", pay_time),
                    order_id=order.id,
                    pay_amount=total,
                    pay_method=RNG.choice(PAY_METHODS),
                    pay_time=pay_time,
                    status=1,
                    third_party_no=f"TP{pay_time:%Y%m%d%H%M%S}{i:03d}",
                    remark="演示回款",
                )
            )
        if status == OrderStatus.CANCELLED.value:
            order.cancel_time = created + timedelta(hours=3)
        orders.append(order)
    db.session.flush()

    # --- Refunds & sales returns (against a few finished orders) -----------
    for idx, order in enumerate(RNG.sample(finished_orders, 3)):
        items = order_items_map[order.id]
        first = items[0]
        refund_time = (order.finish_time or NOW) + timedelta(days=1)
        return_note = SalesReturnNote(
            company_id=cid,
            warehouse_id=warehouses[idx % len(warehouses)].id,
            shop_id=order.shop_id,
            return_no=seq.next("RN", refund_time),
            order_id=order.id,
            customer_id=order.customer_id or customers[0].id,
            status=ReturnStatus.REFUNDED.value,
            logistics_company=RNG.choice(LOGISTICS),
            tracking_no=f"RT{refund_time:%y%m%d}{idx:04d}",
            return_reason="客户反馈批次颜色偏深",
            remark="演示退货",
        )
        db.session.add(return_note)
        db.session.flush()
        batch = pick_batch(sku_meta.index(next(m for m in sku_meta if m["sku"].id == first.sku_id)))
        db.session.add(
            SalesReturnItem(
                company_id=cid,
                warehouse_id=return_note.warehouse_id,
                return_id=return_note.id,
                order_item_id=first.id,
                batch_id=batch.id if batch else None,
                return_qty=Decimal("1.0000"),
                actual_qty=Decimal("1.0000"),
                return_type=ReturnType.RETURN_AND_REFUND.value,
                quality_status=QualityStatus.GOOD_RESTOCK.value,
            )
        )
        refund_amount = (order.pay_amount * Decimal("0.25")).quantize(Decimal("0.01"))
        db.session.add(
            Refund(
                company_id=cid,
                refund_no=seq.next("REF", refund_time),
                order_id=order.id,
                return_id=return_note.id,
                refund_amount=refund_amount,
                refund_method="ALIPAY",
                refund_time=refund_time,
                status=RefundStatus.SUCCESS.value,
                third_party_no=f"RF{refund_time:%Y%m%d%H%M%S}{idx:03d}",
                remark="演示退款",
            )
        )

    # --- Sample orders -----------------------------------------------------
    ordered_customer_ids = {o.customer_id for o in orders if o.customer_id}
    converted_pool = [c for c in customers if c.id in ordered_customer_ids]
    unconverted_pool = [c for c in customers if c.id not in ordered_customer_ids]
    sample_specs: list[tuple[Customer, str, int, str]] = []
    for idx in range(8):
        if idx < 4 and converted_pool:
            cust = converted_pool[idx % len(converted_pool)]
        elif unconverted_pool:
            cust = unconverted_pool[idx % len(unconverted_pool)]
        else:
            cust = customers[idx % len(customers)]
        status = [
            SampleStatus.FINISHED.value,
            SampleStatus.SHIPPED.value,
            SampleStatus.PROCESSING.value,
            SampleStatus.INIT.value,
        ][idx % 4]
        sample_specs.append((cust, status, RNG.randint(3, 60), "打样"))

    for idx, (cust, status, days_ago, remark) in enumerate(sample_specs):
        shop_idx = idx % len(shops)
        created = dt_days_ago(days_ago, 11, 0)
        sample = SampleOrder(
            company_id=cid,
            warehouse_id=warehouses[shop_warehouse[shop_idx]].id,
            shop_id=shops[shop_idx].id,
            sample_no=seq.next("SMP", created),
            customer_id=cust.id,
            employee_id=employees[shop_owner[shop_idx]].id,
            consignee=cust.contact_person or "样品收件人",
            consignee_phone=cust.phone or "13700000000",
            consignee_address=CUSTOMER_ADDRESSES[idx],
            status=status,
            sample_fee=d2(0 if idx % 3 else 50),
            shipping_fee=d2(0 if idx % 2 else 12),
            logistics_company=RNG.choice(LOGISTICS) if status in {SampleStatus.SHIPPED.value, SampleStatus.FINISHED.value} else "",
            tracking_no=f"SP{created:%y%m%d}{idx:04d}" if status in {SampleStatus.SHIPPED.value, SampleStatus.FINISHED.value} else "",
            remark=remark,
            created_at=created,
            updated_at=created,
        )
        db.session.add(sample)
        db.session.flush()
        meta = sku_meta[idx % len(sku_meta)]
        db.session.add(
            SampleItem(
                company_id=cid,
                shop_id=shops[shop_idx].id,
                sample_order_id=sample.id,
                sku_id=meta["sku"].id,
                batch_id=batch_by_sku[idx % len(sku_meta)].id,
                quantity=Decimal("1.0000"),
            )
        )

    # --- Brush orders (刷单) ------------------------------------------------
    for idx in range(3):
        created = dt_days_ago(20 + idx * 18, 15, 30)
        shop_idx = 1 + idx % 2
        customer = customers[(idx + 3) % len(customers)]
        order = OrderInfo(
            company_id=cid,
            shop_id=shops[shop_idx].id,
            platform_order_no=f"{shops[shop_idx].platform}{created:%Y%m%d}X{idx:04d}",
            order_no=seq.next("ORD", created),
            order_type=OrderType.BRUSH.value,
            customer_id=customer.id,
            employee_id=employees[shop_owner[shop_idx]].id,
            consignee="刷单收货人",
            consignee_phone="13800000000",
            consignee_address="浙江省杭州市余杭区仓前街道 1 号",
            pay_amount=Decimal(str(299 + idx * 150)),
            order_status=OrderStatus.FINISHED.value,
            pay_status=1,
            is_exclude_stat=1,
            remark="刷单运营订单",
            shipping_cost=Decimal("0.00"),
            created_at=created,
            updated_at=created,
            pay_time=created + timedelta(hours=1),
            finish_time=created + timedelta(days=2),
        )
        db.session.add(order)
        db.session.flush()
        meta = sku_meta[(idx * 4) % len(sku_meta)]
        db.session.add(
            OrderItem(
                company_id=cid,
                order_id=order.id,
                sku_id=meta["sku"].id,
                quantity=Decimal("1.0000"),
                unit_price=order.pay_amount,
                cost_price_snapshot=meta["cost"],
                cost_source="QUOTE",
                total_price=order.pay_amount,
            )
        )
        commission = d2(12 + idx * 6)
        shipping_cost = d2(8)
        db.session.add(
            BrushOrderCost(
                company_id=cid,
                shop_id=shops[shop_idx].id,
                order_id=order.id,
                principal_amount=order.pay_amount,
                commission_amount=commission,
                shipping_cost=shipping_cost,
                total_cost=(commission + shipping_cost).quantize(Decimal("0.01")),
                pay_status=1 if idx != 2 else 0,
                settled_time=created + timedelta(days=1) if idx != 2 else None,
                remark="刷单佣金与快递费",
            )
        )

    # --- Customer order counts --------------------------------------------
    for customer in customers:
        count = sum(
            1
            for o in orders
            if o.customer_id == customer.id
            and o.order_type != OrderType.BRUSH.value
            and o.order_status != OrderStatus.CANCELLED.value
        )
        customer.order_count = count

    # --- Inventory logs ----------------------------------------------------
    operator_id = user_map["admin"].employee_id
    for batch in batches:
        db.session.add(
            InventoryLog(
                company_id=cid,
                warehouse_id=batch.warehouse_id,
                batch_id=batch.id,
                sku_id=batch.sku_id,
                before_qty=Decimal("0.0000"),
                change_qty=batch.stock_qty,
                after_qty=batch.stock_qty,
                type="IN",
                ref_type="PURCHASE",
                ref_id=batch.purchase_order_id,
                operator_id=operator_id,
                remark="采购入库",
                created_at=batch.created_at or NOW,
            )
        )

    db.session.commit()

    # --- Summary -----------------------------------------------------------
    counts = {
        "company": db.session.scalar(select(func.count(Company.id))),
        "employees": db.session.scalar(select(func.count(Employee.id))),
        "users": db.session.scalar(select(func.count(UserAccount.id))),
        "shops": db.session.scalar(select(func.count(Shop.id))),
        "warehouses": db.session.scalar(select(func.count(Warehouse.id))),
        "suppliers": db.session.scalar(select(func.count(Supplier.id))),
        "customers": db.session.scalar(select(func.count(Customer.id))),
        "products": db.session.scalar(select(func.count(Product.id))),
        "skus": db.session.scalar(select(func.count(ProductSku.id))),
        "quotes": db.session.scalar(select(func.count(SupplierQuote.id))),
        "batches": db.session.scalar(select(func.count(InventoryBatch.id))),
        "purchase_orders": db.session.scalar(select(func.count(PurchaseOrder.id))),
        "sales_orders": db.session.scalar(select(func.count(OrderInfo.id))),
        "order_items": db.session.scalar(select(func.count(OrderItem.id))),
        "payments": db.session.scalar(select(func.count(OrderPayment.id))),
        "deliveries": db.session.scalar(select(func.count(DeliveryNote.id))),
        "refunds": db.session.scalar(select(func.count(Refund.id))),
        "samples": db.session.scalar(select(func.count(SampleOrder.id))),
        "brush_costs": db.session.scalar(select(func.count(BrushOrderCost.id))),
        "inventory_logs": db.session.scalar(select(func.count(InventoryLog.id))),
    }
    print(f"Seeded demo tenant {COMPANY_CODE} (company_id={cid}):")
    for key, value in counts.items():
        print(f"  {key:16s} {value}")
    print(f"Login: {COMPANY_CODE} / admin / {ADMIN_PASSWORD}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo data for the XingChen ERP dev database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing tenant demo data and reseed from scratch.",
    )
    args = parser.parse_args()

    app = create_app("development")
    with app.app_context():
        db.create_all()
        seed_global_dicts()
        seed_demo(reset=args.reset)


if __name__ == "__main__":
    main()
