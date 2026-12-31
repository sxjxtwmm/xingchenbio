/**
 * Unified Axios HTTP client with JWT Bearer auth, concurrent refresh queue,
 * structured ApiError, silent/AbortSignal support, and SPA 401 redirection.
 */

import axios, { type AxiosRequestConfig, type InternalAxiosRequestConfig } from "axios";
import { ElMessage } from "element-plus";
import type { ApiResponse } from "@/types/api";

const BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";

const ACCESS_TOKEN_KEY = "xc_access_token";
const REFRESH_TOKEN_KEY = "xc_refresh_token";

export const TOKEN_REFRESH_EVENT = "xc:token-refreshed";

export interface HttpRequestConfig extends AxiosRequestConfig {
  /** Suppress automatic ElMessage.error toast (caller handles display). */
  silent?: boolean;
}

export class ApiError extends Error {
  status?: number;
  code?: number;
  traceId?: string | null;
  details?: unknown;
  response?: unknown;

  constructor(
    message: string,
    opts?: { status?: number; code?: number; traceId?: string | null; details?: unknown; response?: unknown },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = opts?.status;
    this.code = opts?.code;
    this.traceId = opts?.traceId ?? null;
    this.details = opts?.details;
    this.response = opts?.response;
  }
}

export const tokenStorage = {
  getAccess: () => localStorage.getItem(ACCESS_TOKEN_KEY) || "",
  getRefresh: () => localStorage.getItem(REFRESH_TOKEN_KEY) || "",
  setTokens: (access: string, refresh?: string) => {
    localStorage.setItem(ACCESS_TOKEN_KEY, access);
    if (refresh) localStorage.setItem(REFRESH_TOKEN_KEY, refresh);
    window.dispatchEvent(new CustomEvent(TOKEN_REFRESH_EVENT, { detail: access }));
  },
  clear: () => {
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
    localStorage.removeItem("xc_current_user");
    window.dispatchEvent(new CustomEvent(TOKEN_REFRESH_EVENT, { detail: "" }));
  },
};

type UnauthorizedHandler = () => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;
let redirectingToLogin = false;

export function registerUnauthorizedHandler(handler: UnauthorizedHandler) {
  unauthorizedHandler = handler;
}

function triggerUnauthorizedRedirect() {
  if (redirectingToLogin) return;
  redirectingToLogin = true;
  tokenStorage.clear();
  try {
    if (unauthorizedHandler) {
      unauthorizedHandler();
    } else if (!window.location.pathname.startsWith("/login")) {
      const current = `${window.location.pathname}${window.location.search}`;
      window.location.href = `/login?redirect=${encodeURIComponent(current)}`;
    }
  } finally {
    setTimeout(() => {
      redirectingToLogin = false;
    }, 1000);
  }
}

const rawClient = axios.create({
  baseURL: BASE_URL,
  timeout: 20000,
});

rawClient.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = tokenStorage.getAccess();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

interface PendingEntry {
  resolve: (token: string) => void;
  reject: (err: unknown) => void;
}

let isRefreshing = false;
let pendingQueue: PendingEntry[] = [];

function flushPendingQueue(err: unknown, token?: string) {
  pendingQueue.forEach((entry) => {
    if (err || !token) {
      entry.reject(err);
    } else {
      entry.resolve(token);
    }
  });
  pendingQueue = [];
}

function isCanceledError(error: unknown): boolean {
  if (axios.isCancel(error)) return true;
  if (!error || typeof error !== "object") return false;
  const e = error as { name?: string; code?: string };
  return e.name === "AbortError" || e.name === "CanceledError" || e.code === "ERR_CANCELED";
}

rawClient.interceptors.response.use(
  (response) => {
    if (response.config.responseType === "blob") {
      return response;
    }
    const payload = response.data as ApiResponse;
    if (payload && typeof payload.code === "number" && payload.code !== 0) {
      const silent = Boolean((response.config as HttpRequestConfig).silent);
      const msg = payload.message || "业务处理失败";
      if (!silent) {
        ElMessage.error(msg);
      }
      return Promise.reject(
        new ApiError(msg, {
          status: response.status,
          code: payload.code,
          traceId: payload.trace_id,
          details: payload.details,
          response,
        }),
      );
    }
    return response;
  },
  async (error) => {
    if (isCanceledError(error)) {
      return Promise.reject(error);
    }

    const status = error?.response?.status as number | undefined;
    const originalConfig = error?.config as
      | (InternalAxiosRequestConfig & HttpRequestConfig & { _retry?: boolean })
      | undefined;
    const isSilent = Boolean(originalConfig?.silent);

    if (
      status === 401 &&
      originalConfig &&
      !originalConfig._retry &&
      !originalConfig.url?.includes("/auth/login") &&
      !originalConfig.url?.includes("/auth/refresh") &&
      tokenStorage.getRefresh()
    ) {
      originalConfig._retry = true;
      if (isRefreshing) {
        return new Promise<string>((resolve, reject) => {
          pendingQueue.push({ resolve, reject });
        }).then((newToken) => {
          originalConfig.headers.Authorization = `Bearer ${newToken}`;
          return rawClient(originalConfig);
        });
      }

      isRefreshing = true;
      try {
        const res = await axios.post<ApiResponse<{ access_token: string }>>(
          `${BASE_URL}/auth/refresh`,
          {},
          { headers: { Authorization: `Bearer ${tokenStorage.getRefresh()}` } },
        );
        const newToken = res.data.data.access_token;
        tokenStorage.setTokens(newToken);
        flushPendingQueue(null, newToken);
        originalConfig.headers.Authorization = `Bearer ${newToken}`;
        return rawClient(originalConfig);
      } catch (refreshErr) {
        flushPendingQueue(refreshErr);
        const rMsg =
          (refreshErr as { response?: { data?: ApiResponse } })?.response?.data?.message ||
          "登录状态已失效，请重新登录";
        if (!isSilent) {
          ElMessage.error(rMsg);
        }
        triggerUnauthorizedRedirect();
        return Promise.reject(
          new ApiError(rMsg, {
            status: 401,
            response: (refreshErr as { response?: unknown })?.response,
          }),
        );
      } finally {
        isRefreshing = false;
      }
    }

    let body = error?.response?.data as ApiResponse | Blob | undefined;
    if (typeof Blob !== "undefined" && body instanceof Blob) {
      try {
        const text = await body.text();
        body = JSON.parse(text) as ApiResponse;
      } catch {
        body = undefined;
      }
    }
    const apiBody = body as ApiResponse | undefined;
    const msg = apiBody?.message || error?.message || "网络请求异常";
    const trace = apiBody?.trace_id ? ` [TraceID: ${apiBody.trace_id.slice(0, 8)}]` : "";

    if (!isSilent) {
      ElMessage.error(`${msg}${trace}`);
    }

    if (
      status === 401 &&
      !originalConfig?.url?.includes("/auth/login") &&
      !window.location.pathname.startsWith("/login")
    ) {
      triggerUnauthorizedRedirect();
    }

    return Promise.reject(
      new ApiError(msg, {
        status,
        code: apiBody?.code,
        traceId: apiBody?.trace_id,
        details: apiBody?.details,
        response: error?.response,
      }),
    );
  },
);

export const http = {
  async get<T>(url: string, params?: object, config?: HttpRequestConfig): Promise<T> {
    const res = await rawClient.get<ApiResponse<T>>(url, { params, ...config });
    return res.data.data;
  },
  async post<T>(url: string, data?: unknown, config?: HttpRequestConfig): Promise<T> {
    const res = await rawClient.post<ApiResponse<T>>(url, data, config);
    return res.data.data;
  },
  async put<T>(url: string, data?: unknown, config?: HttpRequestConfig): Promise<T> {
    const res = await rawClient.put<ApiResponse<T>>(url, data, config);
    return res.data.data;
  },
  async patch<T>(url: string, data?: unknown, config?: HttpRequestConfig): Promise<T> {
    const res = await rawClient.patch<ApiResponse<T>>(url, data, config);
    return res.data.data;
  },
  async delete<T = null>(url: string, config?: HttpRequestConfig): Promise<T> {
    const res = await rawClient.delete<ApiResponse<T>>(url, config);
    return res.data.data;
  },
  async getBlob(
    url: string,
    params?: object,
    config?: HttpRequestConfig,
  ): Promise<{ blob: Blob; filename: string; contentType: string }> {
    const res = await rawClient.get(url, {
      params,
      responseType: "blob",
      timeout: 120_000,
      ...config,
    });
    let resolvedName = "";
    const cd = String(res.headers?.["content-disposition"] || "");
    const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const plainMatch = cd.match(/filename="?([^";]+)"?/i);
    if (utf8Match?.[1]) {
      try {
        resolvedName = decodeURIComponent(utf8Match[1].trim());
      } catch {
        resolvedName = "";
      }
    } else if (plainMatch?.[1]) {
      resolvedName = plainMatch[1].trim();
    }
    const contentType = String(
      res.headers?.["content-type"] || (res.data instanceof Blob ? res.data.type : "") || "application/octet-stream",
    );
    const blob = res.data instanceof Blob ? res.data : new Blob([res.data], { type: contentType });
    return { blob, filename: resolvedName, contentType };
  },
  async download(
    url: string,
    filename: string,
    params?: object,
    config?: HttpRequestConfig,
  ): Promise<void> {
    const { blob, filename: serverName } = await http.getBlob(url, params, config);
    const resolvedName = serverName || filename;
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = resolvedName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  },
};
