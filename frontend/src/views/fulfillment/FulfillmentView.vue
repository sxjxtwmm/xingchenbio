<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Deliveries -->
      <el-tab-pane label="发货单管理" name="deliveries">
        <el-table :data="deliveries" stripe size="small">
          <el-table-column prop="delivery_no" label="发货单号" min-width="150" class-name="mono" />
          <el-table-column label="关联订单" min-width="145" class-name="mono">
            <template #default="{ row }">{{ row.order_no || `#${row.order_id}` }}</template>
          </el-table-column>
          <el-table-column label="客户" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="发货方式" width="100">
            <template #default="{ row }">
              <el-tag :type="row.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ row.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="发货仓 / 代发商" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">
              {{
                row.delivery_type === "DROP_SHIP"
                  ? appStore.supplierName(row.supplier_id, row.supplier_name)
                  : appStore.warehouseName(row.warehouse_id, row.warehouse_name)
              }}
            </template>
          </el-table-column>
          <el-table-column label="本次发货内容" min-width="230" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag size="small" type="info" style="margin-right: 6px">
                {{ row.items?.length || row.item_count || 0 }} 品
              </el-tag>
              <span>{{ row.items_summary || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="logistics_company" label="物流公司" width="100" />
          <el-table-column prop="tracking_no" label="快递单号" min-width="130" class-name="mono" />
          <el-table-column label="物流成本" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag :type="DELIVERY_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="135" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDeliveryDetail(row.id)">详情</el-button>
              <el-button v-if="row.status !== 'SIGNED'" link type="success" size="small" @click="signDelivery(row.id)">
                确认签收
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Sales Returns -->
      <el-tab-pane label="销售退货单" name="returns">
        <div class="page-toolbar">
          <el-button type="primary" @click="returnDialog = true">登记退货入库</el-button>
        </div>
        <el-table :data="returns" stripe size="small">
          <el-table-column prop="return_no" label="退货单号" min-width="155" class-name="mono" />
          <el-table-column prop="order_id" label="原订单ID" width="90" />
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column prop="return_reason" label="退货原因" min-width="160" />
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Samples -->
      <el-tab-pane label="客户打样管理" name="samples">
        <div class="page-toolbar">
          <el-button type="primary" @click="openSampleDialog">新建打样申请</el-button>
        </div>
        <el-table :data="samples" stripe size="small">
          <el-table-column prop="sample_no" label="打样单号" min-width="155" class-name="mono" />
          <el-table-column label="客户" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.customerName(row.customer_id, row.customer_name) }}</template>
          </el-table-column>
          <el-table-column label="店铺" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.shopName(row.shop_id, row.shop_name) }}</template>
          </el-table-column>
          <el-table-column label="打样品项" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag size="small" type="info" style="margin-right: 6px">
                {{ row.items?.length || row.item_count || 0 }} 品
              </el-tag>
              <span>{{ formatSampleItemsSummary(row.items) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="tracking_no" label="快递单号" width="140" class-name="mono" />
          <el-table-column label="样品费" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="SAMPLE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ SAMPLE_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="180" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openSampleDetail(row.id)">详情</el-button>
              <el-button v-if="row.status === 'INIT'" link type="primary" size="small" @click="setSampleStatus(row.id, 'SHIPPED')">寄出</el-button>
              <el-button v-if="row.status === 'SHIPPED'" link type="success" size="small" @click="setSampleStatus(row.id, 'FINISHED')">完成</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Return Dialog -->
    <el-dialog v-model="returnDialog" title="登记销售退货与质检分流" width="500px">
      <el-form :model="returnForm" label-width="105px">
        <el-form-item label="原订单ID" required><el-input-number v-model="returnForm.order_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="原订单明细ID" required><el-input-number v-model="returnForm.order_item_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="入库仓库">
          <el-select
            v-model="returnForm.warehouse_id"
            clearable
            placeholder="留空按原发货批次"
            style="width: 100%"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货数量" required><el-input-number v-model="returnForm.return_qty" :min="0.01" style="width: 100%" /></el-form-item>
        <el-form-item label="质检处理结果">
          <el-select v-model="returnForm.quality_status" style="width: 100%">
            <el-option label="1 - 良品回原批次库" :value="1" />
            <el-option label="2 - 次品锁定隔离库" :value="2" />
            <el-option label="3 - 报损销毁" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货原因"><el-input v-model="returnForm.return_reason" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="returnDialog = false">取消</el-button>
        <el-button type="primary" @click="submitReturn">提交退货</el-button>
      </template>
    </el-dialog>

    <!-- Sample Dialog (Multi-Item) -->
    <el-dialog v-model="sampleDialog" title="新建客户打样申请（支持多品打样）" width="680px">
      <el-form :model="sampleForm" label-width="90px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="来源店铺" required>
              <el-select v-model="sampleForm.shop_id" placeholder="请选择店铺" style="width: 100%">
                <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户" required>
              <el-select v-model="sampleForm.customer_id" placeholder="请选择客户" filterable style="width: 100%">
                <el-option v-for="c in appStore.customers" :key="c.id" :label="c.customer_name" :value="c.id" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="样品费">
              <el-input-number v-model="sampleForm.sample_fee" :min="0" :precision="2" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="快递单号">
              <el-input v-model="sampleForm.tracking_no" placeholder="选填，填写后自动记为已寄出" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="备注">
          <el-input v-model="sampleForm.remark" placeholder="选填，如包装要求、寄样说明" />
        </el-form-item>

        <el-table :data="sampleForm.items" size="small" border style="margin-bottom: 10px">
          <el-table-column label="打样原料 (SKU)" min-width="280">
            <template #default="{ row }">
              <el-select
                v-model="row.sku_id"
                filterable
                placeholder="搜索选择原料 SKU"
                size="small"
                style="width: 100%"
              >
                <el-option
                  v-for="c in skuCatalog"
                  :key="c.sku_id"
                  :label="`${c.sku_code} · ${c.product_name} (${c.package_size})`"
                  :value="c.sku_id"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="样品数量" width="150">
            <template #default="{ row }">
              <el-input-number
                v-model="row.quantity"
                :min="0.0001"
                :step="0.1"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 125px"
              />
            </template>
          </el-table-column>
          <el-table-column width="60" align="center">
            <template #default="{ $index }">
              <el-button
                v-if="sampleForm.items.length > 1"
                link
                type="danger"
                size="small"
                @click="sampleForm.items.splice($index, 1)"
              >
                删
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="addSampleLine">+ 添加打样品</el-button>
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            当前共 {{ sampleForm.items.length }} 个打样品项
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="sampleDialog = false">取消</el-button>
        <el-button type="primary" :loading="submittingSample" @click="submitSample">创建打样单</el-button>
      </template>
    </el-dialog>

    <!-- Delivery Detail Drawer -->
    <el-drawer v-model="deliveryDetailDrawer" :title="`发货单详情 - ${activeDelivery?.delivery_no || ''}`" size="720px">
      <div v-if="activeDelivery">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="发货单号">{{ activeDelivery.delivery_no }}</el-descriptions-item>
          <el-descriptions-item label="关联订单号">{{ activeDelivery.order_no || `#${activeDelivery.order_id}` }}</el-descriptions-item>
          <el-descriptions-item label="客户">
            {{ appStore.customerName(activeDelivery.customer_id, activeDelivery.customer_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">
            {{ appStore.shopName(activeDelivery.shop_id, activeDelivery.shop_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="发货方式">
            <el-tag :type="activeDelivery.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
              {{ activeDelivery.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发供应商' : '出库仓库'">
            {{
              activeDelivery.delivery_type === "DROP_SHIP"
                ? appStore.supplierName(activeDelivery.supplier_id, activeDelivery.supplier_name)
                : appStore.warehouseName(activeDelivery.warehouse_id, activeDelivery.warehouse_name)
            }}
          </el-descriptions-item>
          <el-descriptions-item label="物流公司">{{ activeDelivery.logistics_company || "-" }}</el-descriptions-item>
          <el-descriptions-item label="快递单号">{{ activeDelivery.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="物流成本">{{ formatMoney(activeDelivery.shipping_cost) }}</el-descriptions-item>
          <el-descriptions-item label="发货时间">{{ formatDateTime(activeDelivery.ship_time) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ DELIVERY_STATUS_MAP[activeDelivery.status]?.label || activeDelivery.status }}
          </el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeDelivery.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>本批发货商品明细（共 {{ activeDelivery.items?.length || 0 }} 品）</h4>
        <el-table :data="activeDelivery.items || []" size="small" stripe border>
          <el-table-column label="原料 / SKU" min-width="180">
            <template #default="{ row }">
              <strong>{{ row.product_name || `SKU #${row.sku_id}` }}</strong>
              <div style="font-size: 11px; color: var(--xc-text-muted)">{{ row.sku_code || "-" }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="package_size" label="规格" width="95">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="本批数量" width="100" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }}{{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column :label="activeDelivery.delivery_type === 'DROP_SHIP' ? '代发单价' : '扣减批次'" min-width="135">
            <template #default="{ row }">
              <span v-if="activeDelivery.delivery_type === 'DROP_SHIP'">{{ formatMoney(row.drop_ship_cost_price) }}</span>
              <span v-else class="mono">{{ row.batch_nos || "-" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="明细说明" min-width="130">
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>

    <!-- Sample Detail Drawer -->
    <el-drawer v-model="sampleDetailDrawer" :title="`打样单详情 - ${activeSample?.sample_no || ''}`" size="620px">
      <div v-if="activeSample">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="打样单号">{{ activeSample.sample_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            {{ SAMPLE_STATUS_MAP[activeSample.status]?.label || activeSample.status }}
          </el-descriptions-item>
          <el-descriptions-item label="客户">
            {{ appStore.customerName(activeSample.customer_id, activeSample.customer_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="来源店铺">
            {{ appStore.shopName(activeSample.shop_id, activeSample.shop_name) }}
          </el-descriptions-item>
          <el-descriptions-item label="样品费">{{ formatMoney(activeSample.sample_fee) }}</el-descriptions-item>
          <el-descriptions-item label="快递单号">{{ activeSample.tracking_no || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(activeSample.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="备注">{{ activeSample.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>打样品明细（共 {{ activeSample.items?.length || 0 }} 品）</h4>
        <el-table :data="activeSample.items || []" size="small" stripe>
          <el-table-column prop="sku_code" label="SKU 编码" min-width="120" class-name="mono">
            <template #default="{ row }">{{ row.sku_code || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column prop="product_name" label="原料名称" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="package_size" label="规格" width="100">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="打样数量" width="110" align="right">
            <template #default="{ row }">{{ formatQty(row.quantity) }} {{ row.base_unit || "" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { productApi } from "@/api/product";
import { useAppStore } from "@/stores/app";
import type {
  DeliveryNote,
  SalesReturnNote,
  SampleItem,
  SampleOrder,
  SkuCostItem,
} from "@/types/api";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  RETURN_STATUS_MAP,
  SAMPLE_STATUS_MAP,
} from "@/utils/format";

interface SampleItemDraft {
  sku_id: number | undefined;
  quantity: number;
}

const appStore = useAppStore();
const activeTab = ref("deliveries");

const deliveries = ref<DeliveryNote[]>([]);
const returns = ref<SalesReturnNote[]>([]);
const samples = ref<SampleOrder[]>([]);
const skuCatalog = ref<SkuCostItem[]>([]);

const returnDialog = ref(false);
const returnForm = reactive({
  order_id: 1,
  order_item_id: 1,
  warehouse_id: undefined as number | undefined,
  return_qty: 1,
  quality_status: 1,
  return_reason: "",
});

const sampleDialog = ref(false);
const submittingSample = ref(false);
const sampleDetailDrawer = ref(false);
const activeSample = ref<SampleOrder | null>(null);
const deliveryDetailDrawer = ref(false);
const activeDelivery = ref<DeliveryNote | null>(null);

function makeSampleLine(defaultSkuId?: number): SampleItemDraft {
  return { sku_id: defaultSkuId, quantity: 0.1 };
}

const sampleForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: undefined as number | undefined,
  sample_fee: 0,
  tracking_no: "",
  remark: "",
  items: [makeSampleLine()] as SampleItemDraft[],
});

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function formatSampleItemsSummary(items?: SampleItem[]): string {
  if (!items || !items.length) return "-";
  return items
    .map((it) => {
      const label = it.product_name || it.sku_code || `SKU#${it.sku_id}`;
      return `${label} × ${formatQty(it.quantity)}${it.base_unit || ""}`;
    })
    .join("、");
}

function addSampleLine() {
  sampleForm.items.push(makeSampleLine());
}

async function openSampleDialog() {
  try {
    skuCatalog.value = await productApi.listSkuCostCatalog();
  } catch {
    return;
  }
  sampleForm.shop_id = appStore.shops[0]?.id;
  sampleForm.customer_id = undefined;
  sampleForm.sample_fee = 0;
  sampleForm.tracking_no = "";
  sampleForm.remark = "";
  sampleForm.items = [makeSampleLine(skuCatalog.value[0]?.sku_id)];
  sampleDialog.value = true;
}

async function openDeliveryDetail(id: number) {
  try {
    activeDelivery.value = await fulfillmentApi.getDelivery(id);
    deliveryDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openSampleDetail(id: number) {
  try {
    activeSample.value = await fulfillmentApi.getSample(id);
    sampleDetailDrawer.value = true;
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function loadAll() {
  const [d, r, s] = await Promise.all([
    fulfillmentApi.listDeliveries({ page_size: 100 }),
    fulfillmentApi.listReturns({ page_size: 100 }),
    fulfillmentApi.listSamples({ page_size: 100 }),
  ]);
  deliveries.value = d.items;
  returns.value = r.items;
  samples.value = s.items;
}

async function signDelivery(id: number) {
  try {
    await fulfillmentApi.signDelivery(id);
    ElMessage.success("发货单已签收");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function submitReturn() {
  try {
    await fulfillmentApi.createReturn({
      order_id: returnForm.order_id,
      warehouse_id: returnForm.warehouse_id || 0,
      return_reason: returnForm.return_reason,
      items: [
        {
          order_item_id: returnForm.order_item_id,
          return_qty: returnForm.return_qty,
          return_type: 1,
          quality_status: returnForm.quality_status,
        },
      ],
    });
    returnDialog.value = false;
    ElMessage.success("退货入库已登记");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function submitSample() {
  if (!sampleForm.shop_id) {
    ElMessage.warning("请选择来源店铺");
    return;
  }
  if (!sampleForm.customer_id) {
    ElMessage.warning("请选择客户");
    return;
  }
  const validItems = sampleForm.items
    .filter((it) => it.sku_id && Number(it.quantity) > 0)
    .map((it) => ({ sku_id: it.sku_id, quantity: it.quantity }));
  if (!validItems.length) {
    ElMessage.warning("请至少添加一个有效的打样品项");
    return;
  }
  submittingSample.value = true;
  try {
    await fulfillmentApi.createSample({
      shop_id: sampleForm.shop_id,
      customer_id: sampleForm.customer_id,
      sample_fee: sampleForm.sample_fee,
      tracking_no: sampleForm.tracking_no,
      remark: sampleForm.remark,
      items: validItems,
    });
    sampleDialog.value = false;
    ElMessage.success(`打样单已创建（共 ${validItems.length} 个品）`);
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    submittingSample.value = false;
  }
}

async function setSampleStatus(id: number, status: string) {
  try {
    await fulfillmentApi.updateSampleStatus(id, { status });
    ElMessage.success("打样状态已更新");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

onMounted(loadAll);
</script>
