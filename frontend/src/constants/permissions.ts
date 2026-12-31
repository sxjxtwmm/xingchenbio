/**
 * Single source of truth for frontend RBAC permission groups and route gates.
 */

export const SUPPLIER_SOURCE_VIEW_PERMS: string[] = [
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
  "contract:purchase_write",
  "contract:purchase_approve",
  "inventory:write",
  "fulfillment:ship",
  "finance:read",
  "finance:write",
  "finance:approve",
];

export const SALES_CONTRACT_VIEW_PERMS: string[] = [
  "contract:write",
  "contract:approve",
  "order:write",
  "order:assign",
  "finance:read",
  "finance:write",
  "report:read",
];

export const PURCHASE_CONTRACT_VIEW_PERMS: string[] = [
  "contract:purchase_write",
  "contract:purchase_approve",
  "purchase:read",
  "purchase:write",
  "supplier:read",
  "finance:read",
  "finance:write",
];

export const CONTRACT_MODULE_PERMS: string[] = Array.from(
  new Set([...SALES_CONTRACT_VIEW_PERMS, ...PURCHASE_CONTRACT_VIEW_PERMS]),
);

export const PURCHASE_ORDER_VIEW_PERMS: string[] = [
  "purchase:read",
  "purchase:write",
  "purchase:receive",
];

export const PURCHASE_RETURN_VIEW_PERMS: string[] = [
  "purchase:read",
  "purchase:write",
  "purchase:receive",
  "purchase:return",
  "purchase:return_approve",
  "inventory:write",
  "finance:read",
];

export const SUPPLIER_CLAIM_VIEW_PERMS: string[] = [
  "claim:read",
  "claim:manage",
  "claim:settle",
  "purchase:read",
  "purchase:write",
  "purchase:return",
  "purchase:return_approve",
  "finance:read",
  "finance:write",
  "finance:approve",
];

export const PURCHASE_MODULE_PERMS: string[] = Array.from(
  new Set([
    ...PURCHASE_ORDER_VIEW_PERMS,
    ...PURCHASE_RETURN_VIEW_PERMS,
    ...SUPPLIER_CLAIM_VIEW_PERMS,
  ]),
);

export const SUPPLIER_VIEW_PERMS: string[] = ["supplier:read", "supplier:write"];
export const FINANCE_VIEW_PERMS: string[] = ["finance:read", "finance:write", "finance:approve"];
export const REPORT_VIEW_PERMS: string[] = ["report:read", "finance:read"];
export const ORG_VIEW_PERMS: string[] = ["org:read", "org:write"];
