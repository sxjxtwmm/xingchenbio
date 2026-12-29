import { http, type HttpRequestConfig } from "@/utils/request";
import type {
  PaginatedData,
  Product,
  ProductCatalogSummary,
  ProductSku,
  ProductSkuCatalogItem,
  SkuCostItem,
} from "@/types/api";

export interface SpuListQuery {
  keyword?: string;
  category?: string;
  grade?: string;
  extraction_method?: string;
  test_method?: string;
  page?: number;
  page_size?: number;
}

export interface SpuWritePayload {
  product_name?: string;
  product_alias?: string;
  source?: string;
  mesh_size?: string;
  cas_no?: string;
  category?: string;
  subcategory?: string;
  grade?: string;
  test_method?: string;
  status?: number;
}

export interface SkuListQuery {
  product_id?: number;
  keyword?: string;
  category?: string;
  grade?: string;
  extraction_method?: string;
  test_method?: string;
  status?: number;
  product_status?: number;
  page?: number;
  page_size?: number;
}

export interface SkuWritePayload {
  product_id?: number;
  package_size?: string;
  sku_code?: string;
  cas_no?: string;
  mesh_size?: string;
  base_unit?: string;
  aux_unit?: string;
  unit_conversion?: string | number;
  product_color?: string;
  extraction_method?: string;
  grade?: string;
  test_method?: string;
  purity?: string | number | null;
  status?: number;
}

export interface SkuCostCatalogQuery {
  keyword?: string;
  category?: string;
  grade?: string;
  cost_source?: string;
  in_stock_only?: boolean;
  warehouse_id?: number;
  limit?: number;
}

export const productApi = {
  listSpus: (params?: SpuListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<Product>>("/products/spus", params, config),
  getSpu: (id: number, config?: HttpRequestConfig) =>
    http.get<Product>(`/products/spus/${id}`, undefined, config),
  createSpu: (data: SpuWritePayload) => http.post<Product>("/products/spus", data),
  updateSpu: (id: number, data: SpuWritePayload) => http.put<Product>(`/products/spus/${id}`, data),
  deleteSpu: (id: number) => http.delete(`/products/spus/${id}`),

  listSkus: (params?: SkuListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<ProductSku>>("/products/skus", params, config),
  listSkuCatalog: (params?: SkuListQuery, config?: HttpRequestConfig) =>
    http.get<PaginatedData<ProductSkuCatalogItem>>("/products/skus/catalog", params, config),
  getCatalogSummary: (config?: HttpRequestConfig) =>
    http.get<ProductCatalogSummary>("/products/catalog-summary", undefined, config),
  createSku: (data: SkuWritePayload) => http.post<ProductSku>("/products/skus", data),
  updateSku: (id: number, data: SkuWritePayload) => http.put<ProductSku>(`/products/skus/${id}`, data),
  deleteSku: (id: number) => http.delete(`/products/skus/${id}`),

  listSkuCostCatalog: (params?: SkuCostCatalogQuery, config?: HttpRequestConfig) =>
    http.get<SkuCostItem[]>("/products/skus/cost-catalog", params, config),
  getSkuCostSnapshot: (skuId: number, warehouseId?: number, config?: HttpRequestConfig) =>
    http.get<Pick<SkuCostItem, "sku_id" | "cost_price" | "cost_source" | "available_qty">>(
      `/products/skus/${skuId}/cost-snapshot`,
      warehouseId !== undefined ? { warehouse_id: warehouseId } : undefined,
      config,
    ),
};
