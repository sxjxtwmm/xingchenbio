<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <el-tab-pane label="供应商档案" name="suppliers">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="keyword"
              placeholder="供应商编码 / 名称 / 信用代码"
              clearable
              style="width: 250px"
              @keyup.enter="searchSuppliers"
            />
            <el-select
              v-model="taxpayerFilter"
              placeholder="纳税人资质"
              clearable
              style="width: 140px"
              @change="searchSuppliers"
            >
              <el-option label="一般纳税人" value="GENERAL" />
              <el-option label="小规模" value="SMALL_SCALE" />
            </el-select>
            <el-button @click="searchSuppliers">查询</el-button>
            <el-button
              v-if="keyword || taxpayerFilter"
              link
              type="info"
              @click="keyword = ''; taxpayerFilter = ''; searchSuppliers()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'supplier:write'" type="primary" icon="Plus" @click="openCreateSupplier">新增供应商</el-button>
          </div>
        </div>

        <ConfigurableTable table-key="supplier.list" :data="suppliers" v-loading="loadingSuppliers" stripe size="small" empty-text="暂无供应商档案">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="supplier_code" label="供应商编码" width="140" class-name="mono">
            <template #default="{ row }">{{ row.supplier_code || "-" }}</template>
          </el-table-column>
          <el-table-column prop="supplier_name" label="供应商全称" min-width="200" show-overflow-tooltip />
          <el-table-column label="纳税人资质" width="120">
            <template #default="{ row }">
              <el-tag v-if="row.taxpayer_type === 'GENERAL'" type="primary" size="small">一般纳税人</el-tag>
              <el-tag v-else-if="row.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small">小规模</el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="contact_person" label="联系人" width="100" />
          <el-table-column prop="contact_phone" label="联系电话" width="130" />
          <el-table-column prop="bank_name" label="开户行" width="150" show-overflow-tooltip />
          <el-table-column prop="credit_code" label="信用代码" width="160" class-name="mono" />
          <el-table-column label="操作" :width="canWriteSupplier ? 185 : 95" fixed="right">
            <template #default="{ row }">
              <el-button v-perm="'supplier:write'" link type="primary" size="small" @click="openEditSupplier(row)">编辑</el-button>
              <el-button link type="info" size="small" @click="openSupplierContacts(row)">多联系人</el-button>
              <span v-perm="'supplier:write'" class="action-sep" aria-hidden="true" />
              <el-button
                v-perm="'supplier:write'"
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-sup:${row.id}`)"
                @click="removeSupplier(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="supPage"
            v-model:page-size="supPageSize"
            :page-sizes="[20, 50, 100]"
            :total="supTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadSuppliers"
            @size-change="searchSuppliers"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane v-if="canViewQuotes" label="供应商报价台账" name="quotes">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="quoteKeyword"
              placeholder="报价单号 / 备注"
              clearable
              style="width: 175px"
              @keyup.enter="searchQuotes"
            />
            <el-select
              v-model="quoteSupplierFilter"
              placeholder="全部供应商"
              clearable
              filterable
              style="width: 185px"
              @change="searchQuotes"
            >
              <el-option
                v-for="s in appStore.suppliers.length ? appStore.suppliers : suppliers"
                :key="s.id"
                :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                :value="s.id"
              />
            </el-select>
            <el-select
              v-model="quoteSkuFilter"
              placeholder="全部原料 SKU"
              clearable
              filterable
              style="width: 195px"
              @change="searchQuotes"
            >
              <el-option
                v-for="s in appStore.skus"
                :key="s.sku_id"
                :label="`${s.sku_code} · ${s.product_name}${s.package_size ? ` (${s.package_size})` : ''}`"
                :value="s.sku_id"
              />
            </el-select>
            <el-checkbox v-model="activeOnly" @change="searchQuotes">仅看当前有效报价</el-checkbox>
            <el-button @click="searchQuotes">查询</el-button>
            <el-button
              v-if="quoteKeyword || quoteSupplierFilter !== undefined || quoteSkuFilter !== undefined || activeOnly"
              link
              type="info"
              @click="quoteKeyword = ''; quoteSupplierFilter = undefined; quoteSkuFilter = undefined; activeOnly = false; searchQuotes()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'supplier:write'" type="primary" icon="Plus" @click="openQuoteDialog">登记供应商报价</el-button>
          </div>
        </div>

        <ConfigurableTable table-key="supplier.quote" :data="quotes" v-loading="loadingQuotes" stripe size="small" empty-text="暂无供应商报价">
          <el-table-column prop="quote_no" label="报价单号" width="175" class-name="mono" />
          <el-table-column label="供应商" min-width="175" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.supplierName(row.supplier_id, row.supplier_name) }}</template>
          </el-table-column>
          <el-table-column label="原料 / SKU" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.skuLabel(row.sku_id) }}</template>
          </el-table-column>
          <el-table-column label="报价单价" width="110" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.quote_price) }}</template>
          </el-table-column>
          <el-table-column label="含税" width="70">
            <template #default="{ row }">{{ row.is_tax_included === 1 ? "含税" : "不含" }}</template>
          </el-table-column>
          <el-table-column prop="min_order_qty" label="MOQ" width="80" align="right" class-name="tabular" />
          <el-table-column prop="valid_start_date" label="生效日" width="105" />
          <el-table-column prop="valid_end_date" label="截止日" width="105">
            <template #default="{ row }">{{ row.valid_end_date || "长期有效" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="75">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "有效" : "作废" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.remark || "-" }}</template>
          </el-table-column>
          <el-table-column v-if="canWriteSupplier" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 1" link type="info" size="small" @click="openEditQuote(row)">
                编辑
              </el-button>
              <span v-if="row.status === 1" class="action-sep" aria-hidden="true" />
              <el-button
                v-if="row.status === 1"
                link
                type="danger"
                size="small"
                :loading="isLocked(`void-quote:${row.id}`)"
                @click="voidQuote(row.id)"
              >
                作废
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
        <div class="page-pagination">
          <el-pagination
            v-model:current-page="quotePage"
            v-model:page-size="quotePageSize"
            :page-sizes="[20, 50, 100]"
            :total="quoteTotal"
            layout="total, sizes, prev, pager, next"
            @current-change="loadQuotes"
            @size-change="searchQuotes"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog
      v-model="supDialog"
      :title="editingSupplierId ? '编辑供应商' : '新增供应商'"
      width="540px"
      @closed="supFormRef?.clearValidate()"
    >
      <el-form ref="supFormRef" :model="supForm" :rules="supRules" label-width="110px">
        <el-form-item label="供应商编码" prop="supplier_code">
          <el-input v-model="supForm.supplier_code" placeholder="请输入供应商编码（必填）" />
        </el-form-item>
        <el-form-item label="供应商全称" prop="supplier_name">
          <el-input v-model="supForm.supplier_name" placeholder="请输入供应商全称（必填）" />
        </el-form-item>
        <el-form-item label="纳税人资质" required>
          <el-radio-group v-model="supForm.taxpayer_type">
            <el-radio value="GENERAL">一般纳税人</el-radio>
            <el-radio value="SMALL_SCALE">小规模</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="联系人"><el-input v-model="supForm.contact_person" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="supForm.contact_phone" /></el-form-item>
        <el-form-item label="联系地址"><el-input v-model="supForm.address" placeholder="选填，工厂或办公地址" /></el-form-item>
        <el-form-item label="注册资本"><el-input v-model="supForm.registered_capital" placeholder="选填，如 500万元" /></el-form-item>
        <el-form-item label="开户银行"><el-input v-model="supForm.bank_name" /></el-form-item>
        <el-form-item label="对公账号"><el-input v-model="supForm.bank_account" /></el-form-item>
        <el-form-item label="联行号"><el-input v-model="supForm.bank_cnaps" /></el-form-item>
        <el-form-item label="统一信用代码"><el-input v-model="supForm.credit_code" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="supDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingSupplier" @click="submitSupplier">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="quoteDialog" title="登记供应商报价（支持一次登记多个 SKU）" width="900px">
      <el-form v-loading="loadingQuoteSkus" :model="quoteForm" label-width="95px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="供应商" required>
              <el-select v-model="quoteForm.supplier_id" filterable placeholder="请选择供应商" style="width: 100%">
                <el-option
                  v-for="s in activeSupplierOptions"
                  :key="s.id"
                  :label="s.supplier_code ? `${s.supplier_code} · ${s.supplier_name}` : s.supplier_name"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="默认含税">
              <el-radio-group v-model="quoteForm.is_tax_included" @change="syncTaxToQuoteItems">
                <el-radio :value="1">含税</el-radio>
                <el-radio :value="0">不含税</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="生效日期">
              <el-date-picker
                v-model="quoteForm.valid_start_date"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="默认今日生效"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="截止日期">
              <el-date-picker
                v-model="quoteForm.valid_end_date"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="留空长期有效"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="整单备注">
              <el-input v-model="quoteForm.remark" placeholder="选填，如交期/付款方式" />
            </el-form-item>
          </el-col>
        </el-row>

        <div class="quote-items-header">
          <span class="quote-items-title">
            报价原料明细
            <el-tag size="small" type="info" effect="plain" style="margin-left: 6px">
              已选 {{ quoteForm.items.filter((i) => i.sku_id).length }} 个 SKU
            </el-tag>
          </span>
          <el-button type="primary" plain size="small" icon="Plus" @click="openQuoteSkuPickerMultiple">
            从原料库选择 / 批量添加
          </el-button>
        </div>

        <el-table :data="quoteForm.items" size="small" border style="margin-bottom: 10px">
          <template #empty>
            <div class="quote-items-empty">
              <span>暂未选择原料，支持按品名分组、CAS / 编码搜索及一次批量勾选多个 SKU</span>
              <el-button type="primary" size="small" icon="Plus" @click="openQuoteSkuPickerMultiple">
                选择原料 SKU
              </el-button>
            </div>
          </template>
          <el-table-column label="已选原料 / SKU *" min-width="260">
            <template #default="{ row, $index }">
              <div v-if="row.sku_id" class="selected-sku-cell">
                <div class="selected-sku-top">
                  <strong class="selected-sku-name">
                    {{ quoteSkuById(row.sku_id)?.product_name || appStore.skuLabel(row.sku_id) }}
                  </strong>
                  <el-tag size="small" effect="plain">
                    {{ quoteSkuById(row.sku_id)?.package_size || "-" }}
                  </el-tag>
                </div>
                <div class="selected-sku-sub">
                  <span class="mono">{{ quoteSkuById(row.sku_id)?.sku_code || `SKU#${row.sku_id}` }}</span>
                  <span v-if="quoteSkuById(row.sku_id)?.purity">· {{ quoteSkuById(row.sku_id)?.purity }}</span>
                  <el-button link type="primary" size="small" @click="openQuoteSkuPickerSingle($index)">
                    更换
                  </el-button>
                </div>
              </div>
              <el-button v-else link type="primary" size="small" @click="openQuoteSkuPickerSingle($index)">
                + 点击选择原料 SKU
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="报价单价 (¥) *" width="140">
            <template #default="{ row }">
              <el-input-number
                v-model="row.quote_price"
                :min="0.0001"
                :precision="4"
                size="small"
                controls-position="right"
                style="width: 120px"
              />
            </template>
          </el-table-column>
          <el-table-column label="最小起订量" width="115">
            <template #default="{ row }">
              <el-input-number
                v-model="row.min_order_qty"
                :min="0.01"
                size="small"
                controls-position="right"
                style="width: 95px"
              />
            </template>
          </el-table-column>
          <el-table-column label="含税" width="72" align="center">
            <template #default="{ row }">
              <el-switch v-model="row.is_tax_included" :active-value="1" :inactive-value="0" size="small" />
            </template>
          </el-table-column>
          <el-table-column label="行备注" min-width="135">
            <template #default="{ row }">
              <el-input v-model="row.remark" size="small" placeholder="选填" />
            </template>
          </el-table-column>
          <el-table-column width="54" align="center">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="quoteForm.items.splice($index, 1)">
                删
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="display: flex; justify-content: space-between; align-items: center">
          <el-button size="small" @click="openQuoteSkuPickerMultiple">+ 继续添加原料</el-button>
          <span style="font-size: 12px; color: var(--xc-text-muted)">
            共 {{ quoteForm.items.length }} 个 SKU（保存后将生成同一批次前缀报价单号，采购下单自动匹配）
          </span>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="quoteDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingQuote" @click="submitQuote">
          保存全部报价 ({{ quoteForm.items.length }} 条)
        </el-button>
      </template>
    </el-dialog>

    <!-- Edit Single Quote Dialog -->
    <el-dialog
      v-model="editQuoteDialog"
      :title="`编辑报价 - ${editQuoteForm.quote_no}`"
      width="480px"
      @closed="editQuoteFormRef?.clearValidate()"
    >
      <el-form ref="editQuoteFormRef" :model="editQuoteForm" :rules="editQuoteRules" label-width="95px">
        <el-form-item label="原料 SKU">
          <el-input :model-value="appStore.skuLabel(editQuoteForm.sku_id)" disabled />
        </el-form-item>
        <el-form-item label="报价单价" prop="quote_price">
          <el-input-number v-model="editQuoteForm.quote_price" :min="0.0001" :precision="4" style="width: 100%" />
        </el-form-item>
        <el-form-item label="最小起订量" prop="min_order_qty">
          <el-input-number v-model="editQuoteForm.min_order_qty" :min="0.01" style="width: 100%" />
        </el-form-item>
        <el-form-item label="是否含税">
          <el-radio-group v-model="editQuoteForm.is_tax_included">
            <el-radio :value="1">含税</el-radio>
            <el-radio :value="0">不含税</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="生效日期">
          <el-date-picker v-model="editQuoteForm.valid_start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="截止日期" prop="valid_end_date">
          <el-date-picker v-model="editQuoteForm.valid_end_date" type="date" value-format="YYYY-MM-DD" placeholder="留空长期有效" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="editQuoteForm.remark" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editQuoteDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEditQuote" @click="submitEditQuote">保存修改</el-button>
      </template>
    </el-dialog>

    <!-- Supplier Multi-Contacts Drawer -->
    <el-drawer
      v-model="contactDrawer"
      :title="`供应商多联系人 - ${activeSupplier?.supplier_name || ''}`"
      size="620px"
      @closed="contactFormRef?.clearValidate()"
    >
      <div
        v-perm="'supplier:write'"
        style="margin-bottom: 14px; padding: 12px; border: 1px solid var(--el-border-color-lighter); border-radius: 8px"
      >
        <div style="font-size: 13px; font-weight: 600; margin-bottom: 10px">新增联系人</div>
        <el-form ref="contactFormRef" :model="contactForm" :rules="contactRules" label-width="75px" size="small">
          <el-row :gutter="10">
            <el-col :span="12">
              <el-form-item label="姓名" prop="contact_name">
                <el-input v-model="contactForm.contact_name" placeholder="如：王经理" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="电话">
                <el-input v-model="contactForm.contact_phone" placeholder="手机号/座机" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="10">
            <el-col :span="12">
              <el-form-item label="职位">
                <el-input v-model="contactForm.position" placeholder="如：销售/跟单/财务/厂长" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="默认">
                <el-switch v-model="contactForm.is_default" :active-value="1" :inactive-value="0" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="备注">
            <el-input v-model="contactForm.remark" placeholder="微信号、负责产品线等" />
          </el-form-item>
          <el-form-item style="margin-bottom: 0">
            <el-button type="primary" :loading="savingContact" @click="submitSupplierContact">添加联系人</el-button>
          </el-form-item>
        </el-form>
      </div>

      <el-table :data="supplierContacts" v-loading="loadingContacts" border stripe size="small" empty-text="暂无多联系人记录">
        <el-table-column prop="contact_name" label="姓名" width="100">
          <template #default="{ row }">
            <span>{{ row.contact_name }}</span>
            <el-tag v-if="row.is_default === 1" type="success" size="small" style="margin-left: 4px">默认</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="position" label="职位" width="100">
          <template #default="{ row }">{{ row.position || "-" }}</template>
        </el-table-column>
        <el-table-column prop="contact_phone" label="联系电话" width="130">
          <template #default="{ row }">{{ row.contact_phone || "-" }}</template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || "-" }}</template>
        </el-table-column>
        <el-table-column v-if="canWriteSupplier" label="操作" width="70" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="danger"
              size="small"
              :loading="isLocked(`del-sc:${row.id}`)"
              @click="removeSupplierContact(row.id)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <SkuPickerDialog
      v-model="quoteSkuPickerVisible"
      :catalog="skuOptions"
      :mode="quoteSkuPickerMode"
      :existing-sku-ids="quoteExistingSkuIds"
      :current-sku-id="quoteSkuPickerCurrentId"
      @confirm="onQuoteSkuPickerConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { SUPPLIER_SOURCE_VIEW_PERMS } from "@/constants/permissions";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { CompanyContact, SkuCostItem, Supplier, SupplierQuote, TaxpayerType } from "@/types/api";
import { formatMoney } from "@/utils/format";
import { confirmAction } from "@/utils/confirm";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";
import { useActionLock } from "@/composables/useActionLock";

const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runSupLatest } = useLatestAsync();
const { run: runQuoteLatest } = useLatestAsync();
const { run: runContactLatest } = useLatestAsync();
const { isBusy: isLocked, runLocked: withLock } = useActionLock();

const canWriteSupplier = computed(() => authStore.hasPerm("supplier:write"));
const canViewQuotes = computed(() => authStore.hasAnyPerm(SUPPLIER_SOURCE_VIEW_PERMS));
const activeTab = ref("suppliers");
const quotesLoaded = ref(false);

const keyword = ref("");
const taxpayerFilter = ref<TaxpayerType | "">("");
const activeOnly = ref(false);

const loadingSuppliers = ref(false);
const supPage = ref(1);
const supPageSize = ref(20);
const supTotal = ref(0);
const suppliers = ref<Supplier[]>([]);

const loadingQuotes = ref(false);
const quoteKeyword = ref("");
const quoteSupplierFilter = ref<number | undefined>(undefined);
const quoteSkuFilter = ref<number | undefined>(undefined);
const quotePage = ref(1);
const quotePageSize = ref(20);
const quoteTotal = ref(0);
const quotes = ref<SupplierQuote[]>([]);
const skuOptions = ref<SkuCostItem[]>([]);
const loadingQuoteSkus = ref(false);

const activeSupplierOptions = computed(() =>
  appStore.activeSuppliers.length ? appStore.activeSuppliers : suppliers.value.filter((s) => s.status === 1),
);

const supDialog = ref(false);
const savingSupplier = ref(false);
const supFormRef = ref<FormInstance>();
const editingSupplierId = ref<number | null>(null);
const quoteDialog = ref(false);
const savingQuote = ref(false);
const editQuoteDialog = ref(false);
const editQuoteFormRef = ref<FormInstance>();
const savingEditQuote = ref(false);

interface QuoteLineDraft {
  sku_id: number | undefined;
  quote_price: number;
  min_order_qty: number;
  is_tax_included: number;
  remark: string;
}

const contactDrawer = ref(false);
const loadingContacts = ref(false);
const savingContact = ref(false);
const contactFormRef = ref<FormInstance>();
const activeSupplier = ref<Supplier | null>(null);
const supplierContacts = ref<CompanyContact[]>([]);
const contactForm = reactive({
  contact_name: "",
  contact_phone: "",
  position: "",
  is_default: 0,
  remark: "",
});

const supRules: FormRules = {
  supplier_code: [
    {
      required: true,
      validator: (_rule, value: string, callback) => {
        if (!String(value || "").trim()) callback(new Error("请填写供应商编码"));
        else callback();
      },
      trigger: ["blur", "change"],
    },
  ],
  supplier_name: [
    {
      required: true,
      validator: (_rule, value: string, callback) => {
        if (!String(value || "").trim()) callback(new Error("请填写供应商全称"));
        else callback();
      },
      trigger: ["blur", "change"],
    },
  ],
};

const editQuoteRules: FormRules = {
  quote_price: [
    {
      required: true,
      validator: (_rule, val: number, cb) => {
        if (!val || val <= 0) cb(new Error("报价单价必须大于 0"));
        else cb();
      },
      trigger: ["blur", "change"],
    },
  ],
  valid_end_date: [
    {
      validator: (_rule, val: string | undefined, cb) => {
        if (editQuoteForm.valid_start_date && val && val < editQuoteForm.valid_start_date) {
          cb(new Error("报价截止日期不能早于生效日期"));
        } else {
          cb();
        }
      },
      trigger: "change",
    },
  ],
};

const contactRules: FormRules = {
  contact_name: [{ required: true, whitespace: true, message: "请填写联系人姓名", trigger: "blur" }],
};

const supForm = reactive({
  supplier_code: "",
  supplier_name: "",
  taxpayer_type: "GENERAL" as TaxpayerType,
  contact_person: "",
  contact_phone: "",
  address: "",
  registered_capital: "",
  bank_name: "",
  bank_account: "",
  bank_cnaps: "",
  credit_code: "",
});

function makeQuoteLine(skuId?: number, taxIncluded = 1): QuoteLineDraft {
  return {
    sku_id: skuId,
    quote_price: 100,
    min_order_qty: 1,
    is_tax_included: taxIncluded,
    remark: "",
  };
}

const quoteForm = reactive({
  supplier_id: undefined as number | undefined,
  is_tax_included: 1,
  valid_start_date: undefined as string | undefined,
  valid_end_date: undefined as string | undefined,
  remark: "",
  items: [makeQuoteLine()] as QuoteLineDraft[],
});

const editQuoteForm = reactive({
  id: 0,
  quote_no: "",
  sku_id: 0,
  quote_price: 100,
  min_order_qty: 1,
  is_tax_included: 1,
  valid_start_date: undefined as string | undefined,
  valid_end_date: undefined as string | undefined,
  remark: "",
});

const quoteSkuMap = computed(() => {
  const m = new Map<number, SkuCostItem>();
  skuOptions.value.forEach((s) => m.set(s.sku_id, s));
  return m;
});

function quoteSkuById(skuId?: number): SkuCostItem | undefined {
  return skuId ? quoteSkuMap.value.get(skuId) : undefined;
}

const quoteSkuPickerVisible = ref(false);
const quoteSkuPickerMode = ref<"multiple" | "single">("multiple");
const quoteSkuPickerRowIndex = ref<number | null>(null);
const quoteSkuPickerCurrentId = computed(() => {
  if (quoteSkuPickerMode.value !== "single" || quoteSkuPickerRowIndex.value === null) return undefined;
  return quoteForm.items[quoteSkuPickerRowIndex.value]?.sku_id;
});
const quoteExistingSkuIds = computed(() =>
  quoteForm.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

function openQuoteSkuPickerMultiple() {
  quoteSkuPickerMode.value = "multiple";
  quoteSkuPickerRowIndex.value = null;
  quoteSkuPickerVisible.value = true;
}

function openQuoteSkuPickerSingle(rowIndex: number) {
  quoteSkuPickerMode.value = "single";
  quoteSkuPickerRowIndex.value = rowIndex;
  quoteSkuPickerVisible.value = true;
}

function onQuoteSkuPickerConfirm(picked: SkuCostItem[]) {
  if (!picked.length) return;
  if (quoteSkuPickerMode.value === "single" && quoteSkuPickerRowIndex.value !== null) {
    const chosen = picked[0];
    if (isQuoteSkuTaken(chosen.sku_id, quoteSkuPickerRowIndex.value)) {
      ElMessage.warning("该原料 SKU 已在当前报价单中，请勿重复选择");
      return;
    }
    const row = quoteForm.items[quoteSkuPickerRowIndex.value];
    if (row) {
      row.sku_id = chosen.sku_id;
      const refCost = Number(chosen.cost_price || 0);
      if (refCost > 0) row.quote_price = refCost;
    }
    return;
  }

  quoteForm.items = quoteForm.items.filter((it) => Boolean(it.sku_id));
  const taken = new Set(quoteForm.items.map((it) => it.sku_id).filter(Boolean));
  let added = 0;
  let skipped = 0;
  for (const item of picked) {
    if (taken.has(item.sku_id)) {
      skipped += 1;
      continue;
    }
    const line = makeQuoteLine(item.sku_id, quoteForm.is_tax_included);
    const refCost = Number(item.cost_price || 0);
    if (refCost > 0) line.quote_price = refCost;
    quoteForm.items.push(line);
    taken.add(item.sku_id);
    added += 1;
  }
  if (added && skipped) {
    ElMessage.success(`已加入 ${added} 个 SKU，已跳过 ${skipped} 个重复项`);
  } else if (added) {
    ElMessage.success(`已加入 ${added} 个原料 SKU`);
  } else if (skipped) {
    ElMessage.info("所选 SKU 均已在当前报价单中");
  }
}

function isQuoteSkuTaken(skuId: number, currentIndex: number): boolean {
  return quoteForm.items.some((it, idx) => idx !== currentIndex && it.sku_id === skuId);
}

function syncTaxToQuoteItems() {
  quoteForm.items.forEach((it) => {
    it.is_tax_included = quoteForm.is_tax_included;
  });
}

async function loadSuppliers() {
  loadingSuppliers.value = true;
  try {
    const res = await runSupLatest((signal) =>
      partnerApi.listSuppliers(
        {
          page: supPage.value,
          page_size: supPageSize.value,
          keyword: keyword.value.trim() || undefined,
          taxpayer_type: taxpayerFilter.value || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      suppliers.value = res.data.items;
      supTotal.value = res.data.pagination.total;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loadingSuppliers.value = false;
  }
}

function searchSuppliers() {
  supPage.value = 1;
  loadSuppliers();
}

async function loadQuotes() {
  loadingQuotes.value = true;
  try {
    const res = await runQuoteLatest((signal) =>
      partnerApi.listQuotes(
        {
          page: quotePage.value,
          page_size: quotePageSize.value,
          keyword: quoteKeyword.value.trim() || undefined,
          supplier_id: quoteSupplierFilter.value,
          sku_id: quoteSkuFilter.value,
          active_only: activeOnly.value,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      quotes.value = res.data.items;
      quoteTotal.value = res.data.pagination.total;
      quotesLoaded.value = true;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loadingQuotes.value = false;
  }
}

function searchQuotes() {
  quotePage.value = 1;
  loadQuotes();
}

watch(activeTab, (tab) => {
  if (tab === "quotes" && canViewQuotes.value && !quotesLoaded.value) {
    loadQuotes();
  }
});

function openQuoteDialog() {
  const supList = activeSupplierOptions.value;
  quoteForm.supplier_id = quoteSupplierFilter.value ?? supList[0]?.id;
  quoteForm.is_tax_included = 1;
  quoteForm.valid_start_date = undefined;
  quoteForm.valid_end_date = undefined;
  quoteForm.remark = "";
  quoteForm.items = [];
  quoteDialog.value = true;

  skuOptions.value = appStore.skus;
  loadingQuoteSkus.value = true;
  productApi
    .listSkuCostCatalog({ limit: 500 }, { silent: true })
    .then((list) => {
      skuOptions.value = list;
    })
    .catch(() => {
      skuOptions.value = appStore.skus;
    })
    .finally(() => {
      loadingQuoteSkus.value = false;
    });
}

function openEditQuote(row: SupplierQuote) {
  Object.assign(editQuoteForm, {
    id: row.id,
    quote_no: row.quote_no,
    sku_id: row.sku_id,
    quote_price: Number(row.quote_price),
    min_order_qty: Number(row.min_order_qty || 1),
    is_tax_included: row.is_tax_included ?? 1,
    valid_start_date: row.valid_start_date || undefined,
    valid_end_date: row.valid_end_date || undefined,
    remark: row.remark || "",
  });
  editQuoteDialog.value = true;
}

function openCreateSupplier() {
  editingSupplierId.value = null;
  Object.assign(supForm, {
    supplier_code: "",
    supplier_name: "",
    taxpayer_type: "GENERAL" as TaxpayerType,
    contact_person: "",
    contact_phone: "",
    address: "",
    registered_capital: "",
    bank_name: "",
    bank_account: "",
    bank_cnaps: "",
    credit_code: "",
  });
  supDialog.value = true;
}

function openEditSupplier(row: Supplier) {
  editingSupplierId.value = row.id;
  Object.assign(supForm, {
    supplier_code: row.supplier_code || "",
    supplier_name: row.supplier_name || "",
    taxpayer_type: (row.taxpayer_type === "SMALL_SCALE" ? "SMALL_SCALE" : "GENERAL") as TaxpayerType,
    contact_person: row.contact_person || "",
    contact_phone: row.contact_phone || "",
    address: row.address || "",
    registered_capital: row.registered_capital || "",
    bank_name: row.bank_name || "",
    bank_account: row.bank_account || "",
    bank_cnaps: row.bank_cnaps || "",
    credit_code: row.credit_code || "",
  });
  supDialog.value = true;
}

async function submitSupplier() {
  const valid = await supFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  const payload = {
    ...supForm,
    supplier_code: supForm.supplier_code.trim(),
    supplier_name: supForm.supplier_name.trim(),
    address: supForm.address.trim(),
    registered_capital: supForm.registered_capital.trim(),
  };
  savingSupplier.value = true;
  try {
    if (editingSupplierId.value) {
      await partnerApi.updateSupplier(editingSupplierId.value, payload);
      ElMessage.success("供应商已更新");
    } else {
      await partnerApi.createSupplier(payload);
      ElMessage.success("供应商已创建");
    }
    supDialog.value = false;
    await loadSuppliers();
    appStore.refreshSuppliers().catch(() => {});
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingSupplier.value = false;
  }
}

async function removeSupplier(id: number) {
  if (!(await confirmAction("确认删除该供应商？", "删除供应商"))) return;
  await withLock(`del-sup:${id}`, async () => {
    try {
      await partnerApi.deleteSupplier(id);
      ElMessage.success("已删除");
      await loadSuppliers();
      appStore.refreshSuppliers().catch(() => {});
    } catch {
      // Error toast handled by interceptor
    }
  });
}

async function submitQuote() {
  if (!quoteForm.supplier_id) {
    ElMessage.warning("请选择供应商");
    return;
  }
  if (
    quoteForm.valid_start_date &&
    quoteForm.valid_end_date &&
    quoteForm.valid_end_date < quoteForm.valid_start_date
  ) {
    ElMessage.warning("报价截止日期不能早于生效日期");
    return;
  }
  const seenSku = new Set<number>();
  const validItems: Array<{
    sku_id: number;
    quote_price: number;
    min_order_qty: number;
    is_tax_included: number;
    remark: string;
  }> = [];
  for (let i = 0; i < quoteForm.items.length; i += 1) {
    const line = quoteForm.items[i];
    if (!line.sku_id) {
      ElMessage.warning(`第 ${i + 1} 行请选择原料 SKU`);
      return;
    }
    if (seenSku.has(line.sku_id)) {
      ElMessage.warning(`第 ${i + 1} 行存在重复的原料 SKU，请合并或移除`);
      return;
    }
    if (!line.quote_price || line.quote_price <= 0) {
      ElMessage.warning(`第 ${i + 1} 行报价单价必须大于 0`);
      return;
    }
    seenSku.add(line.sku_id);
    validItems.push({
      sku_id: line.sku_id,
      quote_price: line.quote_price,
      min_order_qty: line.min_order_qty || 1,
      is_tax_included: line.is_tax_included,
      remark: line.remark.trim(),
    });
  }
  if (!validItems.length) {
    ElMessage.warning("请至少添加一条 SKU 报价");
    return;
  }
  savingQuote.value = true;
  try {
    const res = await partnerApi.createQuotesBatch({
      supplier_id: quoteForm.supplier_id,
      is_tax_included: quoteForm.is_tax_included,
      ...(quoteForm.valid_start_date ? { valid_start_date: quoteForm.valid_start_date } : {}),
      ...(quoteForm.valid_end_date ? { valid_end_date: quoteForm.valid_end_date } : {}),
      remark: quoteForm.remark.trim(),
      items: validItems,
    });
    quoteDialog.value = false;
    ElMessage.success(`已登记 ${res.count} 条报价（批次号：${res.batch_quote_no}）`);
    await loadQuotes();
    appStore.refreshSkus().catch(() => {});
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingQuote.value = false;
  }
}

async function submitEditQuote() {
  if (!editQuoteForm.id) return;
  const valid = await editQuoteFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingEditQuote.value = true;
  try {
    await partnerApi.updateQuote(editQuoteForm.id, {
      quote_price: editQuoteForm.quote_price,
      min_order_qty: editQuoteForm.min_order_qty || 1,
      is_tax_included: editQuoteForm.is_tax_included,
      ...(editQuoteForm.valid_start_date ? { valid_start_date: editQuoteForm.valid_start_date } : {}),
      valid_end_date: editQuoteForm.valid_end_date || null,
      remark: editQuoteForm.remark.trim(),
    });
    editQuoteDialog.value = false;
    ElMessage.success("报价已更新");
    await loadQuotes();
    appStore.refreshSkus().catch(() => {});
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingEditQuote.value = false;
  }
}

async function voidQuote(id: number) {
  if (!(await confirmAction("确认作废该供应商报价？", "作废报价"))) return;
  await withLock(`void-quote:${id}`, async () => {
    try {
      await partnerApi.voidQuote(id);
      ElMessage.success("报价已作废");
      await loadQuotes();
      appStore.refreshSkus().catch(() => {});
    } catch {
      // Error toast handled by interceptor
    }
  });
}

async function loadSupplierContacts(supplierId: number) {
  loadingContacts.value = true;
  try {
    const res = await runContactLatest((signal) =>
      partnerApi.listSupplierContacts(supplierId, { signal }),
    );
    if (res.latest && res.data) supplierContacts.value = res.data;
  } catch (err) {
    if (!isAbortError(err)) supplierContacts.value = [];
  } finally {
    loadingContacts.value = false;
  }
}

async function openSupplierContacts(row: Supplier) {
  activeSupplier.value = row;
  supplierContacts.value = [];
  Object.assign(contactForm, {
    contact_name: "",
    contact_phone: "",
    position: "",
    is_default: 0,
    remark: "",
  });
  contactDrawer.value = true;
  await loadSupplierContacts(row.id);
}

async function submitSupplierContact() {
  if (!activeSupplier.value) return;
  const valid = await contactFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingContact.value = true;
  try {
    await partnerApi.addSupplierContact(activeSupplier.value.id, {
      contact_name: contactForm.contact_name.trim(),
      contact_phone: contactForm.contact_phone.trim(),
      position: contactForm.position.trim(),
      is_default: contactForm.is_default,
      remark: contactForm.remark.trim(),
    });
    ElMessage.success("供应商联系人已添加");
    Object.assign(contactForm, {
      contact_name: "",
      contact_phone: "",
      position: "",
      is_default: 0,
      remark: "",
    });
    await loadSupplierContacts(activeSupplier.value.id);
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingContact.value = false;
  }
}

async function removeSupplierContact(contactId: number) {
  if (!activeSupplier.value) return;
  if (!(await confirmAction("确认删除该联系人？", "删除联系人"))) return;
  await withLock(`del-sc:${contactId}`, async () => {
    try {
      await partnerApi.deleteContact(contactId);
      ElMessage.success("联系人已删除");
      if (activeSupplier.value) await loadSupplierContacts(activeSupplier.value.id);
    } catch {
      // Error toast handled by interceptor
    }
  });
}

onMounted(() => {
  loadSuppliers();
});
</script>

<style scoped>
.quote-items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
}

.quote-items-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.quote-items-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 20px 12px;
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.selected-sku-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  line-height: 1.35;
}

.selected-sku-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.selected-sku-name {
  font-size: 13px;
  color: var(--xc-text);
}

.selected-sku-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--xc-text-muted);
}
</style>
