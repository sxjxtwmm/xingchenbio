"""Shared SKU unit conversion utilities (aux_unit/unit_conversion + standard metric units)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.core.exceptions import BusinessError

WEIGHT_TO_G: dict[str, Decimal] = {
    "mg": Decimal("0.001"),
    "毫克": Decimal("0.001"),
    "g": Decimal("1"),
    "克": Decimal("1"),
    "kg": Decimal("1000"),
    "千克": Decimal("1000"),
    "公斤": Decimal("1000"),
    "t": Decimal("1000000"),
    "吨": Decimal("1000000"),
}

VOL_TO_ML: dict[str, Decimal] = {
    "ml": Decimal("1"),
    "毫升": Decimal("1"),
    "l": Decimal("1000"),
    "升": Decimal("1000"),
}


def is_metric_unit(unit: str | None) -> bool:
    u = (unit or "").strip().lower()
    return u in WEIGHT_TO_G or u in VOL_TO_ML


def validate_sku_unit_config(
    base_unit: str | None,
    aux_unit: str | None,
    unit_conversion: Decimal | None,
) -> None:
    """Validate SKU base_unit / aux_unit / unit_conversion consistency."""
    b_u = (base_unit or "").strip().lower()
    a_u = (aux_unit or "").strip().lower()
    if not b_u:
        raise BusinessError("SKU 基础单位(base_unit)不能为空")
    conv = Decimal(unit_conversion) if unit_conversion is not None else Decimal("1")
    if conv <= Decimal("0"):
        raise BusinessError("单位换算系数(unit_conversion)必须大于 0")
    if not a_u:
        return
    if a_u == b_u:
        raise BusinessError("辅助单位(aux_unit)不能与基础单位(base_unit)相同")
    # 防止用辅助单位覆盖标准公制换算（例如 base_unit=kg, aux_unit=g, unit_conversion=25）
    if is_metric_unit(a_u):
        raise BusinessError(
            f"辅助单位({aux_unit})不能设置为标准公制单位(mg/g/kg/t/ml/L)，系统已内置标准公制自动换算"
        )


def _metric_ratio(from_unit: str | None, to_unit: str | None) -> Decimal | None:
    """Return exact Decimal ratio from `from_unit` to `to_unit`, raising on cross-dimension mismatch."""
    f_u = (from_unit or "").strip().lower()
    t_u = (to_unit or "").strip().lower()
    if not f_u or not t_u:
        return None
    if f_u == t_u:
        return Decimal("1")
    f_in_w, t_in_w = f_u in WEIGHT_TO_G, t_u in WEIGHT_TO_G
    f_in_v, t_in_v = f_u in VOL_TO_ML, t_u in VOL_TO_ML
    if (f_in_w and t_in_v) or (f_in_v and t_in_w):
        raise BusinessError(
            f"重量单位({from_unit})与体积单位({to_unit})跨量纲不兼容，无法自动换算，请核对商品单位"
        )
    if f_in_w and t_in_w:
        return WEIGHT_TO_G[f_u] / WEIGHT_TO_G[t_u]
    if f_in_v and t_in_v:
        return VOL_TO_ML[f_u] / VOL_TO_ML[t_u]
    return None


def _quantize_qty(raw: Decimal, *, orig_qty: Decimal, from_unit: str | None, to_unit: str | None) -> Decimal:
    converted = raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    if orig_qty > 0 and converted <= Decimal("0.0000"):
        raise BusinessError(
            f"数量 {orig_qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
        )
    return converted


def try_metric_convert(
    qty: Decimal, from_unit: str | None, to_unit: str | None
) -> Decimal | None:
    """Convert between metric weight or volume units; raise on cross-dimension mismatch."""
    f_u = (from_unit or "").strip().lower()
    t_u = (to_unit or "").strip().lower()
    if not f_u or not t_u:
        return None
    if f_u == t_u:
        return qty
    ratio = _metric_ratio(from_unit, to_unit)
    if ratio is None:
        return None
    return _quantize_qty(qty * ratio, orig_qty=qty, from_unit=from_unit, to_unit=to_unit)


def try_sku_unit_convert(
    qty: Decimal,
    from_unit: str | None,
    to_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
) -> Decimal | None:
    """Convert `qty` from `from_unit` to `to_unit` using SKU `aux_unit`/`unit_conversion` and metric rules.

    Convention: `1 aux_unit = unit_conversion * base_unit` (e.g. `1 桶 = 25 kg`).
    Computes in full Decimal precision before a single final quantize(0.0001).
    Returns None if units are non-metric and do not match the SKU's `aux_unit`.
    """
    f_u = (from_unit or "").strip().lower()
    t_u = (to_unit or "").strip().lower()
    if not f_u or not t_u:
        return None
    if f_u == t_u:
        return qty

    b_u = (base_unit or "").strip().lower()
    a_u = (aux_unit or "").strip().lower()
    conv = Decimal(unit_conversion) if unit_conversion is not None else Decimal("0")

    # Guard against corrupted legacy configs where aux_unit is a metric unit or equals base_unit
    aux_active = bool(a_u and b_u and conv > Decimal("0") and a_u != b_u and not is_metric_unit(a_u))

    if aux_active:
        if f_u == a_u:
            ratio = _metric_ratio(b_u, t_u)
            if ratio is None:
                return None
            return _quantize_qty(qty * conv * ratio, orig_qty=qty, from_unit=from_unit, to_unit=to_unit)
        if t_u == a_u:
            ratio = _metric_ratio(f_u, b_u)
            if ratio is None:
                return None
            return _quantize_qty((qty * ratio) / conv, orig_qty=qty, from_unit=from_unit, to_unit=to_unit)

    return try_metric_convert(qty, from_unit, to_unit)


def resolve_stock_deduct_qty(
    qty: Decimal,
    from_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
    context_label: str = "出库",
) -> Decimal:
    """Strictly convert an outbound/sample quantity to SKU base_unit for stock deduction."""
    f_u = (from_unit or "").strip()
    b_u = (base_unit or "").strip()
    if not f_u or not b_u:
        return qty
    converted = try_sku_unit_convert(
        qty,
        f_u,
        b_u,
        base_unit=b_u,
        aux_unit=aux_unit,
        unit_conversion=unit_conversion,
    )
    if converted is None:
        raise BusinessError(
            f"{context_label}单位({f_u})无法换算为库存基准单位({b_u})，"
            "请核对单位或为 SKU 配置辅助单位换算系数(aux_unit/unit_conversion)"
        )
    return converted


def sku_unit_scale_factor(
    from_unit: str | None,
    to_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
    strict: bool = False,
) -> Decimal:
    """Return exact multiplier from `from_unit` to `to_unit` (aux_unit + metric).

    When `strict=True`, raises BusinessError on cross-dimension or unconvertible units.
    When `strict=False`, falls back to Decimal('1') on unconvertible/cross-dimension pairs
    (never returning a bogus `conv` multiplier for an incompatible target unit).
    """
    f_u = (from_unit or "").strip().lower()
    t_u = (to_unit or "").strip().lower()
    if not f_u or not t_u or f_u == t_u:
        return Decimal("1")

    b_u = (base_unit or "").strip().lower()
    a_u = (aux_unit or "").strip().lower()
    conv = Decimal(unit_conversion) if unit_conversion is not None else Decimal("0")
    aux_active = bool(a_u and b_u and conv > Decimal("0") and a_u != b_u and not is_metric_unit(a_u))

    try:
        if aux_active:
            if f_u == a_u:
                ratio = _metric_ratio(b_u, t_u)
                if ratio is not None:
                    return conv * ratio
                if strict:
                    raise BusinessError(f"单位({from_unit})与目标单位({to_unit})无法换算")
                return Decimal("1")
            if t_u == a_u:
                ratio = _metric_ratio(f_u, b_u)
                if ratio is not None:
                    return ratio / conv
                if strict:
                    raise BusinessError(f"单位({from_unit})与目标单位({to_unit})无法换算")
                return Decimal("1")

        ratio = _metric_ratio(from_unit, to_unit)
        if ratio is not None:
            return ratio
    except BusinessError:
        if strict:
            raise
        return Decimal("1")

    if strict:
        raise BusinessError(
            f"单位({from_unit})无法换算为目标单位({to_unit})，请核对单位或为 SKU 配置辅助单位换算系数"
        )
    return Decimal("1")


def try_sku_unit_scale_factor(
    from_unit: str | None,
    to_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
) -> Decimal | None:
    """Return exact multiplier from `from_unit` to `to_unit`, or None if incompatible/cross-dimension."""
    try:
        return sku_unit_scale_factor(
            from_unit,
            to_unit,
            base_unit=base_unit,
            aux_unit=aux_unit,
            unit_conversion=unit_conversion,
            strict=True,
        )
    except BusinessError:
        return None


_WEIGHT_INPUT_UNITS_KG = {"kg", "千克", "公斤"}
_WEIGHT_INPUT_UNITS_G = {"g", "克"}


def normalize_weight_unit(weight_unit: str | None) -> str:
    """Validate and canonicalize incoming weight unit (`kg` or `g`)."""
    raw = (weight_unit or "kg").strip().lower()
    if not raw or raw in _WEIGHT_INPUT_UNITS_KG:
        return "kg"
    if raw in _WEIGHT_INPUT_UNITS_G:
        return "g"
    raise BusinessError(f"不支持的重量单位「{weight_unit}」，仅支持 kg 或 g")


def normalize_weight_to_kg(weight: Decimal, weight_unit: str | None = "kg") -> Decimal:
    """Authoritatively convert weight (`kg` or `g`) into `kg` with 4-decimal HALF_UP precision."""
    canonical = normalize_weight_unit(weight_unit)
    w = Decimal(weight)
    if w <= Decimal("0"):
        raise BusinessError("货物重量必须大于 0")
    if canonical == "g":
        kg = (w / Decimal("1000")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if kg <= Decimal("0.0000"):
            raise BusinessError(
                f"重量 {w}g 换算为 kg 后低于最小精度 0.0001 kg (0.1 g)，请核对重量与单位"
            )
        return kg
    return w.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
