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
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openCreateEntity">新增经营主体</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.entity"
          :data="entities"
          v-loading="loadingTab.entities"
          stripe
          size="small"
          empty-text="暂无公司档案"
        >
          <el-table-column prop="entity_code" label="主体编码" width="110" class-name="mono">
            <template #default="{ row }">{{ row.entity_code || "-" }}</template>
          </el-table-column>
          <el-table-column prop="entity_name" label="公司全称" min-width="200" show-overflow-tooltip />
          <el-table-column label="纳税人资质" width="115">
            <template #default="{ row }">
              <el-tag v-if="row.taxpayer_type === 'GENERAL'" type="primary" size="small">一般纳税人</el-tag>
              <el-tag v-else-if="row.taxpayer_type === 'SMALL_SCALE'" type="warning" size="small">小规模</el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
                {{ row.status === 1 ? "启用" : "停用" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="绑定店铺" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ row.shop_count || 0 }} 店</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="tax_no" label="统一信用代码/税号" width="170" class-name="mono">
            <template #default="{ row }">{{ row.tax_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="bank_name" label="开户银行" width="135" show-overflow-tooltip>
            <template #default="{ row }">{{ row.bank_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="bank_account" label="对公账号" width="155" class-name="mono">
            <template #default="{ row }">{{ row.bank_account || "-" }}</template>
          </el-table-column>
          <el-table-column v-if="canWriteOrg" label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditEntity(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-ent:${row.id}`)"
                @click="removeEntity(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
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
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openCreateShop">新增店铺</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.shop"
          :data="shops"
          v-loading="loadingTab.shops"
          stripe
          size="small"
          empty-text="暂无店铺"
        >
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="shop_name" label="店铺名称" min-width="170" show-overflow-tooltip />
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
            <template #default="{ row }">
              <el-tag size="small">{{ row.platform }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="shop_url" label="店铺链接" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ row.shop_url || "-" }}</template>
          </el-table-column>
          <el-table-column v-if="canWriteOrg" label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditShop(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-shop:${row.id}`)"
                @click="removeShop(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>

      <!-- Warehouses -->
      <el-tab-pane label="仓库管理" name="warehouses">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadWarehouses">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openCreateWh">新增仓库</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.warehouse"
          :data="warehouses"
          v-loading="loadingTab.warehouses"
          stripe
          size="small"
          empty-text="暂无仓库"
        >
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="warehouse_code" label="仓库编码" width="120" class-name="mono">
            <template #default="{ row }">{{ row.warehouse_code || "-" }}</template>
          </el-table-column>
          <el-table-column prop="warehouse_name" label="仓库名称" min-width="160" />
          <el-table-column prop="contact" label="联系人" width="110" />
          <el-table-column prop="phone" label="电话" width="130" />
          <el-table-column prop="address" label="地址" min-width="180" show-overflow-tooltip />
          <el-table-column v-if="canWriteOrg" label="操作" width="130" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditWh(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-wh:${row.id}`)"
                @click="removeWh(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>

      <!-- Employees -->
      <el-tab-pane label="员工档案" name="employees">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadEmployees">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openCreateEmp">新增员工</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.employee"
          :data="employees"
          v-loading="loadingTab.employees"
          stripe
          size="small"
          empty-text="暂无员工"
        >
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="name" label="姓名" width="110" />
          <el-table-column prop="gender" label="性别" width="75">
            <template #default="{ row }">{{ row.gender || "-" }}</template>
          </el-table-column>
          <el-table-column prop="id_card" label="身份证号" width="175" class-name="mono">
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
          <el-table-column v-if="canWriteOrg || authStore.isSuperAdmin" label="操作" width="155" fixed="right">
            <template #default="{ row }">
              <el-button v-perm="'org:write'" link type="info" size="small" @click="openEditEmp(row)">编辑</el-button>
              <span v-if="authStore.isSuperAdmin && canWriteOrg" class="action-sep" aria-hidden="true" />
              <el-button
                v-if="authStore.isSuperAdmin && row.status === 1"
                link
                type="warning"
                size="small"
                :loading="isLocked(`emp-status:${row.id}`)"
                @click="setEmpStatus(row, 0)"
              >
                设为离职
              </el-button>
              <el-button
                v-else-if="authStore.isSuperAdmin && row.status === 0"
                link
                type="primary"
                size="small"
                :loading="isLocked(`emp-status:${row.id}`)"
                @click="setEmpStatus(row, 1)"
              >
                恢复在职
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>

      <!-- Shop Charges -->
      <el-tab-pane label="店铺负责接管" name="charges">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadCharges">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openChargeDialog">指派店铺负责人</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.shop-charge"
          :data="charges"
          v-loading="loadingTab.charges"
          stripe
          size="small"
          empty-text="暂无店铺负责记录"
        >
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="店铺名称" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.shopName(row.shop_id) }}</template>
          </el-table-column>
          <el-table-column label="负责员工" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ appStore.employeeName(row.employee_id) }}</template>
          </el-table-column>
          <el-table-column prop="start_date" label="接管开始日" width="130" />
          <el-table-column prop="end_date" label="接管结束日" width="130">
            <template #default="{ row }">{{ row.end_date || "-" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_valid === 1 ? 'success' : 'info'" size="small">
                {{ row.is_valid === 1 ? "有效" : "已失效" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="canWriteOrg" label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.is_valid === 1"
                link
                type="warning"
                size="small"
                :loading="isLocked(`deact-charge:${row.id}`)"
                @click="deactivateCharge(row.id)"
              >
                失效停用
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>

      <!-- System Dicts -->
      <el-tab-pane label="系统字典" name="dicts">
        <div class="page-toolbar">
          <div class="page-toolbar-left">
            <el-button @click="loadDicts">刷新</el-button>
          </div>
          <div class="page-toolbar-actions">
            <el-button v-perm="'org:write'" type="primary" icon="Plus" @click="openCreateDict">新增字典</el-button>
          </div>
        </div>
        <ConfigurableTable
          table-key="org.dict"
          :data="dicts"
          v-loading="loadingTab.dicts"
          stripe
          size="small"
          empty-text="暂无字典项"
        >
          <el-table-column prop="dict_type" label="字典类型" min-width="150" class-name="mono" />
          <el-table-column prop="dict_code" label="字典编码" min-width="140" class-name="mono" />
          <el-table-column prop="dict_label" label="显示名称" min-width="160" />
          <el-table-column prop="sort" label="排序" width="80" align="right" class-name="tabular" />
          <el-table-column v-if="canWriteOrg" label="操作" width="135" fixed="right">
            <template #default="{ row }">
              <el-button link type="info" size="small" @click="openEditDict(row)">编辑</el-button>
              <span class="action-sep" aria-hidden="true" />
              <el-button
                link
                type="danger"
                size="small"
                :loading="isLocked(`del-dict:${row.id}`)"
                @click="removeDict(row.id)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </ConfigurableTable>
      </el-tab-pane>
    </el-tabs>

    <!-- Dialogs -->
    <el-dialog
      v-model="entityDialog"
      :title="editingEntityId ? '编辑公司档案' : '新增公司档案'"
      width="560px"
      @closed="entityFormRef?.clearValidate()"
    >
      <el-form ref="entityFormRef" :model="entityForm" :rules="entityRules" label-width="120px">
        <el-form-item label="公司全称" prop="entity_name">
          <el-input v-model="entityForm.entity_name" placeholder="营业执照公司全称（必填）" />
        </el-form-item>
        <el-form-item label="纳税人资质" prop="taxpayer_type">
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
        <el-form-item v-if="editingEntityId" label="状态">
          <el-switch v-model="entityForm.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="entityDialog = false">取消</el-button>
        <el-button type="primary" :loading="savingEntity" @click="submitEntity">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="shopDialog"
      :title="editingShopId ? '编辑店铺' : '新增店铺'"
      width="480px"
      @closed="shopFormRef?.clearValidate()"
    >
      <el-form ref="shopFormRef" :model="shopForm" :rules="shopRules" label-width="105px">
        <el-form-item label="所属公司主体" prop="entity_id">
          <el-select
            v-model="shopForm.entity_id"
            placeholder="请选择归属公司主体（必填，可搜索）"
            :clearable="false"
            filterable
            no-data-text="暂无可用公司主体，请先在「公司档案」页签新增"
            style="width: 100%"
          >
            <el-option
              v-for="ent in selectableShopEntities"
              :key="ent.id"
              :label="`${ent.entity_name}（${ent.taxpayer_type === 'GENERAL' ? '一般纳税人' : '小规模'}${ent.status === 0 ? ' · 已停用' : ''}）`"
              :value="ent.id"
              :disabled="ent.status !== 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="店铺名称" prop="shop_name"><el-input v-model="shopForm.shop_name" /></el-form-item>
        <el-form-item label="所属平台" prop="platform">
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

    <el-dialog
      v-model="whDialog"
      :title="editingWhId ? '编辑仓库' : '新增仓库'"
      width="500px"
      @closed="whFormRef?.clearValidate()"
    >
      <el-form ref="whFormRef" :model="whForm" :rules="whRules" label-width="90px">
        <el-form-item label="仓库编码" prop="warehouse_code">
          <el-input v-model="whForm.warehouse_code" :disabled="Boolean(editingWhId)" placeholder="如 WK / FQ / JM" />
        </el-form-item>
        <el-form-item label="仓库名称" prop="warehouse_name"><el-input v-model="whForm.warehouse_name" /></el-form-item>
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

    <el-dialog
      v-model="chargeDialog"
      title="指派店铺负责人"
      width="460px"
      @closed="chargeFormRef?.clearValidate()"
    >
      <el-alert
        v-if="currentShopActiveCharge"
        type="warning"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        :title="`该店铺当前负责人为「${appStore.employeeName(currentShopActiveCharge.employee_id)}」，指定新负责人后原记录将自动失效`"
      />
      <el-form ref="chargeFormRef" :model="chargeForm" :rules="chargeRules" label-width="90px">
        <el-form-item label="店铺" prop="shop_id">
          <el-select v-model="chargeForm.shop_id" filterable style="width: 100%">
            <el-option v-for="s in appStore.activeShops" :key="s.id" :label="`${s.shop_name} (${s.platform})`" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责员工" prop="employee_id">
          <el-select v-model="chargeForm.employee_id" placeholder="仅可选择在职员工" filterable style="width: 100%">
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

    <el-dialog
      v-model="dictDialog"
      :title="editingDictId ? '编辑字典项' : '新增字典项'"
      width="440px"
      @closed="dictFormRef?.clearValidate()"
    >
      <el-form ref="dictFormRef" :model="dictForm" :rules="dictRules" label-width="90px">
        <el-form-item label="字典类型" prop="dict_type">
          <el-input v-model="dictForm.dict_type" :disabled="Boolean(editingDictId)" placeholder="如 product_grade" />
        </el-form-item>
        <el-form-item label="字典编码" prop="dict_code">
          <el-input v-model="dictForm.dict_code" :disabled="Boolean(editingDictId)" />
        </el-form-item>
        <el-form-item label="显示名称" prop="dict_label"><el-input v-model="dictForm.dict_label" /></el-form-item>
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
import { computed, onMounted, reactive, ref, watch } from "vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import AddressInput from "@/components/AddressInput.vue";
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
import { confirmAction } from "@/utils/confirm";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";
import { useActionLock } from "@/composables/useActionLock";

type OrgTabKey = "entities" | "shops" | "warehouses" | "employees" | "charges" | "dicts";

const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runEntitiesLatest } = useLatestAsync();
const { run: runShopsLatest } = useLatestAsync();
const { isBusy: isLocked, runLocked: withLock } = useActionLock();

const canWriteOrg = computed(() => authStore.hasPerm("org:write"));
const activeTab = ref<OrgTabKey>("entities");

const loadingTab = reactive<Record<OrgTabKey, boolean>>({
  entities: false,
  shops: false,
  warehouses: false,
  employees: false,
  charges: false,
  dicts: false,
});
const loadedTab = reactive<Record<OrgTabKey, boolean>>({
  entities: false,
  shops: false,
  warehouses: false,
  employees: false,
  charges: false,
  dicts: false,
});

const entities = ref<LegalEntity[]>([]);
const entityKeyword = ref("");
const entityTaxpayerFilter = ref<TaxpayerType | "">("");
const entityDialog = ref(false);
const savingEntity = ref(false);
const entityFormRef = ref<FormInstance>();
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
  status: 1,
});
const entityRules: FormRules = {
  entity_name: [{ required: true, whitespace: true, message: "请填写公司全称", trigger: "blur" }],
  taxpayer_type: [{ required: true, message: "请选择纳税人资质", trigger: "change" }],
};

const shops = ref<Shop[]>([]);
const shopEntityFilter = ref<number | undefined>(undefined);
const shopTaxpayerFilter = ref<TaxpayerType | "">("");
const editingShopId = ref<number | null>(null);
const shopDialog = ref(false);
const savingShop = ref(false);
const shopFormRef = ref<FormInstance>();
const shopForm = reactive({
  entity_id: undefined as number | undefined,
  shop_name: "",
  platform: "1688" as Shop["platform"],
  shop_url: "",
});
const shopRules: FormRules = {
  entity_id: [{ required: true, message: "请选择所属公司主体", trigger: "change" }],
  shop_name: [{ required: true, whitespace: true, message: "请填写店铺名称", trigger: "blur" }],
  platform: [{ required: true, message: "请选择所属平台", trigger: "change" }],
};

const selectableShopEntities = computed(() => {
  const list = appStore.entities.length ? appStore.entities : entities.value;
  return list.filter(
    (e) => e.status === 1 || (shopForm.entity_id !== undefined && e.id === shopForm.entity_id),
  );
});

const warehouses = ref<Warehouse[]>([]);
const whDialog = ref(false);
const savingWh = ref(false);
const whFormRef = ref<FormInstance>();
const editingWhId = ref<number | null>(null);
const whForm = reactive({ warehouse_code: "", warehouse_name: "", contact: "", phone: "", address: "" });
const whRules: FormRules = {
  warehouse_code: [{ required: true, whitespace: true, message: "请填写仓库编码", trigger: "blur" }],
  warehouse_name: [{ required: true, whitespace: true, message: "请填写仓库名称", trigger: "blur" }],
};

const employees = ref<Employee[]>([]);
const activeEmployees = computed(() =>
  (employees.value.length ? employees.value : appStore.employees).filter((e) => e.status === 1),
);
const empDialog = ref(false);
const editingEmpId = ref<number | null>(null);
const savingEmp = ref(false);
const empFormRef = ref<FormInstance>();
const empForm = reactive({
  name: "",
  gender: "男" as "男" | "女" | "",
  id_card: "",
  phone: "",
  address: "",
});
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

const charges = ref<EmployeeShopCharge[]>([]);
const chargeDialog = ref(false);
const savingCharge = ref(false);
const chargeFormRef = ref<FormInstance>();
const chargeForm = reactive<{ shop_id?: number; employee_id?: number; start_date?: string }>({});
const chargeRules: FormRules = {
  shop_id: [{ required: true, message: "请选择店铺", trigger: "change" }],
  employee_id: [{ required: true, message: "请选择在职负责员工", trigger: "change" }],
};

const dicts = ref<SysDict[]>([]);
const dictDialog = ref(false);
const savingDict = ref(false);
const dictFormRef = ref<FormInstance>();
const editingDictId = ref<number | null>(null);
const dictForm = reactive({ dict_type: "", dict_code: "", dict_label: "", sort: 0 });
const dictRules: FormRules = {
  dict_type: [{ required: true, whitespace: true, message: "请填写字典类型", trigger: "blur" }],
  dict_code: [{ required: true, whitespace: true, message: "请填写字典编码", trigger: "blur" }],
  dict_label: [{ required: true, whitespace: true, message: "请填写显示名称", trigger: "blur" }],
};

async function loadEntities() {
  loadingTab.entities = true;
  try {
    const res = await runEntitiesLatest((signal) =>
      orgApi.listEntities(
        {
          keyword: entityKeyword.value.trim() || undefined,
          taxpayer_type: entityTaxpayerFilter.value || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      entities.value = res.data;
      loadedTab.entities = true;
      if (!entityKeyword.value.trim() && !entityTaxpayerFilter.value) {
        appStore.entities = res.data;
      }
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loadingTab.entities = false;
  }
}

async function loadShops() {
  loadingTab.shops = true;
  try {
    const res = await runShopsLatest((signal) =>
      orgApi.listShops(
        {
          entity_id: shopEntityFilter.value || undefined,
          taxpayer_type: shopTaxpayerFilter.value || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      shops.value = res.data;
      loadedTab.shops = true;
      if (shopEntityFilter.value === undefined && !shopTaxpayerFilter.value) {
        appStore.shops = res.data;
      }
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Error toast handled by interceptor
    }
  } finally {
    loadingTab.shops = false;
  }
}

async function loadWarehouses() {
  loadingTab.warehouses = true;
  try {
    const w = await orgApi.listWarehouses();
    warehouses.value = w;
    appStore.warehouses = w;
    loadedTab.warehouses = true;
  } finally {
    loadingTab.warehouses = false;
  }
}

async function loadEmployees() {
  loadingTab.employees = true;
  try {
    const e = await orgApi.listEmployees();
    employees.value = e;
    appStore.employees = e;
    loadedTab.employees = true;
  } finally {
    loadingTab.employees = false;
  }
}

async function loadCharges() {
  loadingTab.charges = true;
  try {
    charges.value = await orgApi.listShopCharges();
    loadedTab.charges = true;
  } finally {
    loadingTab.charges = false;
  }
}

async function loadDicts() {
  loadingTab.dicts = true;
  try {
    dicts.value = await orgApi.listDicts();
    loadedTab.dicts = true;
  } finally {
    loadingTab.dicts = false;
  }
}

function ensureTabLoaded(tab: OrgTabKey) {
  if (loadedTab[tab]) return;
  if (tab === "entities") void loadEntities();
  else if (tab === "shops") void loadShops();
  else if (tab === "warehouses") void loadWarehouses();
  else if (tab === "employees") void loadEmployees();
  else if (tab === "charges") void loadCharges();
  else if (tab === "dicts") void loadDicts();
}

watch(activeTab, (tab) => {
  ensureTabLoaded(tab);
});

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
    status: 1,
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
    status: row.status ?? 1,
  });
  entityDialog.value = true;
}

async function submitEntity() {
  const valid = await entityFormRef.value?.validate().catch(() => false);
  if (!valid) return;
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
    await loadEntities();
    appStore.refreshEntities().catch(() => {});
    if (loadedTab.shops) void loadShops();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingEntity.value = false;
  }
}

async function removeEntity(id: number) {
  if (!(await confirmAction("确认删除该经营主体档案？", "删除经营主体"))) return;
  await withLock(`del-ent:${id}`, async () => {
    try {
      await orgApi.deleteEntity(id);
      ElMessage.success("已删除");
      await loadEntities();
      appStore.refreshEntities().catch(() => {});
    } catch {
      // Error toast handled by interceptor
    }
  });
}

function openCreateShop() {
  editingShopId.value = null;
  Object.assign(shopForm, {
    entity_id: appStore.activeEntities[0]?.id,
    shop_name: "",
    platform: "1688" as Shop["platform"],
    shop_url: "",
  });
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
  const valid = await shopFormRef.value?.validate().catch(() => false);
  if (!valid || !shopForm.entity_id) return;
  savingShop.value = true;
  try {
    const payload = {
      entity_id: Number(shopForm.entity_id),
      shop_name: shopForm.shop_name.trim(),
      platform: shopForm.platform,
      shop_url: shopForm.shop_url.trim(),
    };
    if (editingShopId.value) {
      await orgApi.updateShop(editingShopId.value, payload);
      ElMessage.success("店铺已更新");
    } else {
      await orgApi.createShop(payload);
      ElMessage.success("店铺已创建");
    }
    shopDialog.value = false;
    await loadShops();
    appStore.refreshShops().catch(() => {});
    if (loadedTab.entities) void loadEntities();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingShop.value = false;
  }
}

async function removeShop(id: number) {
  if (!(await confirmAction("确认删除该店铺？", "删除店铺"))) return;
  await withLock(`del-shop:${id}`, async () => {
    try {
      await orgApi.deleteShop(id);
      ElMessage.success("已删除");
      await loadShops();
      appStore.refreshShops().catch(() => {});
      if (loadedTab.entities) void loadEntities();
    } catch {
      // Error toast handled by interceptor
    }
  });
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
  const valid = await whFormRef.value?.validate().catch(() => false);
  if (!valid) return;
  savingWh.value = true;
  try {
    const commonPayload = {
      warehouse_name: whForm.warehouse_name.trim(),
      contact: whForm.contact.trim(),
      phone: whForm.phone.trim(),
      address: whForm.address.trim(),
    };
    if (editingWhId.value) {
      await orgApi.updateWarehouse(editingWhId.value, commonPayload);
      ElMessage.success("仓库已更新");
    } else {
      await orgApi.createWarehouse({
        ...commonPayload,
        warehouse_code: whForm.warehouse_code.trim(),
      });
      ElMessage.success("仓库已创建");
    }
    whDialog.value = false;
    await loadWarehouses();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingWh.value = false;
  }
}

async function removeWh(id: number) {
  if (!(await confirmAction("确认删除该仓库？", "删除仓库"))) return;
  await withLock(`del-wh:${id}`, async () => {
    try {
      await orgApi.deleteWarehouse(id);
      ElMessage.success("已删除");
      await loadWarehouses();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

function openCreateEmp() {
  editingEmpId.value = null;
  Object.assign(empForm, { name: "", gender: "男" as const, id_card: "", phone: "", address: "" });
  empDialog.value = true;
}

function openEditEmp(row: Employee) {
  editingEmpId.value = row.id;
  Object.assign(empForm, {
    name: row.name || "",
    gender: (row.gender || "") as "男" | "女" | "",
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
    await loadEmployees();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingEmp.value = false;
  }
}

async function setEmpStatus(row: Employee, status: 0 | 1) {
  const actionLabel = status === 0 ? "设为离职" : "恢复在职";
  if (!(await confirmAction(`确认将员工「${row.name}」${actionLabel}？`, actionLabel))) return;
  await withLock(`emp-status:${row.id}`, async () => {
    try {
      await orgApi.updateEmployeeStatus(row.id, status);
      ElMessage.success(status === 0 ? "员工已设为离职" : "员工已恢复在职");
      await loadEmployees();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

const currentShopActiveCharge = computed(() => {
  if (!chargeForm.shop_id) return null;
  return charges.value.find((c) => c.shop_id === chargeForm.shop_id && c.is_valid === 1) || null;
});

function openChargeDialog() {
  const today = new Date();
  const ymd = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  chargeForm.shop_id = undefined;
  chargeForm.employee_id = undefined;
  chargeForm.start_date = ymd;
  chargeDialog.value = true;
}

async function submitCharge() {
  const valid = await chargeFormRef.value?.validate().catch(() => false);
  if (!valid || !chargeForm.shop_id || !chargeForm.employee_id) return;
  const hadActive = Boolean(currentShopActiveCharge.value);
  savingCharge.value = true;
  try {
    await orgApi.createShopCharge({
      shop_id: chargeForm.shop_id,
      employee_id: chargeForm.employee_id,
      start_date: chargeForm.start_date || undefined,
    });
    chargeDialog.value = false;
    ElMessage.success(hadActive ? "已指派新负责人，原负责记录已自动失效" : "已指派店铺负责人");
    await loadCharges();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingCharge.value = false;
  }
}

async function deactivateCharge(id: number) {
  if (!(await confirmAction("确认停用该店铺负责接管记录？", "停用接管"))) return;
  await withLock(`deact-charge:${id}`, async () => {
    try {
      await orgApi.deactivateShopCharge(id);
      ElMessage.success("已停用该接管记录");
      await loadCharges();
    } catch {
      // Error toast handled by interceptor
    }
  });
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
  const valid = await dictFormRef.value?.validate().catch(() => false);
  if (!valid) return;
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
    await loadDicts();
  } catch {
    // Error toast handled by interceptor
  } finally {
    savingDict.value = false;
  }
}

async function removeDict(id: number) {
  if (!(await confirmAction("确认删除该字典项？", "删除字典项"))) return;
  await withLock(`del-dict:${id}`, async () => {
    try {
      await orgApi.deleteDict(id);
      ElMessage.success("字典项已删除");
      await loadDicts();
    } catch {
      // Error toast handled by interceptor
    }
  });
}

onMounted(() => {
  ensureTabLoaded(activeTab.value);
});
</script>
