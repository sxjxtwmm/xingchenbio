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
