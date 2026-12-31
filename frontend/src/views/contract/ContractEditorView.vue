<template>
  <div v-loading="initializing" class="contract-editor-page">
    <header class="editor-topbar">
      <div class="topbar-left">
        <el-button icon="ArrowLeft" @click="goBack">返回列表</el-button>
        <div class="topbar-title-block">
          <div class="topbar-title-row">
            <h1 class="topbar-heading">{{ pageHeading }}</h1>
            <el-tag :type="CONTRACT_DIRECTION_MAP[form.direction]?.type || 'info'" size="small">
              {{ CONTRACT_DIRECTION_MAP[form.direction]?.label }}
            </el-tag>
            <span v-if="editingContractNo" class="mono topbar-no">{{ editingContractNo }}</span>
          </div>
          <div class="topbar-approval-hint">
            <el-tag
              v-if="approvalReasons.length === 0"
              type="success"
              size="small"
              effect="light"
            >
              符合标准模板 · 提交后直接定稿
            </el-tag>
            <el-tag v-else type="warning" size="small" effect="light">
              提交后将进入主管轻审批：{{ approvalReasons.join("；") }}
            </el-tag>
          </div>
        </div>
      </div>

      <div class="topbar-actions">
        <el-button
          v-if="editingId"
          icon="Printer"
          @click="goPrint"
        >
          打印预览
        </el-button>
        <el-button :loading="savingDraft" @click="saveContract(false)">
          保存草稿
        </el-button>
        <el-button type="primary" :loading="savingAndSubmit" @click="saveContract(true)">
          保存并提交
        </el-button>
      </div>
    </header>

    <el-alert
      v-if="sourceDocNotice"
      type="info"
      show-icon
      :closable="false"
      :title="sourceDocNotice"
    />

    <div v-if="isStackedLayout" class="mobile-mode-switcher" role="tablist" aria-label="编辑与预览切换">
      <button
        type="button"
        role="tab"
        :aria-selected="narrowPane === 'form'"
        class="mode-switch-btn"
        :class="{ 'is-active': narrowPane === 'form' }"
        @click="narrowPane = 'form'"
      >
        编辑表单
      </button>
      <button
        type="button"
        role="tab"
        :aria-selected="narrowPane === 'preview'"
        class="mode-switch-btn"
        :class="{ 'is-active': narrowPane === 'preview' }"
        @click="narrowPane = 'preview'"
      >
        A4 实时预览
      </button>
    </div>

    <div class="editor-workspace" :class="{ 'is-stacked': isStackedLayout }">
      <div
        v-show="!isStackedLayout || narrowPane === 'form'"
        class="editor-form-pane"
      >
        <el-form :model="form" label-position="top" size="default" class="editor-form">
          <section class="form-section">
            <h2 class="section-heading">1. 基础信息与模板</h2>
            <el-row :gutter="12">
              <el-col :xs="24" :sm="12">
                <el-form-item label="合同方向">
                  <el-radio-group
                    v-model="form.direction"
                    :disabled="directionLocked"
                    @change="onDirectionChange"
                  >
                    <el-radio-button
                      v-if="authStore.canWriteSalesContracts"
                      value="SALES"
                    >
                      销售合同
                    </el-radio-button>
                    <el-radio-button
                      v-if="authStore.canWritePurchaseContracts"
                      value="PURCHASE"
                    >
                      采购合同
                    </el-radio-button>
                  </el-radio-group>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="12">
                <el-form-item label="合同类型" required>
                  <el-select
                    v-model="form.contract_type"
                    style="width: 100%"
                    @change="onContractTypeChange"
                  >
                    <el-option label="现货合同" value="SPOT" />
                    <el-option label="月结合同" value="MONTHLY" />
                    <el-option label="框架协议" value="FRAMEWORK" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="24">
                <el-form-item label="套用标准模板">
                  <el-select
                    v-model="form.template_id"
                    placeholder="选择模板自动填充条款"
                    clearable
                    style="width: 100%"
                    @change="onTemplateSelect"
                  >
                    <el-option
                      v-for="tpl in availableTemplates"
                      :key="tpl.id"
                      :label="tpl.template_name"
                      :value="tpl.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>

            <el-form-item label="合同正文标题" required>
              <el-input
                v-model="form.title"
                maxlength="255"
                placeholder="如：植物提取物及生物原料购销合同"
              />
            </el-form-item>

            <el-row :gutter="12">
              <el-col :xs="24" :sm="8">
                <el-form-item label="签约日期">
                  <el-date-picker
                    v-model="form.sign_date"
                    type="date"
                    value-format="YYYY-MM-DD"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="有效期至">
                  <el-date-picker
                    v-model="form.valid_until"
                    type="date"
                    value-format="YYYY-MM-DD"
                    placeholder="选填"
                    clearable
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="签约地点">
                  <el-input
                    v-model="form.sign_place"
                    maxlength="128"
                    placeholder="如：山西太原"
                  />
                </el-form-item>
              </el-col>
            </el-row>

            <el-row :gutter="12">
              <el-col :xs="24" :sm="form.direction === 'SALES' ? 24 : 12">
                <el-form-item label="我司签约主体" required>
                  <el-select
                    v-model="form.entity_id"
                    filterable
                    placeholder="选择我司经营主体"
                    style="width: 100%"
                    @change="onEntityChange"
                  >
                    <el-option
                      v-for="ent in appStore.activeEntities"
                      :key="ent.id"
                      :label="ent.entity_name"
                      :value="ent.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="form.direction === 'SALES'" :xs="24" :sm="12">
                <el-form-item label="归属店铺">
                  <el-select
                    v-model="form.shop_id"
                    filterable
                    clearable
                    placeholder="选择店铺"
                    style="width: 100%"
                    @change="onShopChange"
                  >
                    <el-option
                      v-for="s in appStore.writableShops"
                      :key="s.id"
                      :label="s.shop_name"
                      :value="s.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="12">
                <el-form-item label="经办人">
                  <el-select
                    v-model="form.employee_id"
                    filterable
                    clearable
                    :disabled="authStore.isSelfScope"
                    placeholder="默认当前登录员工"
                    style="width: 100%"
                  >
                    <el-option
                      v-for="emp in appStore.activeEmployees"
                      :key="emp.id"
                      :label="emp.name"
                      :value="emp.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>
          </section>

          <section class="form-section">
            <h2 class="section-heading">
              2. {{ form.direction === "SALES" ? "签约客户（甲方买方）与主体信息" : "签约供应商（乙方卖方）与主体信息" }}
            </h2>

            <el-row :gutter="12">
              <el-col :xs="24" :sm="14">
                <el-form-item v-if="form.direction === 'SALES'" label="选择客户（甲方买方）" required>
                  <CustomerPicker
                    v-model="form.customer_id"
                    default-pool-scope="PRIVATE"
                    disable-public
                    :clearable="false"
                    placeholder="搜索并选择签约客户"
                    @change="onCustomerChange"
                  />
                </el-form-item>
                <el-form-item v-else label="选择供应商（乙方卖方）" required>
                  <el-select
                    v-model="form.supplier_id"
                    filterable
                    placeholder="选择启用中的供应商"
                    style="width: 100%"
                    @change="onSupplierChange"
                  >
                    <el-option
                      v-for="sup in appStore.activeSuppliers"
                      :key="sup.id"
                      :label="sup.supplier_code ? `${sup.supplier_code} · ${sup.supplier_name}` : sup.supplier_name"
                      :value="sup.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="10">
                <el-form-item label="对方签约联系人">
                  <el-select
                    v-model="form.contact_id"
                    clearable
                    placeholder="选填，自动同步至合同"
                    style="width: 100%"
                    @change="onContactChange"
                  >
                    <el-option
                      v-for="ct in counterpartyContacts"
                      :key="ct.id"
                      :label="ct.position ? `${ct.contact_name}（${ct.position}）` : ct.contact_name"
                      :value="ct.id"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>

            <el-collapse v-model="partyCollapse" class="party-collapse">
              <el-collapse-item
                :title="`补充 / 核对甲方（买方 · ${partyA.name || '未填'}）开票及签约信息`"
                name="partyA"
              >
                <el-row :gutter="10">
                  <el-col :xs="24" :sm="12">
                    <el-form-item label="单位全称">
                      <el-input v-model="partyA.name" maxlength="255" placeholder="营业执照全称" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="12">
                    <el-form-item label="统一社会信用代码 / 税号">
                      <el-input v-model="partyA.credit_code" maxlength="64" placeholder="18位税号" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="法定代表人">
                      <el-input v-model="partyA.legal_person" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="联系人">
                      <el-input v-model="partyA.contact_person" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="联系电话">
                      <el-input v-model="partyA.phone" maxlength="32" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="24">
                    <el-form-item label="单位地址">
                      <el-input v-model="partyA.address" maxlength="255" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="开户银行">
                      <el-input v-model="partyA.bank_name" maxlength="128" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="银行账号">
                      <el-input v-model="partyA.bank_account" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="开户行行号">
                      <el-input v-model="partyA.bank_cnaps" maxlength="32" />
                    </el-form-item>
                  </el-col>
                </el-row>
              </el-collapse-item>

              <el-collapse-item
                :title="`补充 / 核对乙方（卖方 · ${partyB.name || '未填'}）开票及收款账户`"
                name="partyB"
              >
                <el-row :gutter="10">
                  <el-col :xs="24" :sm="12">
                    <el-form-item label="单位全称">
                      <el-input v-model="partyB.name" maxlength="255" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="12">
                    <el-form-item label="统一社会信用代码 / 税号">
                      <el-input v-model="partyB.credit_code" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="法定代表人">
                      <el-input v-model="partyB.legal_person" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="联系人">
                      <el-input v-model="partyB.contact_person" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="联系电话">
                      <el-input v-model="partyB.phone" maxlength="32" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="24">
                    <el-form-item label="单位地址">
                      <el-input v-model="partyB.address" maxlength="255" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="开户银行">
                      <el-input v-model="partyB.bank_name" maxlength="128" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="银行账号">
                      <el-input v-model="partyB.bank_account" maxlength="64" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="8">
                    <el-form-item label="开户行行号">
                      <el-input v-model="partyB.bank_cnaps" maxlength="32" />
                    </el-form-item>
                  </el-col>
                </el-row>
              </el-collapse-item>
            </el-collapse>
          </section>

          <section class="form-section">
            <div class="section-head-row">
              <h2 class="section-heading" style="margin-bottom: 0">
                3. 标的物明细（{{ form.items.length }} 项）
              </h2>
              <div class="section-head-actions">
                <el-button size="small" type="primary" plain icon="Plus" @click="skuPickerOpen = true">
                  从原料库选择 SKU
                </el-button>
                <el-button size="small" @click="addCustomItem">+ 添加自定义行</el-button>
              </div>
            </div>

            <div v-if="!form.items.length" class="items-empty-box">
              <span>
                {{
                  form.contract_type === "FRAMEWORK"
                    ? "框架协议可不填明细，或添加参考报价品种"
                    : "请至少添加一项商品标的明细"
                }}
              </span>
              <el-button size="small" type="primary" plain icon="Plus" @click="skuPickerOpen = true">
                挑选原料 SKU
              </el-button>
            </div>

            <div v-else class="items-card-list">
              <div v-for="(item, idx) in form.items" :key="idx" class="item-editor-card">
                <div class="item-card-top">
                  <span class="item-index-badge tabular">#{{ idx + 1 }}</span>
                  <el-tag v-if="item.sku_code" size="small" type="info" effect="plain" class="mono">
                    {{ item.sku_code }}
                  </el-tag>
                  <el-tag v-else size="small" type="warning" effect="plain">自定义品项</el-tag>
                  <span class="item-subtotal tabular">
                    小计：<strong>{{ formatMoney(draftTotals.lineAmounts[idx] || 0) }}</strong>
                  </span>
                  <el-button
                    link
                    type="danger"
                    size="small"
                    icon="Delete"
                    @click="form.items.splice(idx, 1)"
                  >
                    删除
                  </el-button>
                </div>

                <el-row :gutter="8">
                  <el-col :xs="24" :sm="10">
                    <el-form-item label="品名" required>
                      <el-input v-model="item.product_name" size="small" maxlength="255" placeholder="原料名称" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="9">
                    <el-form-item label="规格参数（含量/目数/CAS）">
                      <el-input v-model="item.spec_text" size="small" maxlength="255" placeholder="如：含量 98% / 80目" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :sm="5">
                    <el-form-item label="包装规格">
                      <el-input v-model="item.package_size" size="small" maxlength="100" placeholder="25kg/桶" />
                    </el-form-item>
                  </el-col>
                </el-row>

                <el-row :gutter="8">
                  <el-col :xs="12" :sm="6">
                    <el-form-item label="数量" required>
                      <el-input-number
                        v-model="item.quantity"
                        :min="0.0001"
                        :precision="4"
                        size="small"
                        controls-position="right"
                        style="width: 100%"
                      />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="12" :sm="4">
                    <el-form-item label="单位">
                      <el-input v-model="item.unit" size="small" maxlength="20" placeholder="kg" />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="12" :sm="6">
                    <el-form-item label="单价 (元)" required>
                      <el-input-number
                        v-model="item.unit_price"
                        :min="0"
                        :precision="4"
                        size="small"
                        controls-position="right"
                        style="width: 100%"
                      />
                    </el-form-item>
                  </el-col>
                  <el-col :xs="12" :sm="8">
                    <el-form-item label="质量标准">
                      <el-input
                        v-model="item.quality_standard"
                        size="small"
                        maxlength="255"
                        placeholder="符合出厂COA标准"
                      />
                    </el-form-item>
                  </el-col>
                </el-row>

                <el-form-item label="行备注" style="margin-bottom: 0">
                  <el-input
                    v-model="item.item_remark"
                    size="small"
                    maxlength="255"
                    placeholder="选填，如批次效期要求、留样说明"
                  />
                </el-form-item>
              </div>
            </div>

            <div class="items-total-strip">
              <div class="tabular">
                合计数量：<strong>{{ draftTotals.totalQty }}</strong>
              </div>
              <div class="total-amount-group">
                <span class="tabular">
                  合计金额：<strong class="total-money">{{ formatMoney(draftTotals.totalAmount) }}</strong>
                </span>
                <span class="total-cn">大写：{{ draftTotals.totalAmountCn }}</span>
              </div>
            </div>
          </section>

          <section class="form-section">
            <h2 class="section-heading">4. 税费、结算与交付条款</h2>
            <el-row :gutter="12">
              <el-col :xs="24" :sm="12">
                <el-form-item label="含税模式" required>
                  <el-select v-model="form.tax_mode" style="width: 100%" @change="onTaxModeChange">
                    <el-option
                      v-for="(label, key) in CONTRACT_TAX_MODE_MAP"
                      :key="key"
                      :label="label"
                      :value="key"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="12">
                <el-form-item label="税率 (%)">
                  <el-input-number
                    v-model="form.tax_rate"
                    :min="0"
                    :max="100"
                    :precision="2"
                    :disabled="form.tax_mode === 'TAX_EXCLUDED'"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
            </el-row>

            <el-row :gutter="12">
              <el-col :xs="24" :sm="10">
                <el-form-item label="结算方式" required>
                  <el-select v-model="form.settlement_type" style="width: 100%">
                    <el-option
                      v-for="(label, key) in CONTRACT_SETTLEMENT_TYPE_MAP"
                      :key="key"
                      :label="label"
                      :value="key"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="form.settlement_type === 'DEPOSIT_BALANCE'" :xs="24" :sm="7">
                <el-form-item label="定金比例 (%)">
                  <el-input-number
                    v-model="form.deposit_ratio"
                    :min="0"
                    :max="100"
                    :precision="2"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col v-if="form.settlement_type === 'MONTHLY'" :xs="24" :sm="7">
                <el-form-item label="月结结清日（次月）">
                  <el-input-number
                    v-model="form.monthly_due_day"
                    :min="1"
                    :max="31"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="7">
                <el-form-item label="运费承担">
                  <el-select v-model="form.freight_payer" style="width: 100%">
                    <el-option
                      v-for="(label, key) in CONTRACT_FREIGHT_PAYER_MAP"
                      :key="key"
                      :label="label"
                      :value="key"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>

            <el-row :gutter="12">
              <el-col :xs="24" :sm="8">
                <el-form-item label="交货期限（天）">
                  <el-input-number
                    v-model="form.delivery_days"
                    :min="0"
                    :max="3650"
                    controls-position="right"
                    style="width: 100%"
                  />
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="收货联系人">
                  <el-input v-model="form.delivery_contact" maxlength="50" />
                </el-form-item>
              </el-col>
              <el-col :xs="24" :sm="8">
                <el-form-item label="收货电话">
                  <el-input v-model="form.delivery_phone" maxlength="32" />
                </el-form-item>
              </el-col>
            </el-row>

            <el-form-item label="交付 / 收货地址">
              <AddressInput v-model="form.delivery_address" layout="stack" />
            </el-form-item>

            <el-form-item label="合同补充约定 / 备注" style="margin-bottom: 0">
              <el-input
                v-model="form.remark"
                type="textarea"
                :rows="2"
                maxlength="500"
                show-word-limit
                placeholder="选填，将同步打印至合同补充约定区域"
              />
            </el-form-item>
          </section>

          <section class="form-section">
            <div class="section-head-row">
              <div class="clause-section-title">
                <h2 class="section-heading" style="margin-bottom: 0">
                  5. 合同条款（{{ form.clauses.length }} 条）
                </h2>
                <el-tag
                  v-if="isClausesModified"
                  size="small"
                  type="warning"
                  effect="plain"
                >
                  已修改模板条款
                </el-tag>
              </div>
              <div class="section-head-actions">
                <el-button
                  v-if="selectedTemplate && isClausesModified"
                  size="small"
                  link
                  type="primary"
                  @click="restoreTemplateClauses"
                >
                  恢复模板默认条款
                </el-button>
                <el-button size="small" icon="Plus" @click="addClause">新增条款</el-button>
              </div>
            </div>

            <div class="clauses-editor-list">
              <div v-for="(cl, idx) in form.clauses" :key="idx" class="clause-editor-card">
                <div class="clause-editor-head">
                  <el-input
                    v-model="cl.title"
                    size="small"
                    maxlength="128"
                    placeholder="条款标题"
                    style="flex: 1"
                  />
                  <el-button
                    size="small"
                    text
                    icon="ArrowUp"
                    :disabled="idx === 0"
                    @click="moveClause(idx, -1)"
                  />
                  <el-button
                    size="small"
                    text
                    icon="ArrowDown"
                    :disabled="idx === form.clauses.length - 1"
                    @click="moveClause(idx, 1)"
                  />
                  <el-button
                    size="small"
                    text
                    type="danger"
                    icon="Delete"
                    @click="form.clauses.splice(idx, 1)"
                  />
                </div>
                <el-input
                  v-model="cl.body"
                  type="textarea"
                  :rows="3"
                  maxlength="4000"
                  placeholder="条款正文"
                />
              </div>
            </div>
          </section>
        </el-form>
      </div>

      <aside
        v-show="!isStackedLayout || narrowPane === 'preview'"
        class="editor-preview-pane"
        aria-label="合同 A4 实时预览"
      >
        <div class="preview-pane-header">
          <span class="preview-pane-title">A4 正式版实时预览</span>
          <span class="preview-scale-badge tabular">{{ Math.round(previewScale * 100) }}%</span>
        </div>
        <div ref="previewHostRef" class="preview-scroll-stage">
          <div
            class="preview-scale-box"
            :style="{
              width: `${Math.round(A4_WIDTH_PX * previewScale)}px`,
              height: `${Math.round(sheetHeightPx * previewScale)}px`,
            }"
          >
            <div
              ref="sheetMeasureRef"
              class="preview-scale-inner"
              :style="{ transform: `scale(${previewScale})` }"
            >
              <ContractPreviewSheet :sheet="liveSheetData" />
            </div>
          </div>
        </div>
      </aside>
    </div>

    <SkuPickerDialog
      v-model="skuPickerOpen"
      :catalog="skuCatalog"
      mode="multiple"
      :existing-sku-ids="existingSkuIds"
      @confirm="onSkuPicked"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { contractApi, type ContractItemPayload } from "@/api/contract";
import { orderApi } from "@/api/order";
import { partnerApi } from "@/api/partner";
import { productApi } from "@/api/product";
import { purchaseApi } from "@/api/purchase";
import AddressInput from "@/components/AddressInput.vue";
import ContractPreviewSheet, {
  type ContractSheetData,
} from "@/components/ContractPreviewSheet.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import SkuPickerDialog from "@/components/SkuPickerDialog.vue";
import {
  CONTRACT_DIRECTION_MAP,
  CONTRACT_FREIGHT_PAYER_MAP,
  CONTRACT_SETTLEMENT_TYPE_MAP,
  CONTRACT_TAX_MODE_MAP,
} from "@/constants/enums";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  CompanyContact,
  ContractClause,
  ContractDirection,
  ContractFreightPayer,
  ContractPartySnapshot,
  ContractSettlementType,
  ContractStatus,
  ContractTaxMode,
  ContractTemplate,
  ContractType,
  Customer,
  CustomerCreditSummary,
  LegalEntity,
  SkuCostItem,
  Supplier,
} from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  buildSkuQualityStandard,
  buildSkuSpecText,
  clausesDifferFromTemplate,
  computeDraftTotals,
  evaluateDraftApprovalReasons,
  rethrowUnexpectedError,
  taxRateForMode,
  todayIsoDate,
} from "@/utils/contract";
import { formatMoney } from "@/utils/format";

interface DraftItemRow {
  sku_id: number | null;
  sku_code: string;
  product_name: string;
  spec_text: string;
  package_size: string;
  unit: string;
  quantity: number;
  unit_price: number;
  quality_standard: string;
  item_remark: string;
}

const A4_WIDTH_PX = 794;

const route = useRoute();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();

const initializing = ref(false);
const savingDraft = ref(false);
const savingAndSubmit = ref(false);
const editingId = ref<number | null>(null);
const editingContractNo = ref("");
const editingStatus = ref<ContractStatus>("DRAFT");
const sourceDocNotice = ref("");
const partyCollapse = ref<string[]>([]);

const templates = ref<ContractTemplate[]>([]);
const skuCatalog = ref<SkuCostItem[]>([]);
const counterpartyContacts = ref<CompanyContact[]>([]);
const selectedCustomerCredit = ref<CustomerCreditSummary | null>(null);
const skuPickerOpen = ref(false);

const stackedMedia =
  typeof window !== "undefined" ? window.matchMedia("(max-width: 1099px)") : null;
const isStackedLayout = ref(stackedMedia?.matches ?? false);
const narrowPane = ref<"form" | "preview">("form");
const previewHostRef = ref<HTMLElement | null>(null);
const sheetMeasureRef = ref<HTMLElement | null>(null);
const previewScale = ref(0.75);
const sheetHeightPx = ref(1123);

let hostResizeObserver: ResizeObserver | null = null;
let sheetResizeObserver: ResizeObserver | null = null;

function emptyParty(): ContractPartySnapshot {
  return {
    name: "",
    credit_code: "",
    legal_person: "",
    contact_person: "",
    phone: "",
    address: "",
    bank_name: "",
    bank_account: "",
    bank_cnaps: "",
    taxpayer_type: "",
  };
}

const partyA = reactive<ContractPartySnapshot>(emptyParty());
const partyB = reactive<ContractPartySnapshot>(emptyParty());

const form = reactive<{
  direction: ContractDirection;
  contract_type: ContractType;
  template_id: number | undefined;
  title: string;
  customer_id: number | undefined;
  supplier_id: number | undefined;
  contact_id: number | undefined;
  shop_id: number | undefined;
  entity_id: number | undefined;
  employee_id: number | undefined;
  source_order_id: number | null;
  source_purchase_id: number | null;
  sign_date: string;
  valid_until: string;
  sign_place: string;
  tax_mode: ContractTaxMode;
  tax_rate: number;
  settlement_type: ContractSettlementType;
  deposit_ratio: number | undefined;
  monthly_due_day: number | undefined;
  freight_payer: ContractFreightPayer;
  delivery_days: number;
  delivery_address: string;
  delivery_contact: string;
  delivery_phone: string;
  clauses: ContractClause[];
  items: DraftItemRow[];
  remark: string;
}>({
  direction: authStore.canWriteSalesContracts ? "SALES" : "PURCHASE",
  contract_type: "SPOT",
  template_id: undefined,
  title: "",
  customer_id: undefined,
  supplier_id: undefined,
  contact_id: undefined,
  shop_id: undefined,
  entity_id: undefined,
  employee_id: authStore.user?.employee_id ?? undefined,
  source_order_id: null,
  source_purchase_id: null,
  sign_date: todayIsoDate(),
  valid_until: "",
  sign_place: "",
  tax_mode: "TAX_INCLUDED_13",
  tax_rate: 13,
  settlement_type: "PREPAID",
  deposit_ratio: 30,
  monthly_due_day: 15,
  freight_payer: "SELLER",
  delivery_days: 3,
  delivery_address: "",
  delivery_contact: "",
  delivery_phone: "",
  clauses: [],
  items: [],
  remark: "",
});

const directionLocked = computed(() =>
  Boolean(
    editingId.value ||
      form.source_order_id ||
      form.source_purchase_id ||
      !(authStore.canWriteSalesContracts && authStore.canWritePurchaseContracts),
  ),
);

const pageHeading = computed(() => {
  if (editingId.value) {
    return form.direction === "SALES" ? "编辑销售合同草稿" : "编辑采购合同草稿";
  }
  return form.direction === "SALES" ? "在线制作销售合同" : "在线制作采购合同";
});

const availableTemplates = computed(() =>
  templates.value.filter((t) => t.direction === form.direction && t.status === 1),
);

const selectedTemplate = computed(() =>
  availableTemplates.value.find((t) => t.id === form.template_id) || null,
);

const draftTotals = computed(() => computeDraftTotals(form.items));

const isClausesModified = computed(() => {
  if (!selectedTemplate.value) return form.clauses.length > 0;
  return clausesDifferFromTemplate(form.clauses, selectedTemplate.value.clauses);
});

const approvalReasons = computed(() =>
  evaluateDraftApprovalReasons({
    direction: form.direction,
    settlementType: form.settlement_type,
    totalAmount: draftTotals.value.totalAmount,
    clausesModified: isClausesModified.value,
    customerCreditLimit:
      selectedCustomerCredit.value?.credit_limit !== undefined
        ? Number(selectedCustomerCredit.value.credit_limit)
        : null,
    customerUnpaid:
      selectedCustomerCredit.value?.unpaid_amount !== undefined
        ? Number(selectedCustomerCredit.value.unpaid_amount)
        : null,
  }),
);

const existingSkuIds = computed(() =>
  form.items.map((it) => it.sku_id).filter((id): id is number => Boolean(id)),
);

const liveSheetData = computed<ContractSheetData>(() => ({
  contract_no: editingContractNo.value || "",
  direction: form.direction,
  contract_type: form.contract_type,
  title: form.title,
  status: editingStatus.value,
  sign_date: form.sign_date || null,
  valid_until: form.valid_until || null,
  sign_place: form.sign_place,
  tax_mode: form.tax_mode,
  tax_rate: form.tax_rate,
  settlement_type: form.settlement_type,
  deposit_ratio: form.settlement_type === "DEPOSIT_BALANCE" ? form.deposit_ratio : null,
  monthly_due_day: form.settlement_type === "MONTHLY" ? form.monthly_due_day : null,
  freight_payer: form.freight_payer,
  delivery_days: form.delivery_days,
  delivery_address: form.delivery_address,
  delivery_contact: form.delivery_contact,
  delivery_phone: form.delivery_phone,
  total_qty: draftTotals.value.totalQty,
  total_amount: draftTotals.value.totalAmount,
  total_amount_cn: draftTotals.value.totalAmountCn,
  party_a: { ...partyA },
  party_b: { ...partyB },
  clauses: form.clauses,
  items: form.items.map((it, idx) => ({
    product_name: it.product_name,
    sku_code: it.sku_code,
    spec_text: it.spec_text,
    package_size: it.package_size,
    unit: it.unit || "kg",
    quantity: String(it.quantity),
    unit_price: String(it.unit_price),
    line_amount: (draftTotals.value.lineAmounts[idx] || 0).toFixed(2),
    quality_standard: it.quality_standard,
    item_remark: it.item_remark,
  })),
  remark: form.remark,
}));

function assignParty(target: ContractPartySnapshot, src: Partial<ContractPartySnapshot>) {
  target.name = src.name || "";
  target.credit_code = src.credit_code || "";
  target.legal_person = src.legal_person || "";
  target.contact_person = src.contact_person || "";
  target.phone = src.phone || "";
  target.address = src.address || "";
  target.bank_name = src.bank_name || "";
  target.bank_account = src.bank_account || "";
  target.bank_cnaps = src.bank_cnaps || "";
  target.taxpayer_type = src.taxpayer_type || "";
}

function entityToSnapshot(ent?: LegalEntity | null): ContractPartySnapshot {
  if (!ent) return emptyParty();
  return {
    name: ent.entity_name || "",
    credit_code: ent.tax_no || "",
    legal_person: ent.legal_person || "",
    contact_person: ent.contact_person || "",
    phone: ent.contact_phone || "",
    address: ent.address || "",
    bank_name: ent.bank_name || "",
    bank_account: ent.bank_account || "",
    bank_cnaps: ent.bank_cnaps || "",
    taxpayer_type: ent.taxpayer_type || "",
  };
}

function customerToSnapshot(cust: Customer, ct?: CompanyContact | null): ContractPartySnapshot {
  return {
    name: (cust.license_name || "").trim() || cust.customer_name || "",
    credit_code: cust.credit_code || "",
    legal_person: "",
    contact_person: ct?.contact_name || cust.contact_person || "",
    phone: ct?.contact_phone || cust.phone || "",
    address: "",
    bank_name: "",
    bank_account: "",
    bank_cnaps: "",
    taxpayer_type: "",
  };
}

function supplierToSnapshot(sup: Supplier, ct?: CompanyContact | null): ContractPartySnapshot {
  return {
    name: sup.supplier_name || "",
    credit_code: sup.credit_code || "",
    legal_person: "",
    contact_person: ct?.contact_name || sup.contact_person || "",
    phone: ct?.contact_phone || sup.contact_phone || "",
    address: sup.address || "",
    bank_name: sup.bank_name || "",
    bank_account: sup.bank_account || "",
    bank_cnaps: sup.bank_cnaps || "",
    taxpayer_type: String(sup.taxpayer_type || ""),
  };
}

function applyTemplateObject(tpl: ContractTemplate) {
  form.template_id = tpl.id;
  form.title = tpl.title_text;
  form.tax_mode = tpl.default_tax_mode;
  form.tax_rate = taxRateForMode(tpl.default_tax_mode);
  form.clauses = tpl.clauses.map((c) => ({ title: c.title, body: c.body }));
}

function pickDefaultTemplate(dir: ContractDirection, ctType: ContractType): ContractTemplate | null {
  const candidates = templates.value.filter((t) => t.direction === dir && t.status === 1);
  return (
    candidates.find((t) => t.contract_type === ctType && t.is_default === 1) ||
    candidates.find((t) => t.contract_type === ctType) ||
    candidates.find((t) => t.is_default === 1) ||
    candidates[0] ||
    null
  );
}

async function onTemplateSelect(tplId?: number) {
  if (!tplId) return;
  const tpl = availableTemplates.value.find((t) => t.id === tplId);
  if (!tpl) return;
  if (
    form.clauses.length > 0 &&
    isClausesModified.value &&
    !(await confirmAction("切换模板将覆盖当前合同标题和条款正文，是否继续？", "切换合同模板"))
  ) {
    return;
  }
  applyTemplateObject(tpl);
}

function onContractTypeChange() {
  if (form.contract_type === "MONTHLY" && form.settlement_type !== "MONTHLY") {
    form.settlement_type = "MONTHLY";
  } else if (form.contract_type === "SPOT" && form.settlement_type === "MONTHLY") {
    form.settlement_type = "PREPAID";
  }
  if (!editingId.value) {
    const matched = pickDefaultTemplate(form.direction, form.contract_type);
    if (matched && (!isClausesModified.value || !form.clauses.length)) {
      applyTemplateObject(matched);
    }
  }
}

function onDirectionChange() {
  form.customer_id = undefined;
  form.supplier_id = undefined;
  form.contact_id = undefined;
  counterpartyContacts.value = [];
  selectedCustomerCredit.value = null;
  assignParty(partyA, emptyParty());
  assignParty(partyB, emptyParty());
  onEntityChange();
  const matched = pickDefaultTemplate(form.direction, form.contract_type);
  if (matched) applyTemplateObject(matched);
}

function onEntityChange() {
  const ent = appStore.entityMap.get(form.entity_id || -1) || appStore.activeEntities[0] || null;
  if (!ent) return;
  form.entity_id = ent.id;
  const snap = entityToSnapshot(ent);
  if (form.direction === "SALES") {
    assignParty(partyB, snap);
  } else {
    assignParty(partyA, snap);
  }
}

function onShopChange() {
  const shop = appStore.shopMap.get(form.shop_id || -1);
  if (shop?.entity_id && shop.entity_id !== form.entity_id) {
    form.entity_id = shop.entity_id;
    onEntityChange();
  }
}

async function onCustomerChange(cust: Customer | null) {
  counterpartyContacts.value = [];
  form.contact_id = undefined;
  selectedCustomerCredit.value = null;
  if (!cust) {
    assignParty(partyA, emptyParty());
    return;
  }
  if (cust.owner_shop_id && appStore.writableShops.some((s) => s.id === cust.owner_shop_id)) {
    form.shop_id = cust.owner_shop_id;
    onShopChange();
  }
  if (cust.settlement_type === "MONTHLY") {
    form.settlement_type = "MONTHLY";
    form.monthly_due_day = cust.monthly_due_day || 15;
    if (form.contract_type === "SPOT") {
      form.contract_type = "MONTHLY";
      const monthlyTpl = pickDefaultTemplate("SALES", "MONTHLY");
      if (monthlyTpl && !isClausesModified.value) applyTemplateObject(monthlyTpl);
    }
  }
  const [contacts, credit] = await Promise.all([
    partnerApi.listCustomerContacts(cust.id, { silent: true }).catch(() => [] as CompanyContact[]),
    partnerApi.getCreditSummary(cust.id, { silent: true }).catch(() => null),
  ]);
  counterpartyContacts.value = contacts;
  selectedCustomerCredit.value = credit;
  const defaultCt = contacts.find((c) => c.is_default === 1) || contacts[0] || null;
  form.contact_id = defaultCt?.id;
  assignParty(partyA, customerToSnapshot(cust, defaultCt));
  if (!form.delivery_contact) {
    form.delivery_contact = defaultCt?.contact_name || cust.contact_person || "";
  }
  if (!form.delivery_phone) {
    form.delivery_phone = defaultCt?.contact_phone || cust.phone || "";
  }
}

async function onSupplierChange(supId?: number) {
  counterpartyContacts.value = [];
  form.contact_id = undefined;
  if (!supId) {
    assignParty(partyB, emptyParty());
    return;
  }
  const sup = appStore.supplierMap.get(supId);
  const contacts = await partnerApi
    .listSupplierContacts(supId, { silent: true })
    .catch(() => [] as CompanyContact[]);
  counterpartyContacts.value = contacts;
  const defaultCt = contacts.find((c) => c.is_default === 1) || contacts[0] || null;
  form.contact_id = defaultCt?.id;
  if (sup) {
    assignParty(partyB, supplierToSnapshot(sup, defaultCt));
  }
}

function onContactChange(ctId?: number) {
  const ct = counterpartyContacts.value.find((c) => c.id === ctId);
  if (!ct) return;
  const target = form.direction === "SALES" ? partyA : partyB;
  target.contact_person = ct.contact_name;
  target.phone = ct.contact_phone;
}

function onTaxModeChange() {
  form.tax_rate = taxRateForMode(form.tax_mode);
}

function onSkuPicked(picked: SkuCostItem[]) {
  for (const sku of picked) {
    form.items.push({
      sku_id: sku.sku_id,
      sku_code: sku.sku_code || "",
      product_name: sku.product_name || sku.sku_code || "",
      spec_text: buildSkuSpecText(sku),
      package_size: sku.package_size || "",
      unit: sku.base_unit || "kg",
      quantity: 1,
      unit_price: Number(sku.cost_price || 0),
      quality_standard: buildSkuQualityStandard(sku),
      item_remark: "",
    });
  }
}

function addCustomItem() {
  form.items.push({
    sku_id: null,
    sku_code: "",
    product_name: "",
    spec_text: "",
    package_size: "",
    unit: "kg",
    quantity: 1,
    unit_price: 0,
    quality_standard: "符合出厂COA检验标准",
    item_remark: "",
  });
}

function addClause() {
  form.clauses.push({
    title: `第 ${form.clauses.length + 1} 条`,
    body: "",
  });
}

function moveClause(idx: number, delta: number) {
  const target = idx + delta;
  if (target < 0 || target >= form.clauses.length) return;
  const next = [...form.clauses];
  const [row] = next.splice(idx, 1);
  next.splice(target, 0, row);
  form.clauses = next;
}

function restoreTemplateClauses() {
  if (!selectedTemplate.value) return;
  form.clauses = selectedTemplate.value.clauses.map((c) => ({
    title: c.title,
    body: c.body,
  }));
}

function validateBeforeSave(): ContractItemPayload[] | null {
  if (!form.title.trim()) {
    ElMessage.warning("请填写合同正文标题");
    return null;
  }
  if (form.direction === "SALES" && !form.customer_id && !form.source_order_id) {
    ElMessage.warning("销售合同必须选择签约客户");
    return null;
  }
  if (form.direction === "PURCHASE" && !form.supplier_id && !form.source_purchase_id) {
    ElMessage.warning("采购合同必须选择供应商");
    return null;
  }
  if (form.sign_date && form.valid_until && form.valid_until < form.sign_date) {
    ElMessage.warning("合同有效期截止日不能早于签约日期");
    return null;
  }
  if (form.contract_type !== "FRAMEWORK" && form.items.length === 0) {
    ElMessage.warning("现货或月结合同至少需要一条商品标的明细");
    return null;
  }
  const itemsPayload: ContractItemPayload[] = [];
  for (let i = 0; i < form.items.length; i += 1) {
    const it = form.items[i];
    if (!it.sku_id && !it.product_name.trim()) {
      ElMessage.warning(`第 ${i + 1} 行标的明细缺少品名`);
      return null;
    }
    if (!it.quantity || Number(it.quantity) <= 0) {
      ElMessage.warning(`第 ${i + 1} 行数量必须大于 0`);
      return null;
    }
    itemsPayload.push({
      sku_id: it.sku_id,
      product_name: it.product_name.trim(),
      spec_text: it.spec_text.trim(),
      package_size: it.package_size.trim(),
      unit: (it.unit || "kg").trim(),
      quantity: it.quantity,
      unit_price: it.unit_price ?? 0,
      quality_standard: it.quality_standard.trim(),
      item_remark: it.item_remark.trim(),
    });
  }
  return itemsPayload;
}

async function saveContract(andSubmit: boolean) {
  const itemsPayload = validateBeforeSave();
  if (!itemsPayload) return;

  const cleanClauses = form.clauses
    .map((c) => ({ title: c.title.trim(), body: c.body.trim() }))
    .filter((c) => c.title && c.body);

  if (andSubmit) {
    savingAndSubmit.value = true;
  } else {
    savingDraft.value = true;
  }

  try {
    const sharedFields = {
      contract_type: form.contract_type,
      title: form.title.trim(),
      template_id: form.template_id ?? null,
      contact_id: form.contact_id ?? null,
      shop_id: form.direction === "SALES" ? (form.shop_id ?? null) : null,
      entity_id: form.entity_id ?? null,
      employee_id: form.employee_id ?? null,
      sign_date: form.sign_date || null,
      valid_until: form.valid_until || null,
      sign_place: form.sign_place.trim(),
      tax_mode: form.tax_mode,
      tax_rate: form.tax_mode === "TAX_EXCLUDED" ? 0 : form.tax_rate,
      settlement_type: form.settlement_type,
      deposit_ratio:
        form.settlement_type === "DEPOSIT_BALANCE" ? (form.deposit_ratio ?? null) : null,
      monthly_due_day:
        form.settlement_type === "MONTHLY" ? (form.monthly_due_day ?? 15) : null,
      freight_payer: form.freight_payer,
      delivery_days: form.delivery_days,
      delivery_address: form.delivery_address.trim(),
      delivery_contact: form.delivery_contact.trim(),
      delivery_phone: form.delivery_phone.trim(),
      party_a_override: { ...partyA },
      party_b_override: { ...partyB },
      clauses: cleanClauses,
      items: itemsPayload,
      remark: form.remark.trim(),
    };

    let saved = editingId.value
      ? await contractApi.update(editingId.value, sharedFields)
      : await contractApi.create({
          direction: form.direction,
          customer_id: form.direction === "SALES" ? (form.customer_id ?? null) : null,
          supplier_id: form.direction === "PURCHASE" ? (form.supplier_id ?? null) : null,
          source_order_id: form.direction === "SALES" ? form.source_order_id : null,
          source_purchase_id: form.direction === "PURCHASE" ? form.source_purchase_id : null,
          ...sharedFields,
        });

    editingId.value = saved.id;
    editingContractNo.value = saved.contract_no;
    editingStatus.value = saved.status;

    if (andSubmit) {
      saved = await contractApi.submit(saved.id);
      ElMessage.success(
        saved.status === "PENDING_REVIEW"
          ? `合同 ${saved.contract_no} 已提交审核，待主管复核`
          : `合同 ${saved.contract_no} 已自动定稿生效`,
      );
      router.push({ path: "/contracts", query: { contract_id: String(saved.id), direction: saved.direction } });
    } else {
      ElMessage.success(`合同草稿 ${saved.contract_no} 已保存`);
      if (!route.params.id) {
        router.replace(`/contracts/editor/${saved.id}`);
      }
    }
  } catch (err) {
    rethrowUnexpectedError(err);
  } finally {
    savingDraft.value = false;
    savingAndSubmit.value = false;
  }
}

function goBack() {
  router.push({ path: "/contracts", query: { direction: form.direction } });
}

function goPrint() {
  if (!editingId.value) return;
  router.push(`/contracts/${editingId.value}/print`);
}

function updatePreviewScale() {
  const host = previewHostRef.value;
  if (!host || host.clientWidth <= 0) return;
  const available = Math.max(host.clientWidth - 28, 280);
  previewScale.value = Math.min(1, available / A4_WIDTH_PX);
  if (sheetMeasureRef.value && sheetMeasureRef.value.offsetHeight > 200) {
    sheetHeightPx.value = sheetMeasureRef.value.offsetHeight;
  }
}

function onStackedMediaChange(ev: MediaQueryListEvent) {
  isStackedLayout.value = ev.matches;
  nextTick(updatePreviewScale);
}

watch(narrowPane, (val) => {
  if (val === "preview") {
    nextTick(updatePreviewScale);
  }
});

async function initEditor() {
  initializing.value = true;
  try {
    await appStore.loadBaseOptions();
    const [tplList, skus] = await Promise.all([
      contractApi.listTemplates({ status: 1 }, { silent: true }).catch(() => [] as ContractTemplate[]),
      productApi.listSkuCostCatalog({ limit: 500 }, { silent: true }).catch(() => appStore.skus),
    ]);
    templates.value = tplList;
    skuCatalog.value = skus;
    const skuLookup = new Map(skus.map((s) => [s.sku_id, s]));

    const rawId = Number(route.params.id);
    if (Number.isFinite(rawId) && rawId > 0) {
      const detail = await contractApi.get(rawId);
      if (detail.status !== "DRAFT") {
        ElMessage.warning("仅草稿状态的合同支持在线编辑，已跳转至详情查看");
        router.replace({ path: "/contracts", query: { contract_id: String(detail.id) } });
        return;
      }
      editingId.value = detail.id;
      editingContractNo.value = detail.contract_no;
      editingStatus.value = detail.status;
      form.direction = detail.direction;
      form.contract_type = detail.contract_type;
      form.template_id = detail.template_id ?? undefined;
      form.title = detail.title;
      form.customer_id = detail.customer_id ?? undefined;
      form.supplier_id = detail.supplier_id ?? undefined;
      form.contact_id = detail.contact_id ?? undefined;
      form.shop_id = detail.shop_id ?? undefined;
      form.entity_id = detail.entity_id ?? undefined;
      form.employee_id = detail.employee_id ?? undefined;
      form.source_order_id = detail.source_order_id;
      form.source_purchase_id = detail.source_purchase_id;
      form.sign_date = detail.sign_date || todayIsoDate();
      form.valid_until = detail.valid_until || "";
      form.sign_place = detail.sign_place || "";
      form.tax_mode = detail.tax_mode;
      form.tax_rate = Number(detail.tax_rate || 0);
      form.settlement_type = detail.settlement_type;
      form.deposit_ratio = detail.deposit_ratio ? Number(detail.deposit_ratio) : 30;
      form.monthly_due_day = detail.monthly_due_day ?? 15;
      form.freight_payer = detail.freight_payer;
      form.delivery_days = detail.delivery_days ?? 3;
      form.delivery_address = detail.delivery_address || "";
      form.delivery_contact = detail.delivery_contact || "";
      form.delivery_phone = detail.delivery_phone || "";
      form.clauses = (detail.clauses || []).map((c) => ({ title: c.title, body: c.body }));
      form.items = (detail.items || []).map((it) => ({
        sku_id: it.sku_id,
        sku_code: it.sku_code || "",
        product_name: it.product_name,
        spec_text: it.spec_text || "",
        package_size: it.package_size || "",
        unit: it.unit || "kg",
        quantity: Number(it.quantity),
        unit_price: Number(it.unit_price),
        quality_standard: it.quality_standard || "",
        item_remark: it.item_remark || "",
      }));
      form.remark = detail.remark || "";
      assignParty(partyA, detail.party_a || emptyParty());
      assignParty(partyB, detail.party_b || emptyParty());

      if (detail.direction === "SALES" && detail.customer_id) {
        const [cts, credit] = await Promise.all([
          partnerApi.listCustomerContacts(detail.customer_id, { silent: true }).catch(() => []),
          partnerApi.getCreditSummary(detail.customer_id, { silent: true }).catch(() => null),
        ]);
        counterpartyContacts.value = cts;
        selectedCustomerCredit.value = credit;
      } else if (detail.direction === "PURCHASE" && detail.supplier_id) {
        counterpartyContacts.value = await partnerApi
          .listSupplierContacts(detail.supplier_id, { silent: true })
          .catch(() => []);
      }
      return;
    }

    const qDir = typeof route.query.direction === "string" ? route.query.direction.toUpperCase() : "";
    const qSourceOrderId = Number(route.query.source_order_id);
    const qSourcePurchaseId = Number(route.query.source_purchase_id);
    const qCustomerId = Number(route.query.customer_id);
    const qSupplierId = Number(route.query.supplier_id);

    if (qSourcePurchaseId > 0 || qDir === "PURCHASE") {
      form.direction = authStore.canWritePurchaseContracts ? "PURCHASE" : "SALES";
    } else if (qSourceOrderId > 0 || qDir === "SALES") {
      form.direction = authStore.canWriteSalesContracts ? "SALES" : "PURCHASE";
    }

    const defaultShop = appStore.writableShops[0];
    if (form.direction === "SALES" && defaultShop) {
      form.shop_id = defaultShop.id;
      form.entity_id = defaultShop.entity_id || appStore.activeEntities[0]?.id;
    } else {
      form.entity_id = appStore.activeEntities[0]?.id;
    }
    onEntityChange();

    const defaultTpl = pickDefaultTemplate(form.direction, form.contract_type);
    if (defaultTpl) applyTemplateObject(defaultTpl);

    if (form.direction === "SALES" && Number.isFinite(qSourceOrderId) && qSourceOrderId > 0) {
      const ord = await orderApi.get(qSourceOrderId);
      form.source_order_id = ord.id;
      sourceDocNotice.value = `已从销售订单 ${ord.order_no} 自动带入客户、收货信息及商品明细，保存后将双向关联该订单。`;
      if (ord.shop_id) {
        form.shop_id = ord.shop_id;
        onShopChange();
      }
      form.delivery_contact = ord.consignee || "";
      form.delivery_phone = ord.consignee_phone || "";
      form.delivery_address = ord.consignee_address || "";
      if (ord.settlement_type === "MONTHLY") {
        form.settlement_type = "MONTHLY";
        form.contract_type = "MONTHLY";
        const mTpl = pickDefaultTemplate("SALES", "MONTHLY");
        if (mTpl) applyTemplateObject(mTpl);
      }
      if (ord.customer_id) {
        form.customer_id = ord.customer_id;
        const cust = await partnerApi.getCustomer(ord.customer_id, { silent: true }).catch(() => null);
        if (cust) await onCustomerChange(cust);
      }
      form.items = (ord.items || []).map((oi) => {
        const sku = skuLookup.get(oi.sku_id);
        return {
          sku_id: oi.sku_id,
          sku_code: oi.sku_code || sku?.sku_code || "",
          product_name: oi.product_name || sku?.product_name || `SKU #${oi.sku_id}`,
          spec_text: sku ? buildSkuSpecText(sku) : "",
          package_size: oi.package_size || sku?.package_size || "",
          unit: oi.unit || oi.base_unit || sku?.base_unit || "kg",
          quantity: Number(oi.quantity),
          unit_price: Number(oi.unit_price),
          quality_standard: sku ? buildSkuQualityStandard(sku) : "符合出厂COA检验标准",
          item_remark: oi.line_reason || "",
        };
      });
      return;
    }

    if (form.direction === "PURCHASE" && Number.isFinite(qSourcePurchaseId) && qSourcePurchaseId > 0) {
      const po = await purchaseApi.get(qSourcePurchaseId);
      form.source_purchase_id = po.id;
      sourceDocNotice.value = `已从采购单 ${po.purchase_no} 自动带入供应商、目标仓地址及采购商品明细，保存后将双向关联该采购单。`;
      form.supplier_id = po.supplier_id;
      await onSupplierChange(po.supplier_id);
      const wh = appStore.warehouseMap.get(po.warehouse_id);
      if (wh) {
        form.delivery_address = wh.address || wh.warehouse_name;
        form.delivery_contact = wh.contact || "";
        form.delivery_phone = wh.phone || "";
      }
      form.items = (po.items || []).map((pi) => {
        const sku = skuLookup.get(pi.sku_id);
        return {
          sku_id: pi.sku_id,
          sku_code: pi.sku_code || sku?.sku_code || "",
          product_name: pi.product_name || sku?.product_name || `SKU #${pi.sku_id}`,
          spec_text: sku ? buildSkuSpecText(sku) : "",
          package_size: pi.package_size || sku?.package_size || "",
          unit: pi.base_unit || sku?.base_unit || "kg",
          quantity: Number(pi.quantity),
          unit_price: Number(pi.unit_price),
          quality_standard: sku ? buildSkuQualityStandard(sku) : "符合出厂COA检验标准",
          item_remark: pi.remark || "",
        };
      });
      return;
    }

    if (form.direction === "SALES" && Number.isFinite(qCustomerId) && qCustomerId > 0) {
      form.customer_id = qCustomerId;
      const cust = await partnerApi.getCustomer(qCustomerId, { silent: true }).catch(() => null);
      if (cust) await onCustomerChange(cust);
    }

    if (form.direction === "PURCHASE" && Number.isFinite(qSupplierId) && qSupplierId > 0) {
      form.supplier_id = qSupplierId;
      await onSupplierChange(qSupplierId);
    }
  } finally {
    initializing.value = false;
    await nextTick();
    updatePreviewScale();
  }
}

onMounted(() => {
  stackedMedia?.addEventListener("change", onStackedMediaChange);
  if (typeof ResizeObserver !== "undefined") {
    hostResizeObserver = new ResizeObserver(() => updatePreviewScale());
    if (previewHostRef.value) hostResizeObserver.observe(previewHostRef.value);

    sheetResizeObserver = new ResizeObserver((entries) => {
      const h = entries[0]?.contentRect?.height;
      if (h && h > 200) sheetHeightPx.value = h;
    });
    if (sheetMeasureRef.value) sheetResizeObserver.observe(sheetMeasureRef.value);
  }
  initEditor();
});

onUnmounted(() => {
  stackedMedia?.removeEventListener("change", onStackedMediaChange);
  hostResizeObserver?.disconnect();
  sheetResizeObserver?.disconnect();
});
</script>

<style scoped>
.contract-editor-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.editor-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 12px 16px;
  border-radius: var(--xc-card-radius);
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
}

.topbar-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 12px;
  min-width: 0;
  flex: 1 1 320px;
}

.topbar-title-block {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  flex: 1 1 200px;
}

.topbar-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.topbar-heading {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: var(--xc-text);
  line-height: 1.3;
}

.topbar-no {
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.topbar-approval-hint :deep(.el-tag) {
  max-width: 100%;
  height: auto;
  padding-block: 3px;
  white-space: normal;
  line-height: 1.4;
}

.topbar-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.topbar-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.mobile-mode-switcher {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px;
  padding: 4px;
  border-radius: 10px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
}

.mode-switch-btn {
  appearance: none;
  border: none;
  border-radius: 7px;
  padding: 8px 12px;
  font-size: 13px;
  font-weight: 500;
  color: var(--xc-text-secondary);
  background: transparent;
  cursor: pointer;
  transition: background-color 140ms var(--xc-ease), color 140ms var(--xc-ease);
}

.mode-switch-btn:hover {
  color: var(--xc-text);
}

.mode-switch-btn.is-active {
  background: var(--xc-primary);
  color: #ffffff;
  font-weight: 600;
}

.editor-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
  gap: 16px;
  align-items: start;
}

.editor-workspace.is-stacked {
  grid-template-columns: minmax(0, 1fr);
}

.editor-form-pane {
  min-width: 0;
}

.editor-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.form-section {
  padding: 16px 18px;
  border-radius: var(--xc-card-radius);
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
}

.section-heading {
  margin: 0 0 12px;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--xc-text);
}

.section-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.section-head-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.section-head-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.clause-section-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.party-collapse {
  margin-top: 4px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  overflow: hidden;
}

.party-collapse :deep(.el-collapse-item__header) {
  padding-inline: 12px;
  font-size: 13px;
  font-weight: 500;
  background: var(--xc-surface-muted);
}

.party-collapse :deep(.el-collapse-item__content) {
  padding: 12px 12px 2px;
}

.items-empty-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 24px 12px;
  border-radius: 8px;
  border: 1px dashed var(--xc-border);
  background: var(--xc-surface-muted);
  font-size: 12.5px;
  color: var(--xc-text-muted);
}

.items-card-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.item-editor-card {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}

.item-editor-card :deep(.el-form-item) {
  margin-bottom: 8px;
}

.item-editor-card :deep(.el-form-item__label) {
  font-size: 12px;
  margin-bottom: 3px;
  line-height: 1.3;
}

.item-card-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--xc-border);
}

.item-index-badge {
  font-size: 12px;
  font-weight: 700;
  color: var(--xc-primary);
}

.item-subtotal {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--xc-text-secondary);
}

.item-subtotal strong {
  color: var(--xc-text);
}

.items-total-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--xc-surface-muted);
  border: 1px solid var(--xc-border);
  font-size: 13px;
}

.total-amount-group {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px 14px;
}

.total-money {
  font-size: 16px;
  color: var(--xc-primary);
}

.total-cn {
  font-size: 12px;
  color: var(--xc-text-secondary);
}

.clauses-editor-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.clause-editor-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}

.clause-editor-head {
  display: flex;
  align-items: center;
  gap: 4px;
}

.clause-editor-head :deep(.el-button + .el-button) {
  margin-left: 0;
}

.editor-preview-pane {
  position: sticky;
  top: 78px;
  min-width: 0;
  border-radius: var(--xc-card-radius);
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  box-shadow: var(--xc-card-shadow);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - 168px);
}

.editor-workspace.is-stacked .editor-preview-pane {
  position: static;
  max-height: none;
}

.preview-pane-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  border-bottom: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}

.preview-pane-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}

.preview-scale-badge {
  font-size: 11.5px;
  color: var(--xc-text-muted);
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
}

.preview-scroll-stage {
  flex: 1;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 14px;
  background: var(--xc-surface-muted);
}

.preview-scale-box {
  margin: 0 auto;
  overflow: hidden;
}

.preview-scale-inner {
  width: 794px;
  transform-origin: top left;
}

@media (max-width: 640px) {
  .editor-topbar {
    position: static;
    flex-direction: column;
    align-items: stretch;
    padding: 12px;
  }

  .topbar-left {
    flex: 0 0 auto;
    width: 100%;
  }

  .topbar-actions {
    width: 100%;
    justify-content: flex-end;
  }

  .form-section {
    padding: 14px 12px;
  }
}
</style>
