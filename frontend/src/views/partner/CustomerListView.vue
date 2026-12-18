<template>
  <div class="page-card">
    <el-tabs v-model="poolScope" style="margin-bottom: 10px" @tab-change="onPoolScopeChange">
      <template v-if="canViewAllCustomers">
        <el-tab-pane label="全部客户" name="ALL" />
        <el-tab-pane label="已归属客户" name="PRIVATE" />
        <el-tab-pane label="公海客户池" name="PUBLIC" />
      </template>
      <template v-else>
        <el-tab-pane label="本店 / 我的客户" name="PRIVATE" />
        <el-tab-pane label="公海客户池" name="PUBLIC" />
        <el-tab-pane label="全部可见客户" name="ALL" />
      </template>
    </el-tabs>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <el-input
          v-model="keyword"
          placeholder="客户名称 / 信用代码 / 手机 / 关注商品"
          clearable
          style="width: 272px"
          @keyup.enter="handleSearch"
        />
        <el-select
          v-model="customerTypeFilter"
          placeholder="客户性质"
          clearable
          :value-on-clear="undefined"
          style="width: 120px"
          @change="handleSearch"
        >
          <el-option label="工厂客户" :value="1" />
          <el-option label="个人客户" :value="2" />
        </el-select>
        <el-select
          v-if="canViewAllCustomers && poolScope !== 'PUBLIC'"
          v-model="ownerShopFilter"
          placeholder="归属店铺"
          clearable
          :value-on-clear="undefined"
          filterable
          style="width: 185px"
          @change="handleSearch"
        >
          <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
        </el-select>
        <el-select v-model="levelFilter" placeholder="客户等级" clearable style="width: 115px" @change="handleSearch">
          <el-option label="普通客户" value="NORMAL" />
          <el-option label="VIP 客户" value="VIP" />
          <el-option label="SVIP 大客户" value="SVIP" />
        </el-select>
        <el-select v-model="followStageFilter" placeholder="跟进阶段" clearable style="width: 120px" @change="handleSearch">
          <el-option
            v-for="(meta, val) in FOLLOW_STAGE_MAP"
            :key="val"
            :label="meta.label"
            :value="val"
          />
        </el-select>
        <el-select v-model="followStatusFilter" placeholder="跟进提醒" clearable style="width: 135px" @change="handleSearch">
          <el-option label="已逾期未跟进" value="OVERDUE" />
          <el-option label="今日待跟进" value="DUE_TODAY" />
          <el-option label="超7天未跟进" value="STALE_7D" />
          <el-option label="从未跟进" value="NO_FOLLOW" />
        </el-select>
        <el-button @click="handleSearch">查询</el-button>
        <el-button
          v-if="keyword || customerTypeFilter !== undefined || ownerShopFilter !== undefined || levelFilter || followStageFilter || followStatusFilter"
          link
          type="info"
          @click="keyword = ''; customerTypeFilter = undefined; ownerShopFilter = undefined; levelFilter = ''; followStageFilter = ''; followStatusFilter = ''; handleSearch()"
        >
          重置
        </el-button>
      </div>
      <div class="page-toolbar-actions">
        <el-button v-perm="'customer:merge'" @click="openMergeDialog">客户合并</el-button>
        <el-button v-perm="'customer:write'" type="primary" icon="Plus" @click="openCreateCustomer">新建客户</el-button>
      </div>
    </div>

    <el-table :data="customers" v-loading="loading" stripe size="small" empty-text="暂无客户档案">
      <el-table-column prop="id" label="ID" width="65" />
      <el-table-column prop="customer_name" label="客户名称" min-width="175" show-overflow-tooltip />
      <el-table-column label="类型 / 公海" width="120">
        <template #default="{ row }">
          <el-tag v-if="isPublicRow(row)" type="success" size="small">公海客户</el-tag>
          <span v-else>{{ row.customer_type === 1 ? "工厂客户" : "个人客户" }}</span>
          <span
            v-if="isPublicRow(row) && (row.customer_type === 1 || row.customer_type === 2)"
            style="font-size: 11px; color: var(--xc-text-muted); margin-left: 4px"
          >
            {{ row.customer_type === 1 ? "工厂" : "个人" }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="归属店铺 / 负责人" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">
          <el-tag v-if="isPublicRow(row)" type="info" size="small" effect="plain">公海池（全员可见）</el-tag>
          <template v-else>
            <span v-if="row.owner_shop_name || row.owner_shop_id">
              {{ row.owner_shop_name || appStore.shopName(row.owner_shop_id) }}
            </span>
            <el-tag v-else-if="row.owner_employee_name || row.owner_employee_id" size="small" effect="plain">
              {{ row.owner_employee_name || appStore.employeeName(row.owner_employee_id) }}（个人私海）
            </el-tag>
            <span v-else style="color: var(--xc-text-muted)">未指定</span>
            <div
              v-if="(row.owner_shop_name || row.owner_shop_id) && (row.owner_employee_name || row.owner_employee_id)"
              style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px"
            >
              负责人：{{ row.owner_employee_name || appStore.employeeName(row.owner_employee_id) }}
            </div>
          </template>
        </template>
      </el-table-column>
      <el-table-column label="关注商品" min-width="220">
        <template #default="{ row }">
          <template v-if="row.interested_products && row.interested_products.length">
            <el-popover
              placement="top-start"
              trigger="hover"
              :width="290"
              :show-after="120"
            >
              <template #reference>
                <div class="interest-cell">
                  <span
                    v-for="grp in groupInterestedProducts(row.interested_products).slice(0, 2)"
                    :key="grp.name"
                    class="interest-chip"
                  >
                    <span class="interest-chip-name">{{ grp.name }}</span>
                    <span v-if="grp.count > 1" class="interest-chip-meta">×{{ grp.count }}</span>
                    <span v-else-if="grp.shortSpec" class="interest-chip-meta">{{ grp.shortSpec }}</span>
                  </span>
                  <span
                    v-if="groupInterestedProducts(row.interested_products).length > 2"
                    class="interest-more"
                  >
                    +{{ groupInterestedProducts(row.interested_products).length - 2 }}
                  </span>
                </div>
              </template>
              <div class="interest-pop">
                <div class="interest-pop-head">
                  <span>关注商品明细</span>
                  <span class="interest-pop-count">共 {{ row.interested_products.length }} 项</span>
                </div>
                <div class="interest-pop-list">
                  <div
                    v-for="grp in groupInterestedProducts(row.interested_products)"
                    :key="grp.name"
                    class="interest-pop-group"
                  >
                    <div class="interest-pop-name">{{ grp.name }}</div>
                    <div v-if="grp.specs.length" class="interest-pop-specs">
                      <span v-for="sp in grp.specs" :key="sp" class="interest-pop-spec">{{ sp }}</span>
                    </div>
                  </div>
                </div>
              </div>
            </el-popover>
          </template>
          <span v-else style="color: var(--xc-text-muted)">-</span>
        </template>
      </el-table-column>
      <el-table-column label="等级" width="95">
        <template #default="{ row }">
          <el-tag :type="CUSTOMER_LEVEL_MAP[row.level]?.type || 'info'" size="small">
            {{ CUSTOMER_LEVEL_MAP[row.level]?.label || row.level }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="跟进阶段 / 提醒" min-width="165">
        <template #default="{ row }">
          <div style="display: flex; align-items: center; gap: 4px; flex-wrap: wrap">
            <el-tag :type="FOLLOW_STAGE_MAP[row.follow_stage || 'LEAD']?.type || 'info'" size="small">
              {{ FOLLOW_STAGE_MAP[row.follow_stage || "LEAD"]?.label || "新线索" }}
            </el-tag>
            <el-tag v-if="row.is_follow_overdue" type="danger" size="small" effect="dark">
              逾期 {{ row.follow_overdue_days || 1 }} 天
            </el-tag>
          </div>
          <div
            v-if="row.next_follow_at"
            style="font-size: 11px; margin-top: 2px"
            :style="{ color: row.is_follow_overdue ? 'var(--xc-negative, #dc2626)' : 'var(--xc-text-muted)', fontWeight: row.is_follow_overdue ? 600 : 400 }"
          >
            下次：{{ formatDateTime(row.next_follow_at) }}
          </div>
          <div v-else-if="row.last_follow_at" style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
            最近：{{ formatDateTime(row.last_follow_at) }}
          </div>
          <div v-else style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">暂无跟进</div>
        </template>
      </el-table-column>
      <el-table-column prop="contact_person" label="主联系人" width="95">
        <template #default="{ row }">{{ row.contact_person || "-" }}</template>
      </el-table-column>
      <el-table-column prop="phone" label="联系电话" width="120">
        <template #default="{ row }">{{ row.phone || "-" }}</template>
      </el-table-column>
      <el-table-column label="结算 / 账期" min-width="140">
        <template #default="{ row }">
          <el-tag v-if="row.settlement_type === 'MONTHLY'" type="warning" size="small">
            月结 · 次月{{ row.monthly_due_day === 31 ? "底" : `${row.monthly_due_day || 15}日` }}
          </el-tag>
          <el-tag v-else type="info" size="small" effect="plain">现结</el-tag>
          <div v-if="row.settlement_type === 'MONTHLY'" style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
            额度 {{ Number(row.credit_limit || 0) > 0 ? formatMoney(row.credit_limit) : "不限" }}
          </div>
        </template>
      </el-table-column>
      <el-table-column label="当前欠款" width="115" align="right" class-name="tabular">
        <template #default="{ row }">
          <span
            v-if="Number(row.unpaid_amount || 0) > 0"
            :style="{ color: row.has_overdue || row.is_over_limit ? 'var(--xc-negative)' : 'var(--xc-text)', fontWeight: 600 }"
          >
            {{ formatMoney(row.unpaid_amount) }}
          </span>
          <span v-else style="color: var(--xc-text-muted)">¥0.00</span>
          <div v-if="row.has_overdue" style="font-size: 11px; color: var(--xc-negative)">
            含逾期 {{ formatMoney(row.overdue_amount) }}
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="order_count" label="成交单数" width="80" align="right" class-name="tabular" />
      <el-table-column label="操作" width="405" fixed="right">
        <template #default="{ row }">
          <div class="row-actions-inline">
            <el-button link type="primary" size="small" @click="openFollowUp(row)">跟进</el-button>
            <el-tooltip
              v-if="isPublicRow(row) && !canClaimCustomers"
              content="当前账号未归属任何店铺，无法认领公海客户"
              placement="top"
            >
              <span>
                <el-button v-perm="'customer:write'" link type="primary" size="small" disabled>认领</el-button>
              </span>
            </el-tooltip>
            <el-button
              v-else-if="isPublicRow(row)"
              v-perm="'customer:write'"
              link
              type="primary"
              size="small"
              @click="openClaimDialog(row)"
            >
              认领
            </el-button>
            <el-button
              v-else
              v-perm="'customer:write'"
              link
              type="warning"
              size="small"
              @click="releaseToPool(row)"
            >
              释放公海
            </el-button>
            <el-button v-perm="'customer:write'" link type="info" size="small" @click="openEditCustomer(row)">编辑</el-button>
            <el-button link type="info" size="small" @click="openContacts(row)">多联系人</el-button>
            <el-button link type="info" size="small" @click="openCrossShop(row)">跨店统计</el-button>
            <el-button v-perm="['report:read', 'finance:read', 'customer:write']" link type="info" size="small" @click="exportStatement(row.id)">对账单</el-button>
            <span v-if="!isPublicRow(row) || canViewAllCustomers" v-perm="'customer:write'" class="action-sep" aria-hidden="true" />
            <el-button
              v-if="!isPublicRow(row) || canViewAllCustomers"
              v-perm="'customer:write'"
              link
              type="danger"
              size="small"
              @click="removeCustomer(row.id)"
            >
              删除
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <div class="page-pagination">
      <el-pagination
        v-model:current-page="page"
        :page-size="20"
        :total="total"
        layout="total, prev, pager, next"
        @current-change="loadList"
      />
    </div>

    <!-- Create / Edit Customer -->
    <el-dialog
      v-model="createDialog"
      :title="editingCustomerId ? '编辑客户档案' : '新建客户（自动防重）'"
      width="520px"
      @closed="createFormRef?.clearValidate()"
    >
      <el-form ref="createFormRef" :model="form" :rules="createRules" label-width="110px">
        <el-form-item label="客户类型">
          <el-radio-group v-model="form.customer_type" @change="onCustomerTypeChange">
            <el-radio :value="1">工厂客户</el-radio>
            <el-radio :value="2">个人客户</el-radio>
            <el-radio :value="3">公海客户</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.customer_type !== 3" label="归属店铺">
          <el-select
            v-model="form.owner_shop_id"
            placeholder="默认当前账号所属店铺"
            :clearable="canViewAllCustomers"
            :value-on-clear="undefined"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="s in availableShopsForAssign"
              :key="s.id"
              :label="s.shop_name"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="客户名称" prop="customer_name">
          <el-input v-model="form.customer_name" placeholder="请输入客户名称" />
        </el-form-item>
        <el-form-item label="客户关注商品">
          <InterestedProductPicker v-model="form.interested_products" />
        </el-form-item>
        <el-form-item label="营业执照全称" prop="license_name">
          <el-input v-model="form.license_name" :placeholder="form.customer_type === 1 ? '请输入营业执照全称' : '选填'" />
        </el-form-item>
        <el-form-item label="统一信用代码" prop="credit_code">
          <el-input v-model="form.credit_code" :placeholder="form.customer_type === 1 ? '请输入统一信用代码' : '选填'" />
        </el-form-item>
        <el-form-item label="主联系人" prop="contact_person">
          <el-input v-model="form.contact_person" :placeholder="form.customer_type === 1 ? '请输入主联系人' : '选填'" />
        </el-form-item>
        <el-form-item label="联系电话" prop="phone">
          <el-input v-model="form.phone" :placeholder="form.customer_type === 1 ? '请输入联系电话' : '选填'" />
        </el-form-item>
        <el-form-item label="客户等级">
          <el-select v-model="form.level" style="width: 100%">
            <el-option label="普通客户" value="NORMAL" />
            <el-option label="VIP 客户" value="VIP" />
            <el-option label="SVIP 大客户" value="SVIP" />
          </el-select>
        </el-form-item>
        <el-form-item label="结算方式">
          <el-radio-group v-model="form.settlement_type">
            <el-radio value="PREPAID">现结</el-radio>
            <el-radio value="MONTHLY">月结（按自然月对账）</el-radio>
          </el-radio-group>
        </el-form-item>
        <template v-if="form.settlement_type === 'MONTHLY'">
          <el-form-item label="次月结清日">
            <div style="display: flex; align-items: center; gap: 8px; width: 100%">
              <el-input-number v-model="form.monthly_due_day" :min="1" :max="31" style="width: 140px" />
              <span style="font-size: 12px; color: var(--xc-text-muted)">
                {{ form.monthly_due_day === 31 ? "填 31 表示次月最后一天（次月底）" : `每月订单于次月 ${form.monthly_due_day} 日前结清` }}
              </span>
            </div>
          </el-form-item>
          <el-form-item label="信用额度 (¥)">
            <div style="display: flex; align-items: center; gap: 8px; width: 100%">
              <el-input-number v-model="form.credit_limit" :min="0" :step="5000" :precision="2" style="width: 180px" />
              <span style="font-size: 12px; color: var(--xc-text-muted)">0 表示不限额；超额或逾期将拦截业务员下单</span>
            </div>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="createDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">
          {{ editingCustomerId ? "保存修改" : "建档" }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Contacts Drawer -->
    <el-drawer v-model="contactDrawer" :title="`多采购联系人 - ${activeCustomer?.customer_name || ''}`" size="540px">
      <el-form :model="contactForm" inline style="margin-bottom: 14px">
        <el-form-item><el-input v-model="contactForm.contact_name" placeholder="姓名（必填）" style="width: 115px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.contact_phone" placeholder="手机" style="width: 130px" /></el-form-item>
        <el-form-item><el-input v-model="contactForm.position" placeholder="职位" style="width: 110px" /></el-form-item>
        <el-form-item><el-button type="primary" :loading="savingContact" @click="addContact">添加</el-button></el-form-item>
      </el-form>
      <el-table :data="contacts" size="small" stripe empty-text="暂无联系人">
        <el-table-column prop="contact_name" label="姓名" width="100" />
        <el-table-column prop="contact_phone" label="电话" width="130" />
        <el-table-column prop="position" label="职位" />
        <el-table-column label="操作" width="75">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="deleteContact(row.id)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- Cross-Shop Matrix Dialog -->
    <el-dialog v-model="crossShopDialog" :title="`跨店消费统计 - ${crossShopData?.customer_name || ''}`" width="640px">
      <el-table :data="crossShopData?.shops || []" size="small" stripe empty-text="暂无跨店消费记录">
        <el-table-column prop="shop_name" label="店铺名称" min-width="150" />
        <el-table-column prop="platform" label="平台" width="90" />
        <el-table-column prop="order_count" label="订单数" width="80" align="right" />
        <el-table-column label="实付总额" align="right">
          <template #default="{ row }">{{ formatMoney(row.gross_amount) }}</template>
        </el-table-column>
        <el-table-column label="净消费额" align="right">
          <template #default="{ row }">{{ formatMoney(row.net_amount) }}</template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <!-- Merge Customers Dialog -->
    <el-dialog v-model="mergeDialog" title="事务级客户合并（迁移订单/联系人/店铺关联）" width="540px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 14px"
        title="合并后，待合并源客户的全部订单、联系人与店铺关联将迁移至主客户，且源客户将被归档停用，操作不可逆。"
      />
      <el-form :model="mergeForm" label-width="115px">
        <el-form-item label="保留主客户" required>
          <el-select
            v-model="mergeForm.target_id"
            filterable
            placeholder="搜索选择要保留的主客户"
            style="width: 100%"
            @change="onMergeTargetChange"
          >
            <el-option
              v-for="c in mergeCustomerOptions"
              :key="c.id"
              :label="`${c.customer_name} (#${c.id}${c.phone ? ` · ${c.phone}` : ''})`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="待合并源客户" required>
          <el-select
            v-model="mergeForm.source_ids"
            multiple
            filterable
            placeholder="搜索并多选要被合并掉的重复客户"
            style="width: 100%"
          >
            <el-option
              v-for="c in mergeSourceOptions"
              :key="c.id"
              :label="`${c.customer_name} (#${c.id}${c.phone ? ` · ${c.phone}` : ''})`"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="mergeDialog = false">取消</el-button>
        <el-button type="danger" :loading="merging" @click="submitMerge">确认合并</el-button>
      </template>
    </el-dialog>

    <!-- Claim Public Pool Customer Dialog -->
    <el-dialog v-model="claimDialog" title="认领公海客户" width="440px">
      <el-form :model="claimForm" label-width="100px">
        <el-form-item label="客户名称">
          <span>{{ claimingCustomer?.customer_name || "-" }}</span>
        </el-form-item>
        <el-form-item label="认领归属店铺" required>
          <el-select
            v-model="claimForm.shop_id"
            placeholder="请选择要认领归属的店铺"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="s in availableShopsForAssign"
              :key="s.id"
              :label="s.shop_name"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="claimingCustomer?.customer_type === 3" label="认领后类型">
          <el-radio-group v-model="claimForm.customer_type">
            <el-radio :value="2">个人客户</el-radio>
            <el-radio :value="1">工厂客户</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="claimDialog = false">取消</el-button>
        <el-button type="primary" :loading="claiming" @click="submitClaim">确认认领</el-button>
      </template>
    </el-dialog>

    <CustomerFollowUpDrawer
      v-model="followUpDrawer"
      :customer-id="followUpCustomerId"
      :customer-name="followUpCustomerName"
      @updated="loadList"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import CustomerFollowUpDrawer from "@/components/CustomerFollowUpDrawer.vue";
import InterestedProductPicker from "@/components/InterestedProductPicker.vue";
import { partnerApi } from "@/api/partner";
import { reportApi } from "@/api/report";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { CompanyContact, CrossShopStat, Customer } from "@/types/api";
import {
  CUSTOMER_LEVEL_MAP,
  FOLLOW_STAGE_MAP,
  formatDateTime,
  formatMoney,
  groupInterestedProducts,
} from "@/utils/format";
import { confirmAction } from "@/utils/confirm";

const route = useRoute();
const appStore = useAppStore();
const authStore = useAuthStore();
const loading = ref(false);
const poolScope = ref<"ALL" | "PRIVATE" | "PUBLIC">("ALL");
const keyword = ref("");
const customerTypeFilter = ref<number | undefined>(undefined);
const ownerShopFilter = ref<number | undefined>(undefined);
const levelFilter = ref("");
const followStageFilter = ref("");
const followStatusFilter = ref("");
const page = ref(1);
const total = ref(0);
const customers = ref<Customer[]>([]);

const followUpDrawer = ref(false);
const followUpCustomerId = ref<number | null>(null);
const followUpCustomerName = ref("");

function openFollowUp(row: Customer) {
  followUpCustomerId.value = row.id;
  followUpCustomerName.value = row.customer_name;
  followUpDrawer.value = true;
}

const canViewAllCustomers = computed(() => {
  const u = authStore.user;
  if (!u) return false;
  if (u.is_super_admin || u.data_scope === "COMPANY") return true;
  return (u.roles || []).some((r) => {
    const low = String(r).toLowerCase();
    return (
      ["admin", "manager", "general_manager", "sales_manager"].includes(low) ||
      String(r).includes("经理") ||
      String(r).includes("管理员")
    );
  });
});

const defaultUserShopId = computed<number | undefined>(() => {
  const ids = authStore.user?.shop_ids || [];
  return ids.length ? ids[0] : undefined;
});

const availableShopsForAssign = computed(() => {
  if (canViewAllCustomers.value) return appStore.shops;
  const ids = new Set(authStore.user?.shop_ids || []);
  if (!ids.size) return [];
  return appStore.shops.filter((s) => ids.has(s.id));
});

const canClaimCustomers = computed(() => {
  if (canViewAllCustomers.value) return appStore.shops.length > 0;
  return (authStore.user?.shop_ids || []).length > 0;
});

function isPublicRow(row: Customer): boolean {
  return row.is_public_pool === 1 || row.customer_type === 3;
}

const createDialog = ref(false);
const creating = ref(false);
const editingCustomerId = ref<number | null>(null);
const createFormRef = ref<FormInstance>();
const form = reactive({
  customer_type: 1,
  owner_shop_id: undefined as number | undefined,
  interested_products: [] as string[],
  customer_name: "",
  license_name: "",
  credit_code: "",
  contact_person: "",
  phone: "",
  level: "NORMAL",
  settlement_type: "PREPAID" as "PREPAID" | "MONTHLY",
  monthly_due_day: 15,
  credit_limit: 0,
});

function onCustomerTypeChange() {
  createFormRef.value?.clearValidate();
  if (form.customer_type === 3) {
    form.owner_shop_id = undefined;
  } else if (!form.owner_shop_id && defaultUserShopId.value) {
    form.owner_shop_id = defaultUserShopId.value;
  }
}

const claimDialog = ref(false);
const claiming = ref(false);
const claimingCustomer = ref<Customer | null>(null);
const claimForm = reactive<{ shop_id?: number; customer_type: number }>({
  shop_id: undefined,
  customer_type: 2,
});
const createRules = computed<FormRules>(() => {
  const isFactory = form.customer_type === 1;
  return {
    customer_name: [{ required: true, whitespace: true, message: "请输入客户名称", trigger: "blur" }],
    license_name: isFactory
      ? [{ required: true, whitespace: true, message: "请输入营业执照全称", trigger: "blur" }]
      : [],
    credit_code: isFactory
      ? [{ required: true, whitespace: true, message: "请输入统一信用代码", trigger: "blur" }]
      : [],
    contact_person: isFactory
      ? [{ required: true, whitespace: true, message: "请输入主联系人", trigger: "blur" }]
      : [],
    phone: isFactory
      ? [{ required: true, whitespace: true, message: "请输入联系电话", trigger: "blur" }]
      : [],
  };
});

const contactDrawer = ref(false);
const savingContact = ref(false);
const activeCustomer = ref<Customer | null>(null);
const contacts = ref<CompanyContact[]>([]);
const contactForm = reactive({ contact_name: "", contact_phone: "", position: "" });

const crossShopDialog = ref(false);
const crossShopData = ref<CrossShopStat | null>(null);

const mergeDialog = ref(false);
const merging = ref(false);
const mergeCustomerOptions = ref<Customer[]>([]);
const mergeForm = reactive({
  target_id: undefined as number | undefined,
  source_ids: [] as number[],
});
const mergeSourceOptions = computed(() =>
  mergeCustomerOptions.value.filter((c) => c.id !== mergeForm.target_id),
);

async function loadList() {
  loading.value = true;
  try {
    const res = await partnerApi.listCustomers({
      page: page.value,
      page_size: 20,
      pool_scope: poolScope.value === "ALL" ? undefined : poolScope.value,
      customer_type: customerTypeFilter.value || undefined,
      owner_shop_id: ownerShopFilter.value || undefined,
      keyword: keyword.value.trim() || undefined,
      level: levelFilter.value || undefined,
      follow_stage: followStageFilter.value || undefined,
      follow_status: followStatusFilter.value || undefined,
    });
    customers.value = res.items;
    total.value = res.pagination.total;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  page.value = 1;
  loadList();
}

function openCreateCustomer() {
  editingCustomerId.value = null;
  Object.assign(form, {
    customer_type: 1,
    owner_shop_id: defaultUserShopId.value,
    interested_products: [],
    customer_name: "",
    license_name: "",
    credit_code: "",
    contact_person: "",
    phone: "",
    level: "NORMAL",
    settlement_type: "PREPAID",
    monthly_due_day: 15,
    credit_limit: 0,
  });
  createDialog.value = true;
}

function openEditCustomer(row: Customer) {
  editingCustomerId.value = row.id;
  Object.assign(form, {
    customer_type: row.customer_type || 1,
    owner_shop_id: row.owner_shop_id ?? undefined,
    interested_products: Array.isArray(row.interested_products) ? [...row.interested_products] : [],
    customer_name: row.customer_name || "",
    license_name: row.license_name || "",
    credit_code: row.credit_code || "",
    contact_person: row.contact_person || "",
    phone: row.phone || "",
    level: row.level || "NORMAL",
    settlement_type: row.settlement_type || "PREPAID",
    monthly_due_day: row.monthly_due_day || 15,
    credit_limit: Number(row.credit_limit || 0),
  });
  createDialog.value = true;
}

async function submitCreate() {
  const valid = await createFormRef.value?.validate().catch(() => false);
  if (!valid) return;

  creating.value = true;
  try {
    const isPublic = form.customer_type === 3;
    const payload: Record<string, unknown> = {
      ...form,
      is_public_pool: isPublic ? 1 : 0,
      owner_shop_id: isPublic ? (editingCustomerId.value ? 0 : undefined) : form.owner_shop_id || (editingCustomerId.value ? 0 : undefined),
      interested_products: form.interested_products,
      customer_name: form.customer_name.trim(),
      license_name: form.license_name.trim(),
      credit_code: form.credit_code.trim(),
      contact_person: form.contact_person.trim(),
      phone: form.phone.trim(),
    };
    if (editingCustomerId.value) {
      await partnerApi.updateCustomer(editingCustomerId.value, payload);
      ElMessage.success("客户档案已更新");
    } else {
      await partnerApi.createCustomer(payload);
      ElMessage.success("客户建档成功");
    }
    createDialog.value = false;
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    creating.value = false;
  }
}

async function releaseToPool(row: Customer) {
  if (
    !(await confirmAction(
      `确认将客户【${row.customer_name}】释放到公海客户池？释放后所有业务员均可见并可认领。`,
      "释放至公海",
    ))
  ) {
    return;
  }
  try {
    await partnerApi.releaseCustomer(row.id);
    ElMessage.success("客户已释放至公海");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

function openClaimDialog(row: Customer) {
  if (!canClaimCustomers.value) {
    ElMessage.warning("当前账号未归属任何店铺，不可认领公海客户，请联系管理员分配店铺");
    return;
  }
  claimingCustomer.value = row;
  claimForm.shop_id = defaultUserShopId.value ?? (availableShopsForAssign.value.length === 1 ? availableShopsForAssign.value[0].id : undefined);
  claimForm.customer_type = row.customer_type === 1 ? 1 : 2;
  claimDialog.value = true;
}

async function submitClaim() {
  if (!claimingCustomer.value) return;
  if (!claimForm.shop_id) {
    ElMessage.warning("请选择要认领归属的店铺");
    return;
  }
  claiming.value = true;
  try {
    await partnerApi.claimCustomer(claimingCustomer.value.id, {
      shop_id: claimForm.shop_id,
      customer_type: claimingCustomer.value.customer_type === 3 ? claimForm.customer_type : undefined,
    });
    claimDialog.value = false;
    ElMessage.success("已认领到归属店铺");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    claiming.value = false;
  }
}

async function removeCustomer(id: number) {
  if (!(await confirmAction("确认删除该客户档案？", "删除客户"))) return;
  try {
    await partnerApi.deleteCustomer(id);
    ElMessage.success("已删除");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

async function openContacts(row: Customer) {
  activeCustomer.value = row;
  Object.assign(contactForm, { contact_name: "", contact_phone: "", position: "" });
  contactDrawer.value = true;
  contacts.value = await partnerApi.listCustomerContacts(row.id);
}

async function addContact() {
  if (!activeCustomer.value) return;
  if (!contactForm.contact_name.trim()) {
    ElMessage.warning("请填写联系人姓名");
    return;
  }
  savingContact.value = true;
  try {
    await partnerApi.addCustomerContact(activeCustomer.value.id, {
      contact_name: contactForm.contact_name.trim(),
      contact_phone: contactForm.contact_phone.trim(),
      position: contactForm.position.trim(),
    });
    Object.assign(contactForm, { contact_name: "", contact_phone: "", position: "" });
    contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
    ElMessage.success("联系人已添加");
  } finally {
    savingContact.value = false;
  }
}

async function deleteContact(contactId: number) {
  if (!(await confirmAction("确认删除该联系人？", "删除联系人"))) return;
  await partnerApi.deleteContact(contactId);
  ElMessage.success("联系人已删除");
  if (activeCustomer.value) contacts.value = await partnerApi.listCustomerContacts(activeCustomer.value.id);
}

async function openCrossShop(row: Customer) {
  crossShopData.value = await partnerApi.getCrossShopStats(row.id);
  crossShopDialog.value = true;
}

async function exportStatement(customerId: number) {
  await reportApi.exportCustomerStatement(customerId);
}

async function openMergeDialog() {
  try {
    const res = await partnerApi.listCustomers({ page: 1, page_size: 100 });
    mergeCustomerOptions.value = res.items;
  } catch {
    mergeCustomerOptions.value = customers.value;
  }
  mergeForm.target_id = undefined;
  mergeForm.source_ids = [];
  mergeDialog.value = true;
}

function onMergeTargetChange(targetId: number) {
  mergeForm.source_ids = mergeForm.source_ids.filter((id) => id !== targetId);
}

async function submitMerge() {
  if (!mergeForm.target_id) {
    ElMessage.warning("请选择保留的主客户");
    return;
  }
  if (!mergeForm.source_ids.length) {
    ElMessage.warning("请至少选择一个待合并的源客户");
    return;
  }
  const targetName =
    mergeCustomerOptions.value.find((c) => c.id === mergeForm.target_id)?.customer_name ||
    `#${mergeForm.target_id}`;
  const sourceNames = mergeForm.source_ids
    .map(
      (id) =>
        mergeCustomerOptions.value.find((c) => c.id === id)?.customer_name || `#${id}`,
    )
    .join("、");
  if (
    !(await confirmAction(
      `确认将【${sourceNames}】合并至主客户【${targetName}】？此操作不可逆！`,
      "确认合并客户",
    ))
  ) {
    return;
  }
  merging.value = true;
  try {
    await partnerApi.mergeCustomers(mergeForm.source_ids, mergeForm.target_id);
    mergeDialog.value = false;
    ElMessage.success("客户合并完成");
    await loadList();
    appStore.loadBaseOptions().catch(() => {});
  } finally {
    merging.value = false;
  }
}

function onPoolScopeChange() {
  if (poolScope.value === "PUBLIC") {
    ownerShopFilter.value = undefined;
  }
  handleSearch();
}

onMounted(() => {
  if (!canViewAllCustomers.value) {
    poolScope.value = "PRIVATE";
  }
  if (
    typeof route.query.pool_scope === "string" &&
    ["ALL", "PRIVATE", "PUBLIC"].includes(route.query.pool_scope)
  ) {
    poolScope.value = route.query.pool_scope as "ALL" | "PRIVATE" | "PUBLIC";
  }
  if (typeof route.query.owner_shop_id === "string" && route.query.owner_shop_id) {
    const parsedShop = Number(route.query.owner_shop_id);
    if (Number.isFinite(parsedShop) && parsedShop > 0 && poolScope.value !== "PUBLIC") {
      ownerShopFilter.value = parsedShop;
    }
  }
  if (typeof route.query.follow_status === "string" && route.query.follow_status) {
    followStatusFilter.value = route.query.follow_status;
  }
  if (!appStore.shops.length || !appStore.skus.length) {
    appStore.loadBaseOptions().catch(() => {});
  }
  loadList();
});
</script>

<style scoped>
.interest-cell {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 100%;
  cursor: default;
}

.interest-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 165px;
  height: 22px;
  padding: 0 7px;
  border-radius: 4px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-soft);
  color: var(--xc-text);
  font-size: 12px;
  line-height: 20px;
  transition: border-color 140ms var(--xc-ease), background-color 140ms var(--xc-ease);
}

.interest-cell:hover .interest-chip {
  border-color: color-mix(in srgb, var(--xc-primary) 45%, var(--xc-border));
}

.interest-chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.interest-chip-meta {
  flex-shrink: 0;
  padding-left: 4px;
  border-left: 1px solid var(--xc-border);
  color: var(--xc-text-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.interest-more {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 6px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--xc-primary) 10%, transparent);
  color: var(--xc-primary);
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.interest-pop {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.interest-pop-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--xc-border);
  font-size: 12px;
  font-weight: 600;
  color: var(--xc-text);
}

.interest-pop-count {
  font-weight: 500;
  color: var(--xc-text-muted);
}

.interest-pop-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 240px;
  overflow-y: auto;
}

.interest-pop-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.interest-pop-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--xc-text);
}

.interest-pop-specs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.interest-pop-spec {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 3px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-soft);
  color: var(--xc-text-muted);
  font-size: 11px;
}

.row-actions-inline {
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
}
</style>
