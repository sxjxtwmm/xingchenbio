from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from app.core.constants import (
    ContractDirection,
    ContractSettlementType,
    ContractTaxMode,
    ContractType,
)

_CN_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_CN_POS_UNITS = ("仟", "佰", "拾", "")
_CN_SECTION_UNITS = ("", "万", "亿", "兆")

_TAX_MODE_RATES: dict[str, Decimal] = {
    ContractTaxMode.TAX_INCLUDED_13.value: Decimal("13.00"),
    ContractTaxMode.TAX_INCLUDED_3.value: Decimal("3.00"),
    ContractTaxMode.TAX_INCLUDED_1.value: Decimal("1.00"),
    ContractTaxMode.TAX_EXCLUDED.value: Decimal("0.00"),
}

_ALLOWED_SCAN_EXT_MIME: dict[str, tuple[str, str]] = {
    ".pdf": (".pdf", "application/pdf"),
    ".png": (".png", "image/png"),
    ".jpg": (".jpg", "image/jpeg"),
    ".jpeg": (".jpg", "image/jpeg"),
    ".webp": (".webp", "image/webp"),
}


def amount_to_cny_upper(amount: Decimal | int | float | str) -> str:
    try:
        dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"无效的金额: {amount!r}") from exc
    if dec < Decimal("0.00"):
        raise ValueError("人民币大写金额不能为负数")

    total_fen = int((dec * 100).to_integral_value(rounding=ROUND_HALF_UP))
    if total_fen == 0:
        return "零元整"

    int_part, frac_part = divmod(total_fen, 100)
    jiao, fen = divmod(frac_part, 10)

    parts: list[str] = []
    if int_part > 0:
        groups: list[int] = []
        n = int_part
        while n > 0:
            groups.append(n % 10000)
            n //= 10000
        if len(groups) > len(_CN_SECTION_UNITS):
            raise ValueError("金额超出人民币大写支持范围")

        emitted_any = False
        pending_zero = False
        for sec_idx in range(len(groups) - 1, -1, -1):
            g = groups[sec_idx]
            if g == 0:
                if emitted_any:
                    pending_zero = True
                continue

            digits = (
                (g // 1000) % 10,
                (g // 100) % 10,
                (g // 10) % 10,
                g % 10,
            )
            if emitted_any and (pending_zero or digits[0] == 0):
                parts.append("零")
            pending_zero = False

            inner_emitted = False
            inner_zero = False
            for d, unit in zip(digits, _CN_POS_UNITS):
                if d == 0:
                    if inner_emitted:
                        inner_zero = True
                else:
                    if inner_zero:
                        parts.append("零")
                        inner_zero = False
                    parts.append(f"{_CN_DIGITS[d]}{unit}")
                    inner_emitted = True

            parts.append(_CN_SECTION_UNITS[sec_idx])
            emitted_any = True

        parts.append("元")

    if jiao == 0 and fen == 0:
        parts.append("整")
    elif jiao > 0 and fen == 0:
        parts.append(f"{_CN_DIGITS[jiao]}角")
    elif jiao == 0 and fen > 0:
        if int_part > 0:
            parts.append("零")
        parts.append(f"{_CN_DIGITS[fen]}分")
    else:
        parts.append(f"{_CN_DIGITS[jiao]}角{_CN_DIGITS[fen]}分")

    return "".join(parts)


def tax_rate_for_mode(tax_mode: str, custom_rate: Decimal | None = None) -> Decimal:
    mode = str(tax_mode or "").strip()
    if mode not in _TAX_MODE_RATES:
        raise ValueError(f"不支持的含税模式: {tax_mode}")
    if mode == ContractTaxMode.TAX_EXCLUDED.value:
        return Decimal("0.00")
    if custom_rate is not None:
        rate = Decimal(str(custom_rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if rate < Decimal("0.00") or rate > Decimal("100.00"):
            raise ValueError("税率必须在 0 到 100 之间")
        return rate
    return _TAX_MODE_RATES[mode]


def compute_contract_totals(
    items: Iterable[Mapping[str, Any] | Any],
) -> tuple[Decimal, Decimal, str]:
    total_qty = Decimal("0.0000")
    total_amount = Decimal("0.00")
    for it in items:
        if isinstance(it, Mapping):
            raw_qty = it["quantity"]
            raw_price = it["unit_price"]
        else:
            raw_qty = it.quantity
            raw_price = it.unit_price
        qty = Decimal(str(raw_qty)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        price = Decimal(str(raw_price)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if qty <= Decimal("0"):
            raise ValueError("合同明细数量必须大于 0")
        if price < Decimal("0"):
            raise ValueError("合同明细单价不能为负数")
        line_amount = (qty * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_qty += qty
        total_amount += line_amount

    total_qty = total_qty.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    total_amount = total_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return total_qty, total_amount, amount_to_cny_upper(total_amount)


def _normalize_clauses(clauses: Iterable[Mapping[str, Any] | Any] | None) -> list[tuple[str, str]]:
    if not clauses:
        return []
    normalized: list[tuple[str, str]] = []
    for c in clauses:
        if isinstance(c, Mapping):
            title = str(c.get("title") or "").strip()
            body = str(c.get("body") or "").strip()
        else:
            title = str(getattr(c, "title", "") or "").strip()
            body = str(getattr(c, "body", "") or "").strip()
        normalized.append((title, body))
    return normalized


def clauses_differ_from_template(
    clauses: Iterable[Mapping[str, Any] | Any] | None,
    template_clauses: Iterable[Mapping[str, Any] | Any] | None,
) -> bool:
    return _normalize_clauses(clauses) != _normalize_clauses(template_clauses)


def evaluate_approval_reasons(
    *,
    direction: str,
    settlement_type: str,
    total_amount: Decimal,
    clauses_modified: bool,
    approval_threshold: Decimal | None,
    customer_credit_limit: Decimal | None = None,
    customer_unpaid: Decimal | None = None,
) -> list[str]:
    reasons: list[str] = []
    amt = Decimal(str(total_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if clauses_modified:
        reasons.append("修改了标准模板条款")

    if str(settlement_type) == ContractSettlementType.MONTHLY.value:
        reasons.append("采用月结结算方式")

    if approval_threshold is not None:
        threshold = Decimal(str(approval_threshold)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if threshold > Decimal("0.00") and amt > threshold:
            reasons.append(
                f"合同金额 ¥{amt:.2f} 超过免审阈值 ¥{threshold:.2f}"
            )

    if (
        str(direction) == ContractDirection.SALES.value
        and str(settlement_type) == ContractSettlementType.MONTHLY.value
        and customer_credit_limit is not None
    ):
        limit = Decimal(str(customer_credit_limit)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        unpaid = Decimal(str(customer_unpaid or Decimal("0.00"))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if limit > Decimal("0.00") and (unpaid + amt) > limit:
            projected = (unpaid + amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            reasons.append(
                f"月结合同叠加客户未结欠款（¥{projected:.2f}）超出授信额度（¥{limit:.2f}）"
            )

    return reasons


def validate_signed_scan_bytes(
    filename: str,
    data: bytes,
    max_bytes: int,
) -> tuple[str, str]:
    if not filename or not filename.strip():
        raise ValueError("文件名不能为空")
    if not data:
        raise ValueError("上传文件内容不能为空")
    if len(data) > max_bytes:
        max_mb = max_bytes / (1024 * 1024)
        raise ValueError(f"文件大小超过上限（最大 {max_mb:g} MB）")

    ext = Path(filename.strip()).suffix.lower()
    if ext not in _ALLOWED_SCAN_EXT_MIME:
        raise ValueError("仅支持上传 PDF、PNG、JPG、WEBP 格式的签章扫描件")

    safe_ext, mime = _ALLOWED_SCAN_EXT_MIME[ext]
    if safe_ext == ".pdf":
        matched = data.startswith(b"%PDF-")
    elif safe_ext == ".png":
        matched = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif safe_ext == ".jpg":
        matched = data.startswith(b"\xff\xd8\xff")
    elif safe_ext == ".webp":
        matched = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    else:
        matched = False

    if not matched:
        raise ValueError("文件内容与扩展名不匹配，请上传真实的 PDF 或图片扫描件")

    return safe_ext, mime


BUILTIN_CONTRACT_TEMPLATES: list[dict[str, Any]] = [
    {
        "template_code": "SALES_SPOT_PREPAID",
        "template_name": "标准现货销售合同（款到发货）",
        "direction": ContractDirection.SALES.value,
        "contract_type": ContractType.SPOT.value,
        "title_text": "植物提取物及生物原料购销合同",
        "default_tax_mode": ContractTaxMode.TAX_INCLUDED_13.value,
        "is_default": 1,
        "clauses": [
            {
                "title": "一、质量标准与COA检验验收",
                "body": "卖方所供植物提取物及生物原料应符合本合同约定的含量、目数、外观及理化微生物指标，每批随货附带出厂检验报告（COA）。买方应在签收后按本合同约定指标及国家或行业通行检测方法（HPLC/UV/TLC等）进行复检。",
            },
            {
                "title": "二、包装规格、交付方式与风险转移",
                "body": "常规采用双层食品级聚乙烯内袋加铝箔袋或纸板桶密封包装，外包装标明品名、规格、批号、净重、生产日期及保质期。货物交付买方指定收货地址并经签收后，毁损灭失风险转移至买方。",
            },
            {
                "title": "三、结算方式与发票开具",
                "body": "本合同采用款到发货方式结算。买方将全额货款汇入卖方指定对公账户后，卖方按约定交期安排发货。如本合同为含税交易，卖方在货物签收无异议后按约定税率向买方开具合法有效的增值税发票。",
            },
            {
                "title": "四、质量异议期与退换货处理",
                "body": "买方对货物数量、包装外观有异议的，应在签收之日起 3 个工作日内书面提出；对内在质量指标有异议的，应在签收之日起 7 个工作日内提供第三方权威检测报告或双方共同留样复检依据，逾期未提视为验收合格。经确认属卖方质量责任的，卖方负责免费换货或退货退款，但不承担超出本批次货款总额的间接损失。",
            },
            {
                "title": "五、违约责任与不可抗力",
                "body": "任一方无正当理由逾期履行付款或交货义务的，每逾期一日按逾期部分金额的千分之一承担违约金，违约金累计不超过本合同总金额的 10%。因自然灾害、政策管制、公共卫生事件等不可抗力导致无法履约的，受影响方应及时通知对方并提供证明，双方协商延期或解除。",
            },
            {
                "title": "六、争议解决与合同生效",
                "body": "因本合同引起的或与本合同有关的任何争议，双方应先友好协商解决；协商不成的，任一方可向卖方所在地有管辖权的人民法院提起诉讼。本合同一式两份，甲乙双方各执一份，自双方盖章或授权代表签字之日起生效，扫描件、电子回传件与原件具有同等法律效力。",
            },
        ],
    },
    {
        "template_code": "SALES_MONTHLY_CREDIT",
        "template_name": "标准月结销售合同（账期授信）",
        "direction": ContractDirection.SALES.value,
        "contract_type": ContractType.MONTHLY.value,
        "title_text": "植物提取物及生物原料月结购销合同",
        "default_tax_mode": ContractTaxMode.TAX_INCLUDED_13.value,
        "is_default": 1,
        "clauses": [
            {
                "title": "一、质量标准与COA检验验收",
                "body": "卖方所供货物须符合本合同列明的含量、目数、溶剂残留及农残重金属标准，并随每批货提供出厂 COA 检测报告。如涉及特定应用法规要求，买方应在下单前书面明确。",
            },
            {
                "title": "二、包装、发运与签收确认",
                "body": "产品采用防潮避光内袋配铝箔袋或 25kg 标准纸板桶封装。买方签收物流运单或送货单即视为完成数量交付，并作为月度对账及结算依据。",
            },
            {
                "title": "三、月结对账、授信与开票",
                "body": "双方按自然月对账，卖方于次月前 5 个工作日内向买方发送上月对账单，买方应在收到对账单后 3 个工作日内核对确认，并于本合同约定结清日前支付全部应付货款。买方累计未结欠款超出授信额度或出现逾期未付时，卖方有权暂停后续发货并保留追偿权。",
            },
            {
                "title": "四、质量异议与售后处理",
                "body": "包装破损及数量短缺须在签收后 3 个工作日内书面反馈；内在质量异议须在签收后 7 个工作日内提出并保留原包装留样以便复核。质量异议仅针对涉事批次本身，不影响其他合格批次的按期对账与回款。",
            },
            {
                "title": "五、违约责任与逾期滞纳金",
                "body": "买方未按约定结清日支付月结货款的，自逾期之日起按日万分之五计收逾期违约金；逾期超过 15 日的，卖方有权宣布全部未到期应收账款加速到期，买方须承担卖方为此支出的律师费、诉讼费及保全费。",
            },
            {
                "title": "六、争议解决与合同生效",
                "body": "本合同履行中发生争议由双方协商处理，协商不成的提交卖方所在地人民法院诉讼管辖。本合同一式两份，双方签字盖章后生效，传真件及彩色扫描件具有同等法律效力。",
            },
        ],
    },
    {
        "template_code": "SALES_FRAMEWORK",
        "template_name": "标准年度销售框架协议",
        "direction": ContractDirection.SALES.value,
        "contract_type": ContractType.FRAMEWORK.value,
        "title_text": "植物提取物及生物原料年度框架供货协议",
        "default_tax_mode": ContractTaxMode.TAX_INCLUDED_13.value,
        "is_default": 1,
        "clauses": [
            {
                "title": "一、框架合作范围与有效期",
                "body": "本协议为甲乙双方在协议有效期内开展植物提取物及生物原料供货合作的总纲性协议。具体采购品名、批号、数量、交期以双方确认的《销售订单》或《采购确认单》为准，订单为本协议不可分割的组成部分。",
            },
            {
                "title": "二、质量标准、留样与COA追溯",
                "body": "卖方保证所供原料符合双方确认的规格书及每批次随货 COA 指标，并建立批号留样及可追溯档案。如遇原料工艺或辅料变更，卖方应提前通知买方重新确认样品。",
            },
            {
                "title": "三、价格机制与结算开票",
                "body": "协议内所列参考单价如遇上游药材/原料行情波动超过 10%，双方应本着诚实信用原则书面协商调价，并以各笔订单确认单价作为结算与开票依据。",
            },
            {
                "title": "四、交付、验收与质量异议",
                "body": "每笔订单按约定交期及物流方式发运。买方收到货物后 3 个工作日内完成数量外观验收，7 个工作日内完成内在指标复检；逾期未书面提出异议视为该批次验收合格。",
            },
            {
                "title": "五、商业秘密与违约责任",
                "body": "双方对合作中知悉的配方指标、价格体系及客户渠道负有保密义务。任何一方违约造成对方直接经济损失的，应承担赔偿责任。",
            },
            {
                "title": "六、争议解决与协议生效",
                "body": "本协议未尽事宜可签订补充协议。发生争议协商不成的，由卖方所在地有管辖权的人民法院管辖。本协议一式两份，双方盖章生效，扫描件与原件同等有效。",
            },
        ],
    },
    {
        "template_code": "PURCHASE_SPOT",
        "template_name": "标准原料采购合同（单次采购）",
        "direction": ContractDirection.PURCHASE.value,
        "contract_type": ContractType.SPOT.value,
        "title_text": "原料采购合同",
        "default_tax_mode": ContractTaxMode.TAX_INCLUDED_13.value,
        "is_default": 1,
        "clauses": [
            {
                "title": "一、质量标准、合规性与COA随货",
                "body": "卖方保证所供植物提取物及生物原料为全新合格产品，严格符合本合同约定的有效成分含量、目数、溶剂残留、重金属、农残及微生物指标，每批货必须随货附带加盖质检章的原厂 COA 报告及完整批次标签，不得掺杂使假或混批发货。",
            },
            {
                "title": "二、包装、运输与交付验收",
                "body": "卖方应采用防潮、防破损且符合食品/保健品/化妆品原料储运要求的标准包装，外箱清晰标注品名、规格、批号、净重、生产日期及有效期（原则上剩余有效期不低于总保质期的三分之二）。货物运抵买方指定仓库并经清点、入库验收合格后风险方转移至买方。",
            },
            {
                "title": "三、货款结算与增值税发票",
                "body": "买方按本合同约定的结算方式及账期向卖方指定对公账户支付货款。含税采购的，卖方应按约定税率及时向买方开具合法合规的增值税专用发票或普通发票；因卖方延迟开票或发票不合规导致买方无法抵扣的，买方有权顺延付款并要求赔偿税额损失。",
            },
            {
                "title": "四、质量异议期、退货与索赔",
                "body": "买方在收货入库后 15 个工作日内（隐蔽性质量缺陷不受此限）如检测发现含量不达标、微生物超标、受潮结块或与留样不符的，有权要求卖方无条件退货、换货或折价扣款，由此产生的往返运费、第三方复检费及直接损失均由卖方承担。",
            },
            {
                "title": "五、交期违约与解除权",
                "body": "卖方逾期交货的，每逾期一日按延迟交付部分货款的千分之二支付违约金；逾期超过 7 日或交付不合格货物拒不整改的，买方有权单方解除本合同，卖方应全额退还已收款项并赔偿买方另行采购产生的差价及直接损失。",
            },
            {
                "title": "六、争议解决与合同生效",
                "body": "本合同履行过程中如发生争议，双方应友好协商解决；协商不成的，任一方均可向买方所在地有管辖权的人民法院提起诉讼。本合同一式两份，甲乙双方各执一份，自双方盖章或授权代表签字之日起生效，扫描件与原件具有同等法律效力。",
            },
        ],
    },
    {
        "template_code": "PURCHASE_FRAMEWORK",
        "template_name": "标准年度原料采购框架协议",
        "direction": ContractDirection.PURCHASE.value,
        "contract_type": ContractType.FRAMEWORK.value,
        "title_text": "原料年度采购框架协议",
        "default_tax_mode": ContractTaxMode.TAX_INCLUDED_13.value,
        "is_default": 1,
        "clauses": [
            {
                "title": "一、框架合作机制",
                "body": "本协议规范甲乙双方在有效期内的长期原料采购合作。每笔具体采购以买方下达并经卖方确认的《采购订单》为准，各采购订单与本协议具有同等法律效力；如订单条款与本协议不一致，以订单特别约定为准。",
            },
            {
                "title": "二、品质稳定性与批号溯源",
                "body": "卖方承诺严格按照经买方确认的样品及技术标准组织生产供货，保持批次间色泽、含量、目数及溶水性稳定，每批随货提供原厂 COA。未经买方书面同意，卖方不得擅自变更提取工艺、载体辅料或委托第三方代工。",
            },
            {
                "title": "三、供货价格、对账与开票",
                "body": "卖方应向买方提供具有竞争力的协议价格；价格调整须提前 15 日书面通知并经买方确认，已下达采购订单仍按原确认价执行。结算与开票按本协议及对应采购订单约定办理。",
            },
            {
                "title": "四、入库检验、不合格处置与质量保证",
                "body": "货物送达买方仓库后由买方进行抽检及入库验收。不合格批次卖方须在收到通知后 3 个工作日内配合办理退供或换货，相关运费、检测费及质量索赔款可直接从买方应付卖方货款中抵扣。",
            },
            {
                "title": "五、保密、廉洁与知识产权保证",
                "body": "卖方对买方的采购需求、配方规格及终端客户信息严格保密，并保证所供原料不存在知识产权侵权及行政监管瑕疵。",
            },
            {
                "title": "六、争议解决与协议生效",
                "body": "因本协议及项下采购订单引起的争议，由买方所在地有管辖权的人民法院诉讼解决。本协议一式两份，双方盖章生效，扫描件与原件同等有效。",
            },
        ],
    },
]
