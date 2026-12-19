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
    f_in_w, t_in_w = f_u in WEIGHT_TO_G, t_u in WEIGHT_TO_G
    f_in_v, t_in_v = f_u in VOL_TO_ML, t_u in VOL_TO_ML
    if (f_in_w and t_in_v) or (f_in_v and t_in_w):
        raise BusinessError(
            f"重量单位({from_unit})与体积单位({to_unit})跨量纲不兼容，无法自动换算，请核对商品单位"
        )
    if f_in_w and t_in_w:
        raw = qty * WEIGHT_TO_G[f_u] / WEIGHT_TO_G[t_u]
        converted = raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if qty > 0 and converted <= Decimal("0.0000"):
            raise BusinessError(
                f"数量 {qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
            )
        return converted
    if f_in_v and t_in_v:
        raw = qty * VOL_TO_ML[f_u] / VOL_TO_ML[t_u]
        converted = raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if qty > 0 and converted <= Decimal("0.0000"):
            raise BusinessError(
                f"数量 {qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
            )
        return converted
    return None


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

    if a_u and b_u and conv > Decimal("0"):
        # from_unit is aux_unit -> convert to base_unit first, then metric to to_unit
        if f_u == a_u:
            in_base = (qty * conv).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if t_u == b_u:
                return in_base
            return try_metric_convert(in_base, b_u, t_u)
        # to_unit is aux_unit -> convert from_unit to base_unit first, then divide by conv
        if t_u == a_u:
            in_base = qty if f_u == b_u else try_metric_convert(qty, f_u, b_u)
            if in_base is None:
                return None
            converted = (in_base / conv).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if qty > 0 and converted <= Decimal("0.0000"):
                raise BusinessError(
                    f"数量 {qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
                )
            return converted

    return try_metric_convert(qty, from_unit, to_unit)


def sku_unit_scale_factor(
    from_unit: str | None,
    to_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
) -> Decimal:
    """Return multiplier from `from_unit` to `to_unit` (supports aux_unit + metric; falls back to 1)."""
    f_u = (from_unit or "").strip().lower()
    t_u = (to_unit or "").strip().lower()
    if not f_u or not t_u or f_u == t_u:
        return Decimal("1")
    b_u = (base_unit or "").strip().lower()
    a_u = (aux_unit or "").strip().lower()
    conv = Decimal(unit_conversion) if unit_conversion is not None else Decimal("0")
    if a_u and b_u and conv > Decimal("0"):
        if f_u == a_u:
            base_to_target = sku_unit_scale_factor(b_u, t_u)
            return conv * base_to_target
        if t_u == a_u:
            from_to_base = sku_unit_scale_factor(f_u, b_u)
            return from_to_base / conv
    if f_u in WEIGHT_TO_G and t_u in WEIGHT_TO_G:
        return WEIGHT_TO_G[f_u] / WEIGHT_TO_G[t_u]
    if f_u in VOL_TO_ML and t_u in VOL_TO_ML:
        return VOL_TO_ML[f_u] / VOL_TO_ML[t_u]
    return Decimal("1")
