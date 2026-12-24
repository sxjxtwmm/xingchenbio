/**
 * Shared unit conversion utilities mirroring backend `app/utils/unit_util.py`.
 * Supports metric weight (mg/g/kg/t), metric volume (ml/L), and SKU aux_unit <-> base_unit.
 */

export interface SkuUnitMeta {
  base_unit?: string | null;
  aux_unit?: string | null;
  unit_conversion?: string | number | null;
}

const WEIGHT_TO_G: Record<string, number> = {
  mg: 0.001,
  毫克: 0.001,
  g: 1,
  克: 1,
  kg: 1000,
  千克: 1000,
  公斤: 1000,
  t: 1_000_000,
  吨: 1_000_000,
};

const VOL_TO_ML: Record<string, number> = {
  ml: 1,
  毫升: 1,
  l: 1000,
  升: 1000,
};

const CANONICAL_METRIC: Record<string, string> = {
  mg: "mg",
  毫克: "mg",
  g: "g",
  克: "g",
  kg: "kg",
  千克: "kg",
  公斤: "kg",
  t: "t",
  吨: "t",
  ml: "ml",
  毫升: "ml",
  l: "L",
  升: "L",
};

export function normalizeUnitLabel(unit?: string | null): string {
  const raw = (unit || "").trim();
  if (!raw) return "";
  const lower = raw.toLowerCase();
  return CANONICAL_METRIC[lower] ?? raw;
}

export function isMetricUnit(unit?: string | null): boolean {
  const u = (unit || "").trim().toLowerCase();
  return u in WEIGHT_TO_G || u in VOL_TO_ML;
}

export function isCrossDimension(fromUnit?: string | null, toUnit?: string | null): boolean {
  const f = (fromUnit || "").trim().toLowerCase();
  const t = (toUnit || "").trim().toLowerCase();
  if (!f || !t) return false;
  const fW = f in WEIGHT_TO_G;
  const tW = t in WEIGHT_TO_G;
  const fV = f in VOL_TO_ML;
  const tV = t in VOL_TO_ML;
  return (fW && tV) || (fV && tW);
}

export function metricFactor(fromUnit?: string | null, toUnit?: string | null): number | null {
  const f = (fromUnit || "").trim().toLowerCase();
  const t = (toUnit || "").trim().toLowerCase();
  if (!f || !t) return null;
  if (f === t) return 1;
  if (f in WEIGHT_TO_G && t in WEIGHT_TO_G) {
    return WEIGHT_TO_G[f] / WEIGHT_TO_G[t];
  }
  if (f in VOL_TO_ML && t in VOL_TO_ML) {
    return VOL_TO_ML[f] / VOL_TO_ML[t];
  }
  return null;
}

export function isSameUnit(a?: string | null, b?: string | null): boolean {
  const fa = (a || "").trim().toLowerCase();
  const fb = (b || "").trim().toLowerCase();
  if (!fa || !fb) return false;
  if (fa === fb) return true;
  const mf = metricFactor(fa, fb);
  return mf !== null && Math.abs(mf - 1) < 1e-12;
}

/**
 * Multiplier such that `1 [fromUnit] = factor [toUnit]`.
 * Returns `null` if units are incompatible (cross-dimension or unconfigured custom unit).
 */
export function skuUnitScaleFactor(
  fromUnit?: string | null,
  toUnit?: string | null,
  meta?: SkuUnitMeta | null,
): number | null {
  const f = (fromUnit || "").trim().toLowerCase();
  const t = (toUnit || "").trim().toLowerCase();
  if (!f || !t) return 1;
  if (f === t) return 1;
  if (isCrossDimension(f, t)) return null;

  const direct = metricFactor(f, t);
  if (direct !== null) return direct;

  const base = (meta?.base_unit || "").trim().toLowerCase();
  const aux = (meta?.aux_unit || "").trim().toLowerCase();
  const conv = Number(meta?.unit_conversion ?? 0);

  if (aux && base && Number.isFinite(conv) && conv > 0) {
    if (f === aux) {
      if (t === base) return conv;
      const toTarget = metricFactor(base, t);
      if (toTarget !== null) return conv * toTarget;
    }
    if (t === aux) {
      if (f === base) return 1 / conv;
      const toBase = metricFactor(f, base);
      if (toBase !== null) return toBase / conv;
    }
  }
  return null;
}

/**
 * Convert `qty` from `fromUnit` to `toUnit` rounded to 4 decimals.
 * Returns `null` if incompatible.
 */
export function trySkuUnitConvert(
  qty: number,
  fromUnit?: string | null,
  toUnit?: string | null,
  meta?: SkuUnitMeta | null,
): number | null {
  const n = Number(qty || 0);
  if (!Number.isFinite(n) || n <= 0) return 0;
  const factor = skuUnitScaleFactor(fromUnit, toUnit, meta);
  if (factor === null) return null;
  return Math.round(n * factor * 10000) / 10000;
}

export function formatQtyNumber(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

const DEFAULT_ALL_UNITS = ["mg", "g", "kg", "t", "ml", "L", "袋", "瓶", "桶", "盒"];

/**
 * Returns the list of units safely convertible to a SKU's `base_unit` (matching backend rules).
 */
export function getCompatibleUnits(meta?: SkuUnitMeta | null): string[] {
  const base = normalizeUnitLabel(meta?.base_unit);
  const aux = normalizeUnitLabel(meta?.aux_unit);
  if (!base) return [...DEFAULT_ALL_UNITS];

  const out: string[] = [];
  const pushUnique = (u: string) => {
    const clean = normalizeUnitLabel(u);
    if (clean && !out.includes(clean)) out.push(clean);
  };

  pushUnique(base);
  const lower = base.toLowerCase();
  if (lower in WEIGHT_TO_G) {
    ["mg", "g", "kg", "t"].forEach(pushUnique);
  } else if (lower in VOL_TO_ML) {
    ["ml", "L"].forEach(pushUnique);
  }
  const conv = Number(meta?.unit_conversion ?? 0);
  if (aux && Number.isFinite(conv) && conv > 0) {
    pushUnique(aux);
  }
  return out;
}

/**
 * Validates SKU base_unit / aux_unit / unit_conversion consistency (mirrors backend `validate_sku_unit_config`).
 * Returns error string if invalid, or empty string if valid.
 */
export function validateSkuUnitConfig(meta: SkuUnitMeta): string {
  const base = (meta.base_unit || "").trim();
  const aux = (meta.aux_unit || "").trim();
  const conv = Number(meta.unit_conversion ?? 1);
  if (!base) return "请填写基本计量单位（如 kg、g、L）";
  if (aux) {
    if (!Number.isFinite(conv) || conv <= 0) {
      return "配置辅助单位时，换算系数必须大于 0";
    }
    if (isCrossDimension(aux, base)) {
      return `辅助单位「${aux}」与基本单位「${base}」属于不同量纲（质量/体积不可互换）`;
    }
    if (isSameUnit(aux, base) && Math.abs(conv - 1) > 1e-6) {
      return `辅助单位与基本单位相同（${base}）时，换算系数必须为 1`;
    }
    const mf = metricFactor(aux, base);
    if (mf !== null && Math.abs(conv - mf) > 1e-6) {
      return `公制单位「${aux}」与「${base}」固定换算系数应为 ${mf}，请勿填写冲突系数`;
    }
  }
  return "";
}
