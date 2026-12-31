"""Global constants and enumerations strictly aligned with xing_chen_bio MySQL DDL."""

from __future__ import annotations

from datetime import datetime
from enum import IntEnum, StrEnum

# Soft-delete sentinel matching MySQL `deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'`
DELETED_AT_ZERO = datetime(1970, 1, 1, 0, 0, 0)

DEFAULT_PAGE = 1
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 200


class OrderStatus(StrEnum):
    PAID = "PAID"  # 已付款（成交报单）
    PARTIAL_DELIVERED = "PARTIAL_DELIVERED"  # 部分发货（含不再发货的尾差，可完结）
    DELIVERED = "DELIVERED"  # 已发货
    FINISHED = "FINISHED"  # 已完结
    CANCELLED = "CANCELLED"  # 已取消


class OrderType(StrEnum):
    NORMAL = "NORMAL"  # 正常订单
    BRUSH = "BRUSH"  # 刷单


class OrderItemType(StrEnum):
    NORMAL = "NORMAL"  # 正常销售行
    GIFT = "GIFT"  # 随货赠品（成交搭赠，同单同包裹出库，0 元）
    SAMPLE = "SAMPLE"  # 随单样品（成交时随货寄出的小样，0 元；无成交的独立寄样走样品单模块）
    COMP = "COMP"  # 客诉赔偿/补发（0 元）


class OrderChannel(StrEnum):
    ONLINE = "ONLINE"  # 线上订单（订单号直接使用线上订单号）
    OFFLINE = "OFFLINE"  # 线下订单（系统自动生成订单号）


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"  # 待发货
    SHIPPED = "SHIPPED"  # 已发货
    SIGNED = "SIGNED"  # 已签收


class DeliveryType(StrEnum):
    SELF = "SELF"  # 自仓发货
    DROP_SHIP = "DROP_SHIP"  # 供应商代发


class LogisticsCompany(StrEnum):
    SF = "顺丰速运"
    JD = "京东快递"
    DEPPON = "德邦快递"
    ANE = "安能物流"
    ZTO_EXPRESS = "中通速运"
    ZTO_FREIGHT = "中通快运"


class LogisticsTransitState(StrEnum):
    UNKNOWN = "UNKNOWN"  # 待获取路由
    PENDING_PICKUP = "PENDING_PICKUP"  # 已揽收
    IN_TRANSIT = "IN_TRANSIT"  # 运输中
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"  # 派送中
    SIGNED = "SIGNED"  # 已签收
    EXCEPTION = "EXCEPTION"  # 物流异常
    RETURNED = "RETURNED"  # 已退回


LOGISTICS_TERMINAL_STATES: frozenset[str] = frozenset(
    {
        LogisticsTransitState.SIGNED.value,
        LogisticsTransitState.RETURNED.value,
    }
)


class LogisticsSubscribeStatus(StrEnum):
    NONE = "NONE"
    SUBSCRIBED = "SUBSCRIBED"
    FAILED = "FAILED"


class InventoryLogType(StrEnum):
    IN = "IN"  # 入库
    OUT = "OUT"  # 出库
    LOCK = "LOCK"  # 锁定
    UNLOCK = "UNLOCK"  # 解锁
    RETURN = "RETURN"  # 退货回库


class InventoryRefType(StrEnum):
    ORDER = "ORDER"
    PURCHASE = "PURCHASE"
    RETURN = "RETURN"
    SAMPLE = "SAMPLE"
    SCRAP = "SCRAP"
    QUALITY_HOLD = "QUALITY_HOLD"  # 质检/待复核批次锁定冻结（非订单预占）
    PURCHASE_RETURN = "PURCHASE_RETURN"  # 退供应商出库
    TRANSFER = "TRANSFER"  # 调拨入库
    PRODUCTION = "PRODUCTION"  # 生产投料回库


class InboundType(StrEnum):
    """入库类型码：CG采购 / XT调拨 / TH退货 / SC生产投料回库."""

    CG = "CG"  # 采购入库
    XT = "XT"  # 调拨入库
    TH = "TH"  # 退货入库
    SC = "SC"  # 生产投料回库


class PurchaseStatus(IntEnum):
    PENDING_INBOUND = 1  # 待入库
    PARTIAL_INBOUND = 2  # 部分入库
    ALL_INBOUND = 3  # 全部入库
    CANCELLED = 4  # 已取消


class PurchaseReturnStatus(StrEnum):
    """退供应商单状态机：待审批 -> 已批准 -> 已出库 -> 供应商签收 -> 已结案。"""

    PENDING_APPROVAL = "PENDING_APPROVAL"  # 待审批
    APPROVED = "APPROVED"  # 已批准，待出库
    REJECTED = "REJECTED"  # 审批驳回
    SHIPPED = "SHIPPED"  # 已出库退供，待供应商签收
    RECEIVED = "RECEIVED"  # 供应商已签收
    CLOSED = "CLOSED"  # 已结案
    CANCELLED = "CANCELLED"  # 已取消（仅出库前可取消）


class SupplierClaimType(StrEnum):
    DEDUCT = "DEDUCT"  # 货款抵扣（冲减应付）
    CASH = "CASH"  # 现金/转账赔偿
    OTHER = "OTHER"  # 其他（补发、红冲等）


class SupplierClaimStatus(StrEnum):
    OPEN = "OPEN"  # 待核销
    PARTIAL = "PARTIAL"  # 部分核销
    SETTLED = "SETTLED"  # 已核销
    CANCELLED = "CANCELLED"  # 已作废


class ClaimSettleMethod(StrEnum):
    PURCHASE_DEDUCT = "PURCHASE_DEDUCT"  # 抵应付货款（关联采购单/对账单）
    CASH_RECEIVED = "CASH_RECEIVED"  # 已收到赔偿款
    CREDIT_OFFSET = "CREDIT_OFFSET"  # 红冲/贷项或其他冲销


class ReturnStatus(StrEnum):
    APPLY = "APPLY"  # 申请中
    RECEIVED = "RECEIVED"  # 已签收
    STORED = "STORED"  # 已入库
    REFUNDED = "REFUNDED"  # 已退款
    REJECTED = "REJECTED"  # 已拒绝


class ReturnType(IntEnum):
    RETURN_AND_REFUND = 1  # 退货退款
    REFUND_ONLY = 2  # 仅退款


class QualityStatus(IntEnum):
    GOOD_RESTOCK = 1  # 良品回库
    DEFECT_QUARANTINE = 2  # 次品隔离
    SCRAP = 3  # 报损销毁
    EXPIRED_QUARANTINE = 4  # 过期隔离（原批次已过期，不可售）


class SampleStatus(StrEnum):
    INIT = "INIT"  # 待处理
    PROCESSING = "PROCESSING"  # 制作中
    SHIPPED = "SHIPPED"  # 已寄出
    FINISHED = "FINISHED"  # 已完成
    CANCELLED = "CANCELLED"  # 已取消


class OrderPayStatus(IntEnum):
    UNPAID = 0
    PAID = 1


class SettlementType(StrEnum):
    PREPAID = "PREPAID"  # 现结
    MONTHLY = "MONTHLY"  # 月结


class StatementStatus(StrEnum):
    DRAFT = "DRAFT"  # 待对账
    CONFIRMED = "CONFIRMED"  # 已确认
    PARTIAL = "PARTIAL"  # 部分回款
    SETTLED = "SETTLED"  # 已结清


class PaymentRecordStatus(IntEnum):
    PENDING = 0  # 待支付
    SUCCESS = 1  # 支付成功
    FAIL = 2  # 支付失败


class RefundStatus(StrEnum):
    PROCESSING = "PROCESSING"
    PENDING = "PENDING"      # 大额退款待审批（P2-5 审核状态机），尚未入账
    SUCCESS = "SUCCESS"
    FAIL = "FAIL"
    REJECTED = "REJECTED"    # 审核驳回（退款审核流，P2-5）


class RefundKind(StrEnum):
    """退款性质（P3-7）：区分退数量类与差价/赔偿类，便于财务分类与可发量口径核对。

    本期可发数量仍由退货/仅退款单明细数量驱动；差价、赔偿类退款不关联退数量退货行，
    因而不会占用订单可发数量。后续若把数量落到退款单，再按本枚举切换占用聚合口径。
    """

    RETURN_GOODS = "RETURN_GOODS"        # 退货退款（实物退回）
    REFUND_ONLY_QTY = "REFUND_ONLY_QTY"  # 仅退款且对应数量不再发货（货不退回）
    PRICE_DIFF = "PRICE_DIFF"            # 差价/折让/降价补偿（不涉及数量）
    COMPENSATION = "COMPENSATION"        # 赔偿/违约金/客诉补偿（不涉及数量）
    BAD_DEBT = "BAD_DEBT"                # 坏账/无法收回核销（不涉及数量、不退现金）
    OTHER = "OTHER"                      # 其他/历史无法判定


# 允许人工登记为“应收贷项调整”（不退现金、直接冲减未收应收）的退款性质。
# 退货数量类必须走退货/质检流程，不在此列。
RECEIVABLE_ADJUSTMENT_KINDS: tuple["RefundKind", ...] = (
    RefundKind.PRICE_DIFF,
    RefundKind.COMPENSATION,
    RefundKind.BAD_DEBT,
    RefundKind.OTHER,
)


CREDIT_MEMO_METHOD = "credit_memo"  # 月结挂账退货自动应收冲减（贷项调整）


class CustomerType(IntEnum):
    FACTORY = 1  # 工厂客户
    INDIVIDUAL = 2  # 个人客户
    PUBLIC_POOL = 3  # 公海客户


class CustomerLevel(StrEnum):
    NORMAL = "NORMAL"
    VIP = "VIP"
    SVIP = "SVIP"


class FollowUpType(StrEnum):
    PHONE = "PHONE"  # 电话沟通
    WECHAT = "WECHAT"  # 微信/企微沟通
    QUOTE = "QUOTE"  # 报价跟进
    SAMPLE = "SAMPLE"  # 寄样/打样跟进
    VISIT = "VISIT"  # 上门拜访
    PAYMENT = "PAYMENT"  # 催款/对账
    OTHER = "OTHER"  # 其他


class CustomerFollowStage(StrEnum):
    LEAD = "LEAD"  # 新线索
    CONTACTING = "CONTACTING"  # 需求沟通
    QUOTED = "QUOTED"  # 已报价
    SAMPLING = "SAMPLING"  # 打样跟进
    NEGOTIATING = "NEGOTIATING"  # 商务洽谈
    WON = "WON"  # 已成交
    LOST = "LOST"  # 暂缓/流失


class FollowUpLostReason(StrEnum):
    PRICE = "PRICE"  # 价格偏高/无价格优势
    SPEC_MISMATCH = "SPEC_MISMATCH"  # 规格/指标不匹配
    SAMPLE_FAIL = "SAMPLE_FAIL"  # 试样未通过
    COMPETITOR = "COMPETITOR"  # 选用竞品供应商
    BUDGET_DELAY = "BUDGET_DELAY"  # 项目暂缓/无预算
    NO_RESPONSE = "NO_RESPONSE"  # 长期失联/无回复
    OTHER = "OTHER"  # 其他原因


FOLLOW_STAGE_RANK: dict[str, int] = {
    CustomerFollowStage.LOST.value: 0,
    CustomerFollowStage.LEAD.value: 1,
    CustomerFollowStage.CONTACTING.value: 2,
    CustomerFollowStage.QUOTED.value: 3,
    CustomerFollowStage.SAMPLING.value: 4,
    CustomerFollowStage.NEGOTIATING.value: 5,
    CustomerFollowStage.WON.value: 6,
}


class TaxpayerType(StrEnum):
    GENERAL = "GENERAL"  # 一般纳税人
    SMALL_SCALE = "SMALL_SCALE"  # 小规模纳税人


class EmployeeGender(StrEnum):
    MALE = "男"
    FEMALE = "女"


class ContactRelType(StrEnum):
    CUSTOMER = "CUSTOMER"
    SUPPLIER = "SUPPLIER"


class PlatformType(StrEnum):
    ALIBABA_1688 = "1688"
    TMALL = "TMALL"
    DOUYIN = "DOUYIN"
    OFFLINE = "OFFLINE"


class DataScope(StrEnum):
    SELF = "SELF"  # 仅本人数据
    SHOP = "SHOP"  # 本店铺数据
    COMPANY = "COMPANY"  # 全公司数据


class DocPrefix(StrEnum):
    ORDER = "ORD"
    PURCHASE = "PO"
    DELIVERY = "DN"
    RETURN = "RN"
    SAMPLE = "SMP"
    PAYMENT = "PAY"
    REFUND = "REF"
    CREDIT_MEMO = "CM"
    STATEMENT = "ST"
    QUOTE = "QT"
    BATCH = "BAT"
    PURCHASE_RETURN = "PR"
    SUPPLIER_CLAIM = "CLM"
    SALES_CONTRACT = "SC"
    PURCHASE_CONTRACT = "PC"


class ContractDirection(StrEnum):
    SALES = "SALES"  # 销售合同
    PURCHASE = "PURCHASE"  # 采购合同


class ContractType(StrEnum):
    SPOT = "SPOT"  # 现货单次合同
    MONTHLY = "MONTHLY"  # 月结合同
    FRAMEWORK = "FRAMEWORK"  # 年度框架协议


class ContractStatus(StrEnum):
    DRAFT = "DRAFT"  # 草稿
    PENDING_REVIEW = "PENDING_REVIEW"  # 待审核
    APPROVED = "APPROVED"  # 已定稿
    SENT = "SENT"  # 已发对方
    SIGNED = "SIGNED"  # 已双签
    EXECUTING = "EXECUTING"  # 执行中
    COMPLETED = "COMPLETED"  # 已履约完成
    VOIDED = "VOIDED"  # 已作废
    EXPIRED = "EXPIRED"  # 已过期


class ContractTaxMode(StrEnum):
    TAX_INCLUDED_13 = "TAX_INCLUDED_13"  # 含税 13% 专票
    TAX_INCLUDED_3 = "TAX_INCLUDED_3"  # 含税 3% 普票/专票
    TAX_INCLUDED_1 = "TAX_INCLUDED_1"  # 含税 1% 小规模
    TAX_EXCLUDED = "TAX_EXCLUDED"  # 未税


class ContractFreightPayer(StrEnum):
    SELLER = "SELLER"  # 卖方承担（包邮）
    BUYER = "BUYER"  # 买方承担
    COLLECT = "COLLECT"  # 物流到付


class ContractSettlementType(StrEnum):
    PREPAID = "PREPAID"  # 款到发货 / 现结
    MONTHLY = "MONTHLY"  # 月结
    DEPOSIT_BALANCE = "DEPOSIT_BALANCE"  # 定金 + 尾款


CONTRACT_TRANSITIONS: dict[str, frozenset[str]] = {
    ContractStatus.DRAFT.value: frozenset(
        {
            ContractStatus.PENDING_REVIEW.value,
            ContractStatus.APPROVED.value,
            ContractStatus.VOIDED.value,
        }
    ),
    ContractStatus.PENDING_REVIEW.value: frozenset(
        {
            ContractStatus.APPROVED.value,
            ContractStatus.DRAFT.value,
            ContractStatus.VOIDED.value,
        }
    ),
    ContractStatus.APPROVED.value: frozenset(
        {
            ContractStatus.SENT.value,
            ContractStatus.SIGNED.value,
            ContractStatus.EXECUTING.value,
            ContractStatus.VOIDED.value,
            ContractStatus.EXPIRED.value,
        }
    ),
    ContractStatus.SENT.value: frozenset(
        {
            ContractStatus.SIGNED.value,
            ContractStatus.EXECUTING.value,
            ContractStatus.VOIDED.value,
            ContractStatus.EXPIRED.value,
        }
    ),
    ContractStatus.SIGNED.value: frozenset(
        {
            ContractStatus.EXECUTING.value,
            ContractStatus.COMPLETED.value,
            ContractStatus.VOIDED.value,
            ContractStatus.EXPIRED.value,
        }
    ),
    ContractStatus.EXECUTING.value: frozenset(
        {
            ContractStatus.COMPLETED.value,
        }
    ),
    ContractStatus.COMPLETED.value: frozenset(),
    ContractStatus.VOIDED.value: frozenset(),
    ContractStatus.EXPIRED.value: frozenset(),
}
