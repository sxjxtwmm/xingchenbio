<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Legal Entities (集团下属公司/经营主体) -->
      <el-tab-pane label="公司档案" name="entities">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-input
              v-model="entityKeyword"
              placeholder="公司全称 / 简称 / 税号"
              clearable
              style="width: 220px"
              @keyup.enter="loadEntities"
            />
            <el-select
              v-model="entityTaxpayerFilter"
              placeholder="纳税人资质"
              clearable
              style="width: 140px"
              @change="loadEntities"
            >
              <el-option label="一般纳税人" value="GENERAL" />
              <el-option label="小规模" value="SMALL_SCALE" />
            </el-select>
            <el-button @click="loadEntities">查询</el-button>
            <el-button
              v-if="entityKeyword || entityTaxpayerFilter"
              link
              type="info"
              @click="entityKeyword = ''; entityTaxpayerFilter = ''; loadEntities()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateEntity">新增经营主体</el-button>
          </div>
        </div>
        <el-table :data="entities" stripe size="small">
          <el-table-column prop="entity_code" label="主体编码" width="110" class-name="mono">
            <template #default="{ row }">{{ row.entity_code || "-" }}</template>
          </el-table-column>
          <el-table-column prop="entity_name" label="公司全称（营业执照）" min-width="200" show-overflow-tooltip />
          <el-table-column label="纳税人资质" width="115">
            <template #default="{ row }">
              <el-tag v-if="row.taxpayer_type === 'GENERAL'" type="primary" size="small">一般纳税人</el-tag>
              <el-tag v-else-if="row.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small">小规模</el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="shop_count" label="绑定店铺" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ row.shop_count || 0 }} 店</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="tax_no" label="统一信用代码/税号" min-width="170" class-name="mono">
            <template #default="{ row }">{{ row.tax_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="bank_name" label="开户银行" min-width="135" show-overflow-tooltip>
            <template #default="{ row }">{{ row.bank_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="bank_account" label="对公账号" min-width="155" class-name="mono">
            <template #default="{ row }">{{ row.bank_account || "-" }}</template>
          </el-table-column>
          <el-table-column label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditEntity(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button link type="danger" size="small" @click="removeEntity(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Shops -->
      <el-tab-pane label="销售店铺" name="shops">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-select
              v-model="shopEntityFilter"
              placeholder="所属公司主体"
              clearable
              :value-on-clear="undefined"
              filterable
              style="width: 220px"
              @change="loadShops"
            >
              <el-option
                v-for="ent in appStore.entities"
                :key="ent.id"
                :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般纳税人' : '小规模'}）`"
                :value="ent.id"
              />
            </el-select>
            <el-select
              v-model="shopTaxpayerFilter"
              placeholder="纳税人资质"
              clearable
              style="width: 140px"
              @change="loadShops"
            >
              <el-option label="一般纳税人" value="GENERAL" />
              <el-option label="小规模" value="SMALL_SCALE" />
            </el-select>
            <el-button @click="loadShops">查询</el-button>
            <el-button
              v-if="shopEntityFilter !== undefined || shopTaxpayerFilter"
              link
              type="info"
              @click="shopEntityFilter = undefined; shopTaxpayerFilter = ''; loadShops()"
            >
              重置
            </el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateShop">新增店铺</el-button>
          </div>
        </div>
        <el-table :data="shops" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="shop_name" label="店铺名称" min-width="170" />
          <el-table-column label="所属公司主体" min-width="190" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.entity_name || appStore.entityName(row.entity_id) }}
            </template>
          </el-table-column>
          <el-table-column label="纳税人资质" width="115">
            <template #default="{ row }">
              <el-tag v-if="row.taxpayer_type === 'GENERAL'" type="primary" size="small">一般纳税人</el-tag>
              <el-tag v-else-if="row.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small">小规模</el-tag>
              <span v-else style="color: var(--xc-text-muted)">未绑定</span>
            </template>
          </el-table-column>
          <el-table-column prop="platform" label="渠道平台" width="110">
            <template #default="{ row }"><el-tag size="small">{{ row.platform }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="shop_url" label="店铺链接" min-width="180" show-overflow-tooltip />
          <el-table-column label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditShop(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button link type="danger" size="small" @click="removeShop(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Warehouses -->
      <el-tab-pane label="仓库管理" name="warehouses">
        <div class="page-toolbar">
          <div class="page-toolbar-left" />
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateWh">新增仓库</el-button>
          </div>
        </div>
        <el-table :data="warehouses" v-loading="loading" stripe size="small" empty-text="暂无仓库">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="warehouse_code" label="仓库编码" width="120" class-name="mono" />
          <el-table-column prop="warehouse_name" label="仓库名称" min-width="160" />
          <el-table-column prop="contact" label="联系人" width="110" />
          <el-table-column prop="phone" label="电话" width="130" />
          <el-table-column prop="address" label="地址" min-width="180" show-overflow-tooltip />
          <el-table-column label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditWh(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button link type="danger" size="small" @click="removeWh(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Employees -->
      <el-tab-pane label="员工档案" name="employees">
        <div class="page-toolbar">
          <div class="page-toolbar-left" />
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateEmp">新增员工</el-button>
          </div>
        </div>
        <el-table :data="employees" stripe size="small">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="name" label="姓名" min-width="110" />
          <el-table-column label="性别" width="75">
            <template #default="{ row }">{{ row.gender || "-" }}</template>
          </el-table-column>
          <el-table-column prop="id_card" label="身份证号" min-width="175" class-name="mono">
            <template #default="{ row }">{{ row.id_card || "-" }}</template>
          </el-table-column>
          <el-table-column prop="phone" label="手机号" width="135">
            <template #default="{ row }">{{ row.phone || "-" }}</template>
          </el-table-column>
          <el-table-column prop="address" label="住址" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ row.address || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "在职" : "离职" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="155" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditEmp(row)">编辑</el-button>
              <span v-if="authStore.user?.is_super_admin" class="action-sep" aria-hidden="true" />
              <el-button
                v-if="authStore.user?.is_super_admin && row.status === 1"
                link
                type="warning"
                size="small"
                @click="setEmpStatus(row, 0)"
              >
                设为离职
              </el-button>
              <el-button
                v-else-if="authStore.user?.is_super_admin && row.status === 0"
                link
                type="primary"
                size="small"
                @click="setEmpStatus(row, 1)"
              >
                恢复在职
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Shop Charges -->
      <el-tab-pane label="店铺负责接管" name="charges">
        <div class="page-toolbar">
          <div class="page-toolbar-left" />
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openChargeDialog">指派店铺负责人</el-button>
          </div>
        </div>
        <el-table :data="charges" v-loading="loading" stripe size="small" empty-text="暂无店铺负责记录">
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="店铺名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.shopName(row.shop_id) }}</template>
          </el-table-column>
          <el-table-column label="负责员工" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.employee_id) }}</template>
          </el-table-column>
          <el-table-column prop="start_date" label="接管开始日" width="130" />
          <el-table-column prop="end_date" label="接管结束日" width="130" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_valid === 1 ? 'success' : 'info'" size="small">
                {{ row.is_valid === 1 ? "有效" : "已失效" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110">
            <template #default="{ row }">
              <el-button v-if="row.is_valid === 1" link type="warning" size="small" @click="deactivateCharge(row.id)">
                失效停用
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- System Dicts -->
      <el-tab-pane label="系统字典" name="dicts">
        <div class="page-toolbar">
          <div class="page-toolbar-left" />
          <div class="page-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="openCreateDict">新增租户字典</el-button>
          </div>
        </div>
        <el-table :data="dicts" v-loading="loading" stripe size="small" empty-text="暂无字典项">
          <el-table-column label="作用域" width="90">
            <template #default="{ row }">
              <el-tag :type="row.company_id === 0 ? 'info' : 'primary'" size="small">
                {{ row.company_id === 0 ? "全局" : "租户" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="dict_type" label="字典类型" width="150" class-name="mono" />
          <el-table-column prop="dict_code" label="字典编码" width="140" class-name="mono" />
          <el-table-column prop="dict_label" label="显示名称" min-width="160" />
          <el-table-column prop="sort" label="排序" width="80" />
          <el-table-column label="操作" width="135" fixed="right">
            <template #default="{ row }">
              <template v-if="row.company_id !== 0">
                <el-button link type="info" size="small" @click="openEditDict(row)">编辑</el-button>
                <span class="action-sep" aria-hidden="true" />
                <el-button link type="danger" size="small" @click="removeDict(row.id)">删除</el-button>
              </template>
              <span v-else style="font-size: 12px; color: var(--xc-text-muted)">系统内置</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Dialogs -->
    <el-dialog
      v-model="entityDialog"
      :title="editingEntityId ? '编辑公司档案' : '公司档案'"
      width="560px"
    >
      <el-form :model="entityForm" label-width="120px">
        <el-form-item label="公司全称" required>
          <el-input v-model="entityForm.entity_name" placeholder="营业执照公司全称（必填）" />
        </el-form-item>
        <el-form-item label="纳税人资质" required>
          <el-radio-group v-model="entityForm.taxpayer_type">
            <el-radio value="GENERAL">一般纳税人</el-radio>
            <el-radio value="SMALL_SCALE">小规模</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-row :gutter="10">
          <el-col :span="12">
            <el-form-item label="主体编码">
              <el-input v-model="entityForm.entity_code" placeholder="如 ENT-01" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="公司简称">
              <el-input v-model="entityForm.short_name" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="统一信用代码">
          <el-input v-model="entityForm.tax_no" placeholder="18位税号 / 统一社会信用代码" />
        </el-form-item>
        <el-form-item label="法定代表人">
          <el-input v-model="entityForm.legal_person" placeholder="选填" />
        </el-form-item>
        <el-form-item label="开户银行">
          <el-input v-model="entityForm.bank_name" placeholder="选填" />
        </el-form-item>
        <el-form-item label="对公账号">
          <el-input v-model="entityForm.bank_account" placeholder="选填" />
        </el-form-item>
        <el-form-item label="联行号">
          <el-input v-model="entityForm.bank_cnaps" placeholder="选填" />
        </el-form-item>
        <el-row :gutter="10">
          <el-col :span="12">
            <el-form-item label="联系人">
              <el-input v-model="entityForm.contact_person" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="联系电话">
              <el-input v-model="entityForm.contact_phone" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="注册/办公地址">
          <AddressInput
            v-model="entityForm.address"
            layout="stack"
            detail-placeholder="详细注册/办公街道门牌（选填）"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="entityForm.remark" placeholder="选填" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="entityDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEntity" @click="submitEntity">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="shopDialog" :title="editingShopId ? '编辑店铺' : '新增店铺'" width="480px">
      <el-form :model="shopForm" label-width="105px">
        <el-form-item label="所属公司主体" :required="!editingShopId">
          <el-select
            v-model="shopForm.entity_id"
            :placeholder="editingShopId ? '请选择归属公司主体（可搜索）' : '请选择归属公司主体（必填，可搜索）'"
            :clearable="Boolean(editingShopId)"
            :value-on-clear="undefined"
            filterable
            no-data-text="暂无可用公司主体，请先在「公司主体」页签新增"
            style="width: 100%"
          >
            <el-option
              v-for="ent in appStore.entities"
              :key="ent.id"
              :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般纳税人' : '小规模'}${ent.status === 0 ? ' · 已停用' : ''}）`"
              :value="ent.id"
              :disabled="!editingShopId && ent.status !== 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="店铺名称" required><el-input v-model="shopForm.shop_name" /></el-form-item>
        <el-form-item label="所属平台" required>
          <el-select v-model="shopForm.platform" style="width: 100%">
            <el-option label="1688" value="1688" />
            <el-option label="天猫 (TMALL)" value="TMALL" />
            <el-option label="抖音 (DOUYIN)" value="DOUYIN" />
            <el-option label="线下大客户 (OFFLINE)" value="OFFLINE" />
          </el-select>
        </el-form-item>
        <el-form-item label="店铺链接"><el-input v-model="shopForm.shop_url" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="shopDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingShop" @click="submitShop">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="whDialog" :title="editingWhId ? '编辑仓库' : '新增仓库'" width="500px">
      <el-form :model="whForm" label-width="90px">
        <el-form-item label="仓库编码" required>
          <el-input v-model="whForm.warehouse_code" :disabled="Boolean(editingWhId)" placeholder="如 WK / FQ / JM" />
        </el-form-item>
        <el-form-item label="仓库名称" required><el-input v-model="whForm.warehouse_name" /></el-form-item>
        <el-form-item label="联系人"><el-input v-model="whForm.contact" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="whForm.phone" /></el-form-item>
        <el-form-item label="仓库地址">
          <AddressInput
            v-model="whForm.address"
            layout="stack"
            detail-placeholder="详细仓库街道、园区门牌（选填）"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="whDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingWh" @click="submitWh">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="empDialog"
      :title="editingEmpId ? '编辑员工（仅可修改手机号与住址）' : '新增员工'"
      width="480px"
      @closed="empFormRef?.clearValidate()"
    >
      <el-form ref="empFormRef" :model="empForm" :rules="empRules" label-width="85px">
        <el-form-item label="姓名" prop="name">
          <el-input v-model="empForm.name" :disabled="Boolean(editingEmpId)" placeholder="请输入姓名" />
        </el-form-item>
        <el-form-item label="性别" prop="gender">
          <el-radio-group v-model="empForm.gender" :disabled="Boolean(editingEmpId)">
            <el-radio value="男">男</el-radio>
            <el-radio value="女">女</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="身份证号" prop="id_card">
          <el-input
            v-model="empForm.id_card"
            :disabled="Boolean(editingEmpId)"
            maxlength="18"
            placeholder="请输入18位身份证号"
          />
        </el-form-item>
        <el-form-item label="手机号" prop="phone">
          <el-input v-model="empForm.phone" maxlength="11" placeholder="请输入11位手机号" />
        </el-form-item>
        <el-form-item label="住址" prop="address">
          <AddressInput
            v-model="empForm.address"
            layout="stack"
            detail-placeholder="详细居住街道门牌（必填）"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="empDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEmp" @click="submitEmp">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="chargeDialog" title="指派店铺负责人" width="460px">
      <el-alert
        v-if="currentShopActiveCharge"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        :title="`该店铺当前负责人为「${appStore.employeeName(currentShopActiveCharge.employee_id)}」，指定新负责人后原记录将自动失效`"
      />
      <el-form :model="chargeForm" label-width="90px">
        <el-form-item label="店铺" required>
          <el-select v-model="chargeForm.shop_id" style="width: 100%">
            <el-option v-for="s in shops" :key="s.id" :label="`${s.shop_name} (${s.platform})`" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责员工" required>
          <el-select v-model="chargeForm.employee_id" placeholder="仅可选择在职员工" style="width: 100%">
            <el-option v-for="e in activeEmployees" :key="e.id" :label="e.name" :value="e.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="生效开始日">
          <el-date-picker v-model="chargeForm.start_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="chargeDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingCharge" @click="submitCharge">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="dictDialog" :title="editingDictId ? '编辑字典项' : '新增字典项'" width="440px">
      <el-form :model="dictForm" label-width="90px">
        <el-form-item label="字典类型" required>
          <el-input v-model="dictForm.dict_type" :disabled="Boolean(editingDictId)" placeholder="如 customer_level" />
        </el-form-item>
        <el-form-item label="字典编码" required>
          <el-input v-model="dictForm.dict_code" :disabled="Boolean(editingDictId)" />
        </el-form-item>
        <el-form-item label="显示名称" required><el-input v-model="dictForm.dict_label" /></el-form-item>
        <el-form-item label="排序号"><el-input-number v-model="dictForm.sort" :min="0" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dictDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingDict" @click="submitDict">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { orgApi } from "@/api/org";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  Employee,
  EmployeeShopCharge,
  LegalEntity,
  Shop,
  SysDict,
  TaxpayerType,
  Warehouse,
} from "@/types/api";
import AddressInput from "@/components/AddressInput.vue";
import { confirmAction } from "@/utils/confirm";

const appStore = useAppStore();
const authStore = useAuthStore();
const activeTab = ref("entities");
const loading = ref(false);

const entities = ref<LegalEntity[]>([]);
const entityKeyword = ref("");
const entityTaxpayerFilter = ref<TaxpayerType | "">("");
const entityDialog = ref(false);
const savingEntity = ref(false);
const editingEntityId = ref<number | null>(null);
const entityForm = reactive({
  entity_code: "",
  entity_name: "",
  short_name: "",
  taxpayer_type: "SMALL_SCALE" as TaxpayerType,
  tax_no: "",
  legal_person: "",
  bank_name: "",
  bank_account: "",
  bank_cnaps: "",
  contact_person: "",
  contact_phone: "",
  address: "",
  remark: "",
});

const shops = ref<Shop[]>([]);
const shopEntityFilter = ref<number | undefined>(undefined);
const shopTaxpayerFilter = ref<TaxpayerType | "">("");
const editingShopId = ref<number | null>(null);
const warehouses = ref<Warehouse[]>([]);
const employees = ref<Employee[]>([]);
const activeEmployees = computed(() => employees.value.filter((e) => e.status === 1));
const charges = ref<EmployeeShopCharge[]>([]);
const dicts = ref<SysDict[]>([]);

const shopDialog = ref(false);
const savingShop = ref(false);
const whDialog = ref(false);
const savingWh = ref(false);
const editingWhId = ref<number | null>(null);
const empDialog = ref(false);
const editingEmpId = ref<number | null>(null);
const savingEmp = ref(false);
const empFormRef = ref<FormInstance>();
const empRules: FormRules = {
  name: [{ required: true, whitespace: true, message: "请输入姓名", trigger: "blur" }],
  gender: [{ required: true, message: "请选择性别", trigger: "change" }],
  id_card: [
    { required: true, whitespace: true, message: "请输入身份证号", trigger: "blur" },
    {
      pattern: /^\d{17}[\dXx]$/,
      message: "身份证号必须为18位（前17位为数字，末位可为数字或X）",
      trigger: "blur",
    },
  ],
  phone: [
    { required: true, whitespace: true, message: "请输入手机号", trigger: "blur" },
    {
      pattern: /^1[3-9]\d{9}$/,
      message: "手机号必须为11位有效手机号码",
      trigger: "blur",
    },
  ],
  address: [{ required: true, whitespace: true, message: "请输入住址", trigger: "blur" }],
};
const chargeDialog = ref(false);
const savingCharge = ref(false);
const dictDialog = ref(false);
const savingDict = ref(false);
const editingDictId = ref<number | null>(null);

const shopForm = reactive({
  entity_id: undefined as number | undefined,
  shop_name: "",
  platform: "1688" as Shop["platform"],
  shop_url: "",
});
const whForm = reactive({ warehouse_code: "", warehouse_name: "", contact: "", phone: "", address: "" });
const empForm = reactive({
  name: "",
  gender: "男" as "男" | "女" | "",
  id_card: "",
  phone: "",
  address: "",
});
const chargeForm = reactive<{ shop_id?: number; employee_id?: number; start_date?: string }>({});
const dictForm = reactive({ dict_type: "", dict_code: "", dict_label: "", sort: 0 });

async function loadEntities() {
  entities.value = await orgApi.listEntities({
    keyword: entityKeyword.value || undefined,
    taxpayer_type: entityTaxpayerFilter.value || undefined,
  });
}

async function loadShops() {
  shops.value = await orgApi.listShops({
    entity_id: shopEntityFilter.value || undefined,
    taxpayer_type: shopTaxpayerFilter.value || undefined,
  });
}

async function loadAll() {
  loading.value = true;
  try {
    const [entAll, sAll, w, e, c, d] = await Promise.all([
      orgApi.listEntities(),
      orgApi.listShops(),
      orgApi.listWarehouses(),
      orgApi.listEmployees(),
      orgApi.listShopCharges(),
      orgApi.listDicts(),
    ]);
    appStore.entities = entAll;
    appStore.shops = sAll;
    appStore.warehouses = w;
    appStore.employees = e;
    warehouses.value = w;
    employees.value = e;
    charges.value = c;
    dicts.value = d;
    await Promise.all([loadEntities(), loadShops()]);
  } finally {
    loading.value = false;
  }
}

function openCreateEntity() {
  editingEntityId.value = null;
  Object.assign(entityForm, {
    entity_code: "",
    entity_name: "",
    short_name: "",
    taxpayer_type: "SMALL_SCALE" as TaxpayerType,
    tax_no: "",
    legal_person: "",
    bank_name: "",
    bank_account: "",
    bank_cnaps: "",
    contact_person: "",
    contact_phone: "",
    address: "",
    remark: "",
  });
  entityDialog.value = true;
}

function openEditEntity(row: LegalEntity) {
  editingEntityId.value = row.id;
  Object.assign(entityForm, {
    entity_code: row.entity_code || "",
    entity_name: row.entity_name || "",
    short_name: row.short_name || "",
    taxpayer_type: (row.taxpayer_type === "GENERAL" ? "GENERAL" : "SMALL_SCALE") as TaxpayerType,
    tax_no: row.tax_no || "",
    legal_person: row.legal_person || "",
    bank_name: row.bank_name || "",
    bank_account: row.bank_account || "",
    bank_cnaps: row.bank_cnaps || "",
    contact_person: row.contact_person || "",
    contact_phone: row.contact_phone || "",
    address: row.address || "",
    remark: row.remark || "",
  });
  entityDialog.value = true;
}

async function submitEntity() {
  if (!entityForm.entity_name.trim()) {
    ElMessage.warning("请填写公司全称");
    return;
  }
  const payload = { ...entityForm, entity_name: entityForm.entity_name.trim() };
  savingEntity.value = true;
  try {
    if (editingEntityId.value) {
      await orgApi.updateEntity(editingEntityId.value, payload);
      ElMessage.success("经营主体已更新");
    } else {
      await orgApi.createEntity(payload);
      ElMessage.success("经营主体已创建");
    }
    entityDialog.value = false;
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingEntity.value = false;
  }
}

async function removeEntity(id: number) {
  if (!(await confirmAction("确认删除该经营主体档案？", "删除经营主体"))) return;
  try {
    await orgApi.deleteEntity(id);
    ElMessage.success("已删除");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}

function openCreateShop() {
  editingShopId.value = null;
  Object.assign(shopForm, { entity_id: undefined, shop_name: "", platform: "1688", shop_url: "" });
  shopDialog.value = true;
}

function openEditShop(row: Shop) {
  editingShopId.value = row.id;
  Object.assign(shopForm, {
    entity_id: row.entity_id ?? undefined,
    shop_name: row.shop_name || "",
    platform: row.platform,
    shop_url: row.shop_url || "",
  });
  shopDialog.value = true;
}

async function submitShop() {
  if (!editingShopId.value && !shopForm.entity_id) {
    ElMessage.warning("请选择所属公司主体");
    return;
  }
  if (!shopForm.shop_name.trim()) {
    ElMessage.warning("请填写店铺名称");
    return;
  }
  savingShop.value = true;
  try {
    if (editingShopId.value) {
      await orgApi.updateShop(editingShopId.value, {
        entity_id: shopForm.entity_id ? Number(shopForm.entity_id) : 0,
        shop_name: shopForm.shop_name.trim(),
        platform: shopForm.platform,
        shop_url: shopForm.shop_url.trim(),
      });
      ElMessage.success("店铺已更新");
    } else {
      await orgApi.createShop({
        entity_id: Number(shopForm.entity_id),
        shop_name: shopForm.shop_name.trim(),
        platform: shopForm.platform,
        shop_url: shopForm.shop_url.trim(),
      });
      ElMessage.success("店铺已创建");
    }
    shopDialog.value = false;
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingShop.value = false;
  }
}
async function removeShop(id: number) {
  if (!(await confirmAction("确认删除该店铺？", "删除店铺"))) return;
  await orgApi.deleteShop(id);
  ElMessage.success("已删除");
  await loadAll();
}
function openCreateWh() {
  editingWhId.value = null;
  Object.assign(whForm, { warehouse_code: "", warehouse_name: "", contact: "", phone: "", address: "" });
  whDialog.value = true;
}
function openEditWh(row: Warehouse) {
  editingWhId.value = row.id;
  Object.assign(whForm, {
    warehouse_code: row.warehouse_code || "",
    warehouse_name: row.warehouse_name || "",
    contact: row.contact || "",
    phone: row.phone || "",
    address: row.address || "",
  });
  whDialog.value = true;
}
async function submitWh() {
  if (!whForm.warehouse_code.trim() || !whForm.warehouse_name.trim()) {
    ElMessage.warning("请填写仓库编码和仓库名称");
    return;
  }
  savingWh.value = true;
  try {
    const payload = {
      warehouse_code: whForm.warehouse_code.trim(),
      warehouse_name: whForm.warehouse_name.trim(),
      contact: whForm.contact.trim(),
      phone: whForm.phone.trim(),
      address: whForm.address.trim(),
    };
    if (editingWhId.value) {
      await orgApi.updateWarehouse(editingWhId.value, payload);
      ElMessage.success("仓库已更新");
    } else {
      await orgApi.createWarehouse(payload);
      ElMessage.success("仓库已创建");
    }
    whDialog.value = false;
    await loadAll();
  } finally {
    savingWh.value = false;
  }
}
async function removeWh(id: number) {
  if (!(await confirmAction("确认删除该仓库？", "删除仓库"))) return;
  await orgApi.deleteWarehouse(id);
  ElMessage.success("已删除");
  await loadAll();
}
function openCreateEmp() {
  editingEmpId.value = null;
  Object.assign(empForm, { name: "", gender: "男", id_card: "", phone: "", address: "" });
  empDialog.value = true;
}

function openEditEmp(row: Employee) {
  editingEmpId.value = row.id;
  Object.assign(empForm, {
    name: row.name || "",
    gender: row.gender || "",
    id_card: row.id_card || "",
    phone: row.phone || "",
    address: row.address || "",
  });
  empDialog.value = true;
}

async function submitEmp() {
  const valid = editingEmpId.value
    ? await empFormRef.value
        ?.validateField(["phone", "address"])
        .then(() => true)
        .catch(() => false)
    : await empFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingEmp.value = true;
  try {
    if (editingEmpId.value) {
      await orgApi.updateEmployee(editingEmpId.value, {
        phone: empForm.phone.trim(),
        address: empForm.address.trim(),
      });
      ElMessage.success("员工联系方式与住址已更新");
    } else {
      await orgApi.createEmployee({
        name: empForm.name.trim(),
        gender: empForm.gender,
        id_card: empForm.id_card.trim().toUpperCase(),
        phone: empForm.phone.trim(),
        address: empForm.address.trim(),
      });
      ElMessage.success("员工已创建");
    }
    empDialog.value = false;
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingEmp.value = false;
  }
}

async function setEmpStatus(row: Employee, status: 0 | 1) {
  const actionLabel = status === 0 ? "设为离职" : "恢复在职";
  if (!(await confirmAction(`确认将员工「${row.name}」${actionLabel}？`, actionLabel))) return;
  try {
    await orgApi.updateEmployeeStatus(row.id, status);
    ElMessage.success(status === 0 ? "员工已设为离职" : "员工已恢复在职");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  }
}
const currentShopActiveCharge = computed(() => {
  if (!chargeForm.shop_id) return null;
  return charges.value.find((c) => c.shop_id === chargeForm.shop_id && c.is_valid === 1) || null;
});

function openChargeDialog() {
  chargeForm.shop_id = undefined;
  chargeForm.employee_id = undefined;
  chargeForm.start_date = undefined;
  chargeDialog.value = true;
}

async function submitCharge() {
  if (!chargeForm.shop_id || !chargeForm.employee_id) {
    ElMessage.warning("请选择店铺和在职负责员工");
    return;
  }
  const hadActive = Boolean(currentShopActiveCharge.value);
  savingCharge.value = true;
  try {
    await orgApi.createShopCharge(chargeForm);
    chargeDialog.value = false;
    ElMessage.success(hadActive ? "已指派新负责人，原负责记录已自动失效" : "已指派店铺负责人");
    await loadAll();
  } catch {
    // 统一错误提示已由 axios 响应拦截器弹出
  } finally {
    savingCharge.value = false;
  }
}
async function deactivateCharge(id: number) {
  if (!(await confirmAction("确认停用该店铺负责接管记录？", "停用接管"))) return;
  await orgApi.deactivateShopCharge(id);
  ElMessage.success("已停用该接管记录");
  await loadAll();
}
function openCreateDict() {
  editingDictId.value = null;
  Object.assign(dictForm, { dict_type: "", dict_code: "", dict_label: "", sort: 0 });
  dictDialog.value = true;
}
function openEditDict(row: SysDict) {
  editingDictId.value = row.id;
  Object.assign(dictForm, {
    dict_type: row.dict_type,
    dict_code: row.dict_code,
    dict_label: row.dict_label,
    sort: row.sort ?? 0,
  });
  dictDialog.value = true;
}
async function submitDict() {
  if (!dictForm.dict_type.trim() || !dictForm.dict_code.trim() || !dictForm.dict_label.trim()) {
    ElMessage.warning("请完整填写字典类型、编码和显示名称");
    return;
  }
  savingDict.value = true;
  try {
    if (editingDictId.value) {
      await orgApi.updateDict(editingDictId.value, {
        dict_label: dictForm.dict_label.trim(),
        sort: dictForm.sort,
      });
      ElMessage.success("字典项已更新");
    } else {
      await orgApi.createDict({
        dict_type: dictForm.dict_type.trim(),
        dict_code: dictForm.dict_code.trim(),
        dict_label: dictForm.dict_label.trim(),
        sort: dictForm.sort,
      });
      ElMessage.success("字典项已创建");
    }
    dictDialog.value = false;
    await loadAll();
  } finally {
    savingDict.value = false;
  }
}
async function removeDict(id: number) {
  if (!(await confirmAction("确认删除该租户字典项？", "删除字典项"))) return;
  await orgApi.deleteDict(id);
  ElMessage.success("字典项已删除");
  await loadAll();
}

onMounted(loadAll);
</script>
