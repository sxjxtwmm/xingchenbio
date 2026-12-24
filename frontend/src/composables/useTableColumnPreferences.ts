import { computed, ref, watch } from "vue";

export type TableColumnAlign = "left" | "center" | "right";

export interface TableColumnPreference {
  key: string;
  label: string;
  width: number;
  visible: boolean;
  align?: TableColumnAlign;
}

interface StoredColumn {
  key?: unknown;
  label?: unknown;
  width?: unknown;
  visible?: unknown;
  align?: unknown;
}

interface StoredLayout {
  columns?: unknown;
  actionWidth?: unknown;
}

const STORAGE_PREFIX = "xingchen:table-columns:";
export const COLUMN_WIDTH_MIN = 56;
export const COLUMN_WIDTH_MAX = 460;
export const ACTION_WIDTH_MIN = 88;
export const ACTION_WIDTH_MAX = 460;

function isAlign(value: unknown): value is TableColumnAlign {
  return value === "left" || value === "center" || value === "right";
}

function clampWidth(
  value: unknown,
  fallback: number,
  min = COLUMN_WIDTH_MIN,
  max = COLUMN_WIDTH_MAX,
): number {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.min(max, Math.max(min, Math.round(num)));
}

export function useTableColumnPreferences<T extends TableColumnPreference>(
  tableKey: string,
  defaultColumns: Array<Omit<T, "visible"> & { visible?: boolean }>,
  defaultActionWidth?: number,
) {
  const storageKey = `${STORAGE_PREFIX}${tableKey}:v1`;
  const hasActionColumn = typeof defaultActionWidth === "number";

  function createDefaults(): T[] {
    return defaultColumns.map((column) => ({
      ...column,
      visible: column.visible ?? true,
      align: column.align ?? "left",
    })) as T[];
  }

  function readStoredLayout(): StoredLayout | null {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as StoredLayout;
      return parsed && typeof parsed === "object" ? parsed : null;
    } catch {
      return null;
    }
  }

  function loadColumns(): T[] {
    const defaults = createDefaults();
    const storedLayout = readStoredLayout();
    if (!storedLayout || !Array.isArray(storedLayout.columns)) return defaults;

    const storedColumns = storedLayout.columns as StoredColumn[];
    const merged: T[] = [];
    const remainingDefaults = new Map(defaults.map((column) => [column.key, column]));

    storedColumns.forEach((stored) => {
      if (typeof stored.key !== "string") return;
      const fallback = remainingDefaults.get(stored.key);
      if (!fallback) return;

      merged.push({
        ...fallback,
        label: typeof stored.label === "string" ? stored.label : fallback.label,
        width: clampWidth(stored.width, fallback.width),
        visible: typeof stored.visible === "boolean" ? stored.visible : fallback.visible,
        align: isAlign(stored.align) ? stored.align : fallback.align,
      });
      remainingDefaults.delete(stored.key);
    });

    remainingDefaults.forEach((column) => merged.push(column));
    return merged;
  }

  function loadActionWidth(): number | undefined {
    if (!hasActionColumn) return undefined;
    const stored = readStoredLayout()?.actionWidth;
    return clampWidth(stored, defaultActionWidth as number, ACTION_WIDTH_MIN, ACTION_WIDTH_MAX);
  }

  const columns = ref<T[]>(loadColumns());
  const actionWidth = ref<number | undefined>(loadActionWidth());
  const visibleColumns = computed(() => columns.value.filter((column) => column.visible));

  watch(
    [columns, actionWidth],
    () => {
      try {
        localStorage.setItem(
          storageKey,
          JSON.stringify({
            version: 1,
            columns: columns.value,
            ...(hasActionColumn ? { actionWidth: actionWidth.value } : {}),
          }),
        );
      } catch {
        // Ignore storage write errors in restricted environments.
      }
    },
    { deep: true },
  );

  function setColumnWidth(key: string, nextWidth: number) {
    const col = columns.value.find((c) => c.key === key);
    if (!col) return;
    col.width = clampWidth(nextWidth, col.width, COLUMN_WIDTH_MIN, COLUMN_WIDTH_MAX);
  }

  function setActionWidth(nextWidth: number) {
    if (!hasActionColumn) return;
    actionWidth.value = clampWidth(
      nextWidth,
      defaultActionWidth as number,
      ACTION_WIDTH_MIN,
      ACTION_WIDTH_MAX,
    );
  }

  function resetColumns() {
    columns.value = createDefaults();
    if (hasActionColumn) actionWidth.value = defaultActionWidth;
  }

  return {
    columns,
    visibleColumns,
    actionWidth,
    setColumnWidth,
    setActionWidth,
    resetColumns,
  };
}
