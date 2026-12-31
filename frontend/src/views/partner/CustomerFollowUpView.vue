<template>
  <div class="followup-page">
    <div class="page-card overview-shell">
      <div class="page-toolbar overview-toolbar">
        <div class="page-toolbar-left">
          <el-radio-group v-model="datePreset" size="small" @change="onPresetChange">
            <el-radio-button value="TODAY">今日</el-radio-button>
            <el-radio-button value="LAST_7D">近 7 天</el-radio-button>
            <el-radio-button value="THIS_MONTH">本月</el-radio-button>
            <el-radio-button value="CUSTOM">自定义</el-radio-button>
          </el-radio-group>
          <el-date-picker
            v-if="datePreset === 'CUSTOM'"
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            size="small"
            class="custom-range-picker"
            @change="onCustomDateChange"
          />
          <el-select
            v-if="canViewAll"
            v-model="shopFilter"
            placeholder="全部店铺"
            clearable
            :value-on-clear="undefined"
            filterable
            size="small"
            class="shop-filter-select"
            @change="onShopFilterChange"
          >
            <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
          </el-select>
          <el-button size="small" @click="reloadAll">刷新</el-button>
        </div>
        <div class="page-toolbar-actions">
          <el-button size="small" :loading="exporting" @click="exportFollowUps">
            导出跟进 Excel
          </el-button>
          <el-button v-perm="'customer:write'" type="primary" size="small" icon="Plus" @click="openQuickPick">
            快速记录跟进
          </el-button>
        </div>
      </div>

      <div class="overview-grid" v-loading="loadingSummary">
        <div
          class="focus-banner"
          :class="{ 'has-urgent': (summary?.overview.overdue_count ?? 0) > 0 }"
        >
          <div class="focus-block is-clickable" @click="selectTaskBucket('OVERDUE')">
            <div class="metric-label">已逾期未跟进</div>
            <div class="metric-value is-danger">{{ summary?.overview.overdue_count ?? 0 }}</div>
            <div class="metric-sub">优先处理 · 切至逾期队列</div>
          </div>
          <div class="focus-divider" aria-hidden="true" />
          <div class="focus-block is-clickable" @click="selectTaskBucket('DUE_TODAY')">
            <div class="metric-label">今日待跟进</div>
            <div class="metric-value is-primary">{{ summary?.overview.due_today_count ?? 0 }}</div>
            <div class="metric-sub">今日计划提醒客户</div>
          </div>
          <div class="focus-divider" aria-hidden="true" />
          <div class="focus-block is-clickable" @click="selectTaskBucket('STALE')">
            <div class="metric-label">超 {{ taskThresholds.stale_warning_days }} 天沉睡</div>
            <div class="metric-value is-warning">{{ summary?.overview.stale_7d_count ?? 0 }}</div>
            <div class="metric-sub">掉保预警 {{ taskCounts.pool_risk }} 位</div>
          </div>
        </div>

        <div class="secondary-metrics">
          <div class="mini-metric">
            <span class="metric-label">区间跟进次数</span>
            <span class="mini-value">{{ summary?.overview.total_follow_ups ?? 0 }}</span>
            <span class="metric-sub">触达 {{ summary?.overview.touched_customers ?? 0 }} 位客户</span>
          </div>
          <div class="mini-metric">
            <span class="metric-label">区间新增客户</span>
            <span class="mini-value">{{ summary?.overview.new_customers_count ?? 0 }}</span>
            <span class="metric-sub">{{ summary?.start_date || "-" }} ~ {{ summary?.end_date || "-" }}</span>
          </div>
          <div class="mini-metric is-clickable" @click="activeTab = 'funnel'">
            <span class="metric-label">活跃商机意向额</span>
            <span class="mini-value is-primary">{{ formatMoney(funnel?.summary.active_pipeline_amount || 0) }}</span>
            <span class="metric-sub">{{ funnel?.summary.active_pipeline_count ?? 0 }} 位推进中客户</span>
          </div>
        </div>
      </div>
    </div>

    <div class="page-card workbench-card">
      <el-tabs v-model="activeTab" class="workbench-tabs" @tab-change="onTabChange">
        <el-tab-pane name="tasks">
          <template #label>
            <span class="tab-label">
              待办跟进队列
              <span v-if="taskCounts.all > 0" class="tab-badge">{{ taskCounts.all }}</span>
            </span>
          </template>

          <div class="bucket-bar">
            <button
              v-for="b in taskBuckets"
              :key="b.value"
              type="button"
              class="bucket-btn"
              :class="{ 'is-active': taskBucket === b.value, 'is-danger': b.danger && b.count > 0 }"
              @click="selectTaskBucket(b.value)"
            >
              <span>{{ b.label }}</span>
              <span class="bucket-count">{{ b.count }}</span>
            </button>
          </div>

          <div class="page-toolbar task-filter-bar">
            <div class="page-toolbar-left">
              <el-input
                v-model="taskKeyword"
                placeholder="客户名称 / 联系人 / 电话 / 关注商品"
                clearable
                size="small"
                class="search-input"
                @keyup.enter="searchTasks"
              />
              <el-select
                v-model="taskStageFilter"
                placeholder="全部跟进阶段"
                clearable
                size="small"
                class="filter-select"
                @change="searchTasks"
              >
                <el-option
                  v-for="(meta, val) in OPEN_STAGE_OPTIONS"
                  :key="val"
                  :label="meta.label"
                  :value="val"
                />
              </el-select>
              <el-select
                v-if="canViewAll"
                v-model="taskEmployeeFilter"
                placeholder="负责员工"
                clearable
                :value-on-clear="undefined"
                filterable
                size="small"
                class="filter-select"
                @change="searchTasks"
              >
                <el-option
                  v-for="e in summary?.employees || []"
                  :key="e.employee_id"
                  :label="e.employee_name"
                  :value="e.employee_id"
                />
              </el-select>
              <el-button size="small" @click="searchTasks">查询</el-button>
              <el-button
                v-if="taskKeyword || taskStageFilter || taskEmployeeFilter !== undefined"
                link
                type="info"
                size="small"
                @click="resetTaskFilters"
              >
                重置
              </el-button>
            </div>
            <div v-if="canViewAll && authStore.hasPerm('customer:write')" class="page-toolbar-actions">
              <el-button
                size="small"
                type="warning"
                plain
                :disabled="selectedTaskIds.length === 0"
                @click="openBatchReleaseDialog"
              >
                批量释放至公海（已选 {{ selectedTaskIds.length }}）
              </el-button>
            </div>
          </div>

          <ConfigurableTable
            table-key="followup.tasks"
            :data="taskRows"
            v-loading="loadingTasks"
            stripe
            size="small"
            empty-text="当前筛选下暂无待处理跟进客户"
            @selection-change="onTaskSelectionChange"
          >
            <el-table-column
              v-if="canViewAll && authStore.hasPerm('customer:write')"
              type="selection"
              width="42"
            />
            <el-table-column label="紧急状态" width="118">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  :type="FOLLOW_URGENCY_MAP[row.urgency || 'NO_FOLLOW']?.type || 'info'"
                  :effect="row.urgency === 'OVERDUE' || row.urgency === 'POOL_RISK' ? 'dark' : 'light'"
                >
                  {{ urgencyLabel(row) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="客户 / 联系人" min-width="190" show-overflow-tooltip>
              <template #default="{ row }">
                <div class="cust-cell">
                  <el-button link type="primary" size="small" @click="openCustomerDrawer(row.id, row.customer_name)">
                    {{ row.customer_name }}
                  </el-button>
                  <div class="cust-sub">
                    {{ row.contact_person || "-" }}
                    <template v-if="row.phone"> · {{ row.phone }}</template>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="当前阶段" width="105">
              <template #default="{ row }">
                <el-tag size="small" :type="FOLLOW_STAGE_MAP[row.follow_stage || 'LEAD']?.type || 'info'">
                  {{ FOLLOW_STAGE_MAP[row.follow_stage || 'LEAD']?.label || '新线索' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="意向金额" width="115" align="right">
              <template #default="{ row }">
                <span class="num-text">{{ row.expected_amount ? formatMoney(row.expected_amount) : "-" }}</span>
              </template>
            </el-table-column>
            <el-table-column label="负责店铺 / 员工" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">
                <span>{{ row.owner_shop_name || "-" }}</span>
                <span v-if="row.owner_employee_name" class="muted-inline"> · {{ row.owner_employee_name }}</span>
              </template>
            </el-table-column>
            <el-table-column label="下次跟进 / 计划" min-width="200">
              <template #default="{ row }">
                <div v-if="row.next_follow_at" :class="{ 'overdue-text': row.is_follow_overdue }" class="num-text">
                  {{ formatDateTime(row.next_follow_at) }}
                </div>
                <div v-if="row.latest_next_plan" class="cust-sub">{{ row.latest_next_plan }}</div>
                <span v-if="!row.next_follow_at && !row.latest_next_plan" class="muted-inline">
                  {{ row.last_follow_at ? `上次 ${formatDateTime(row.last_follow_at)}` : "尚未记录跟进" }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="应收状态" width="115" align="right">
              <template #default="{ row }">
                <el-tag v-if="row.has_overdue" type="danger" size="small" effect="plain">
                  逾期 {{ formatMoney(row.overdue_amount) }}
                </el-tag>
                <span v-else-if="Number(row.unpaid_amount || 0) > 0" class="num-text muted-inline">
                  待收 {{ formatMoney(row.unpaid_amount) }}
                </span>
                <span v-else class="muted-inline">-</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="170" :fixed="isCompactViewport ? false : 'right'">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openCustomerDrawer(row.id, row.customer_name)">
                  立即跟进
                </el-button>
                <span v-if="authStore.hasPerm('fulfillment:sample')" class="action-sep" aria-hidden="true" />
                <el-button
                  v-if="authStore.hasPerm('fulfillment:sample')"
                  link
                  type="info"
                  size="small"
                  @click="goCreateSample(row.id)"
                >
                  打样
                </el-button>
                <span v-if="authStore.hasPerm('order:write')" class="action-sep" aria-hidden="true" />
                <el-button
                  v-if="authStore.hasPerm('order:write')"
                  link
                  type="success"
                  size="small"
                  @click="goCreateOrder(row.id)"
                >
                  建单
                </el-button>
              </template>
            </el-table-column>
          </ConfigurableTable>

          <div class="page-pagination">
            <el-pagination
              v-model:current-page="taskPage"
              v-model:page-size="taskPageSize"
              :page-sizes="[20, 50, 100]"
              :total="taskTotal"
              layout="total, sizes, prev, pager, next"
              @current-change="loadTasks"
              @size-change="searchTasks"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane label="漏斗与员工督导" name="funnel">
          <div class="funnel-layout" v-loading="loadingFunnel">
            <div class="funnel-panel">
              <div class="section-header">
                <div>
                  <span class="section-title">私海客户阶段漏斗</span>
                  <span class="section-sub">点击任意阶段可快速筛选客户明细</span>
                </div>
              </div>
              <div class="funnel-bars">
                <div
                  v-for="item in funnel?.stages || []"
                  :key="item.stage"
                  class="funnel-row is-clickable"
                  @click="jumpCustomersByStage(item.stage)"
                >
                  <div class="funnel-row-head">
                    <div class="funnel-stage-name">
                      <el-tag size="small" :type="FOLLOW_STAGE_MAP[item.stage]?.type || 'info'">
                        {{ FOLLOW_STAGE_MAP[item.stage]?.label || item.stage }}
                      </el-tag>
                      <span class="funnel-count num-text">{{ item.customer_count }} 位</span>
                    </div>
                    <div class="funnel-row-nums num-text">
                      <span v-if="Number(item.expected_amount_total) > 0" class="funnel-amount">
                        {{ formatMoney(item.expected_amount_total) }}
                      </span>
                      <span class="funnel-pct">占比 {{ item.share_pct }}%</span>
                      <span v-if="item.stage !== 'LOST'" class="funnel-conv">
                        到达率 {{ item.conversion_rate_pct }}%
                      </span>
                    </div>
                  </div>
                  <div class="funnel-track">
                    <div
                      class="funnel-fill"
                      :class="{ 'is-won': item.stage === 'WON', 'is-lost': item.stage === 'LOST' }"
                      :style="{ width: `${Math.max(item.share_pct, item.customer_count > 0 ? 4 : 0)}%` }"
                    />
                  </div>
                </div>
              </div>
            </div>

            <div class="funnel-side">
              <div class="conversion-summary">
                <div class="section-title" style="margin-bottom: 10px">转化关键指标</div>
                <div class="conv-grid">
                  <div class="conv-item">
                    <div class="metric-label">私海有效客户</div>
                    <div class="conv-val">{{ funnel?.summary.total_private_customers ?? 0 }}</div>
                  </div>
                  <div class="conv-item">
                    <div class="metric-label">赢单率（成交/结案）</div>
                    <div class="conv-val is-primary">{{ funnel?.summary.win_rate_pct ?? 0 }}%</div>
                  </div>
                  <div class="conv-item">
                    <div class="metric-label">打样转成交率</div>
                    <div class="conv-val">{{ funnel?.summary.sampling_to_won_rate_pct ?? 0 }}%</div>
                  </div>
                  <div class="conv-item">
                    <div class="metric-label">已成交 / 流失</div>
                    <div class="conv-val">
                      {{ funnel?.summary.won_count ?? 0 }} / {{ funnel?.summary.lost_count ?? 0 }}
                    </div>
                  </div>
                </div>
              </div>

              <div class="lost-reason-panel">
                <div class="section-title" style="margin-bottom: 8px">流失 / 暂缓原因复盘</div>
                <el-empty
                  v-if="!funnel?.lost_reasons?.length"
                  description="暂无流失客户记录"
                  :image-size="44"
                />
                <div v-else class="lost-list">
                  <div v-for="lr in funnel.lost_reasons" :key="lr.reason" class="lost-row">
                    <span>{{ FOLLOW_LOST_REASON_MAP[lr.reason] || lr.reason }}</span>
                    <span class="num-text">
                      <strong>{{ lr.count }} 位</strong>
                      <template v-if="Number(lr.expected_amount_total) > 0">
                        · {{ formatMoney(lr.expected_amount_total) }}
                      </template>
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="supervision-block">
            <div class="section-header">
              <div>
                <span class="section-title">
                  {{ canViewAll ? "员工跟进工作量督导汇总" : "我的跟进工作量统计" }}
                </span>
                <span class="section-sub">
                  统计周期：{{ summary?.start_date || "-" }} 至 {{ summary?.end_date || "-" }}
                </span>
              </div>
            </div>
            <ConfigurableTable
              table-key="followup.employee-summary"
              :data="summary?.employees || []"
              v-loading="loadingSummary"
              stripe
              size="small"
              empty-text="暂无员工数据"
            >
              <el-table-column prop="employee_name" label="员工姓名" min-width="110" />
              <el-table-column prop="follow_up_count" label="跟进次数" width="90" align="right" sortable>
                <template #default="{ row }">
                  <span class="num-text" style="font-weight: 600">{{ row.follow_up_count }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="touched_customer_count" label="触达客户" width="90" align="right" sortable />
              <el-table-column prop="new_customer_count" label="新增客户" width="90" align="right" sortable />
              <el-table-column prop="quoted_or_sampling_count" label="报价/打样" width="95" align="right" />
              <el-table-column prop="won_count" label="推进成交" width="90" align="right" />
              <el-table-column prop="claim_count" label="认领公海" width="90" align="right" />
              <el-table-column prop="release_count" label="释放公海" width="90" align="right" />
              <el-table-column prop="overdue_customer_count" label="当前逾期客户" width="115" align="right" sortable>
                <template #default="{ row }">
                  <el-tag v-if="row.overdue_customer_count > 0" type="danger" size="small" effect="dark">
                    {{ row.overdue_customer_count }} 位逾期
                  </el-tag>
                  <span v-else class="muted-inline">0</span>
                </template>
              </el-table-column>
              <el-table-column label="最近跟进时间" width="155">
                <template #default="{ row }">
                  <span class="num-text">{{ row.last_follow_at ? formatDateTime(row.last_follow_at) : "-" }}</span>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="105" :fixed="isCompactViewport ? false : 'right'">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="filterFeedByEmployee(row.employee_id)">
                    查看动态
                  </el-button>
                </template>
              </el-table-column>
            </ConfigurableTable>
          </div>
        </el-tab-pane>

        <el-tab-pane label="跟进动态流水" name="feed">
          <div class="page-toolbar">
            <div class="page-toolbar-left">
              <el-input
                v-model="feedKeyword"
                placeholder="客户名称 / 沟通纪要 / 下一步计划"
                clearable
                size="small"
                class="search-input"
                @keyup.enter="searchFeed"
              />
              <el-select
                v-if="canViewAll"
                v-model="feedEmployeeFilter"
                placeholder="跟进员工"
                clearable
                :value-on-clear="undefined"
                filterable
                size="small"
                class="filter-select"
                @change="searchFeed"
              >
                <el-option
                  v-for="e in summary?.employees || []"
                  :key="e.employee_id"
                  :label="e.employee_name"
                  :value="e.employee_id"
                />
              </el-select>
              <el-select
                v-model="feedTypeFilter"
                placeholder="跟进方式"
                clearable
                size="small"
                class="filter-select-sm"
                @change="searchFeed"
              >
                <el-option v-for="(label, val) in FOLLOW_TYPE_MAP" :key="val" :label="label" :value="val" />
              </el-select>
              <el-select
                v-model="feedStageFilter"
                placeholder="跟进阶段"
                clearable
                size="small"
                class="filter-select-sm"
                @change="searchFeed"
              >
                <el-option v-for="(meta, val) in FOLLOW_STAGE_MAP" :key="val" :label="meta.label" :value="val" />
              </el-select>
              <el-button size="small" @click="searchFeed">查询</el-button>
              <el-button
                v-if="feedKeyword || feedEmployeeFilter !== undefined || feedTypeFilter || feedStageFilter"
                link
                type="info"
                size="small"
                @click="clearFeedFilters"
              >
                重置
              </el-button>
            </div>
          </div>

          <ConfigurableTable
            table-key="followup.feed"
            :data="feedRows"
            v-loading="loadingFeed"
            stripe
            size="small"
            empty-text="暂无跟进记录"
          >
            <el-table-column label="跟进时间" width="150">
              <template #default="{ row }">
                <span class="num-text">{{ formatDateTime(row.created_at) }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="employee_name" label="跟进员工" width="90" />
            <el-table-column label="客户 / 对接人" min-width="170" show-overflow-tooltip>
              <template #default="{ row }">
                <div class="cust-cell">
                  <div>
                    <el-button link type="primary" size="small" @click="openCustomerDrawer(row.customer_id, row.customer_name)">
                      {{ row.customer_name }}
                    </el-button>
                    <el-tag v-if="row.customer_is_public_pool === 1" size="small" type="success" style="margin-left: 4px">
                      公海
                    </el-tag>
                  </div>
                  <div v-if="row.contact_name" class="cust-sub">
                    对接人：{{ row.contact_name }}<template v-if="row.contact_position">（{{ row.contact_position }}）</template>
                  </div>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="方式 / 阶段" width="170">
              <template #default="{ row }">
                <div class="tag-pair">
                  <el-tag size="small" type="primary" effect="plain">
                    {{ FOLLOW_TYPE_MAP[row.follow_type] || row.follow_type }}
                  </el-tag>
                  <el-tag size="small" :type="FOLLOW_STAGE_MAP[row.stage]?.type || 'info'">
                    {{ FOLLOW_STAGE_MAP[row.stage]?.label || row.stage }}
                  </el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="意向金额" width="110" align="right">
              <template #default="{ row }">
                <span class="num-text">{{ row.expected_amount ? formatMoney(row.expected_amount) : "-" }}</span>
              </template>
            </el-table-column>
            <el-table-column label="沟通纪要 / 主管点评" min-width="250">
              <template #default="{ row }">
                <div class="feed-content">{{ row.content }}</div>
                <div v-if="row.lost_reason" class="feed-meta-line">
                  <el-tag size="small" type="danger" effect="plain">
                    流失：{{ FOLLOW_LOST_REASON_MAP[row.lost_reason] || row.lost_reason }}
                  </el-tag>
                </div>
                <div v-if="row.manager_comment" class="feed-comment-line">
                  主管点评（{{ row.commented_by_name || "主管" }}）：{{ row.manager_comment }}
                </div>
              </template>
            </el-table-column>
            <el-table-column label="下次跟进 / 计划" min-width="180">
              <template #default="{ row }">
                <div v-if="row.next_follow_at" :class="{ 'overdue-text': row.is_next_overdue }" class="num-text">
                  {{ formatDateTime(row.next_follow_at) }}
                  <el-tag v-if="row.is_next_overdue" type="danger" size="small" effect="dark" style="margin-left: 4px">
                    逾期
                  </el-tag>
                </div>
                <div v-if="row.next_plan" class="cust-sub">{{ row.next_plan }}</div>
                <span v-if="!row.next_follow_at && !row.next_plan" class="muted-inline">-</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="165" :fixed="isCompactViewport ? false : 'right'">
              <template #default="{ row }">
                <el-button link type="info" size="small" @click="openCustomerDrawer(row.customer_id, row.customer_name)">
                  时间轴
                </el-button>
                <template v-if="canViewAll && authStore.hasPerm('customer:write')">
                  <span class="action-sep" aria-hidden="true" />
                  <el-button link type="warning" size="small" @click="openFeedCommentDialog(row)">
                    {{ row.manager_comment ? "改点评" : "点评" }}
                  </el-button>
                  <span class="action-sep" aria-hidden="true" />
                  <el-button
                    link
                    type="danger"
                    size="small"
                    :loading="isLocked(`del-fu:${row.id}`)"
                    @click="removeFollowUp(row.id)"
                  >
                    删除
                  </el-button>
                </template>
              </template>
            </el-table-column>
          </ConfigurableTable>

          <div class="page-pagination">
            <el-pagination
              v-model:current-page="feedPage"
              v-model:page-size="feedPageSize"
              :page-sizes="[20, 50, 100]"
              :total="feedTotal"
              layout="total, sizes, prev, pager, next"
              @current-change="loadFeed"
              @size-change="searchFeed"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog v-model="quickPickDialog" title="选择要跟进的客户" width="460px">
      <CustomerPicker
        v-model="quickPickCustomerId"
        placeholder="点击分页搜索选择要跟进的客户"
        @change="onQuickCustomerPicked"
      />
      <template #footer>
        <el-button @click="quickPickDialog = false">取消</el-button>
        <el-button type="primary" @click="confirmQuickPick">打开跟进抽屉</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="feedCommentDialog" title="主管跟进点评" width="440px">
      <el-input
        v-model="feedCommentDraft"
        type="textarea"
        :rows="3"
        maxlength="500"
        show-word-limit
        placeholder="输入指导意见、价格策略建议或重点盯办说明"
      />
      <template #footer>
        <el-button @click="feedCommentDialog = false">取消</el-button>
        <el-button type="primary" :loading="feedCommentSaving" @click="submitFeedComment">保存点评</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="batchReleaseDialog" title="批量释放客户至公海" width="440px">
      <p class="dialog-hint">
        即将释放已选 <strong>{{ selectedTaskIds.length }}</strong> 位私海客户至公海客户池，释放后原归属店铺与员工清空，所有店铺可重新认领。
      </p>
      <el-input
        v-model="batchReleaseReason"
        maxlength="200"
        placeholder="填写释放原因（如：超过15天未跟进沉睡回收）"
      />
      <template #footer>
        <el-button @click="batchReleaseDialog = false">取消</el-button>
        <el-button type="warning" :loading="batchReleasing" @click="confirmBatchRelease">确认释放</el-button>
      </template>
    </el-dialog>

    <CustomerFollowUpDrawer
      v-model="drawerOpen"
      :customer-id="drawerCustomerId"
      :customer-name="drawerCustomerName"
      @updated="reloadAll"
    />
  </div>
</template>

<script setup lang="ts">
import ConfigurableTable from "@/components/ConfigurableTable.vue";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import CustomerFollowUpDrawer from "@/components/CustomerFollowUpDrawer.vue";
import CustomerPicker from "@/components/CustomerPicker.vue";
import { partnerApi } from "@/api/partner";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type {
  Customer,
  CustomerFollowUp,
  FollowUpFunnelResponse,
  FollowUpSummaryResponse,
} from "@/types/api";
import { confirmAction } from "@/utils/confirm";
import {
  FOLLOW_LOST_REASON_MAP,
  FOLLOW_STAGE_MAP,
  FOLLOW_TYPE_MAP,
  FOLLOW_URGENCY_MAP,
  formatDateTime,
  formatMoney,
  isDateSpanExceedingDays,
} from "@/utils/format";
import { isAbortError, useLatestAsync } from "@/composables/useLatestAsync";
import { useActionLock } from "@/composables/useActionLock";

type TaskBucket = "ALL" | "OVERDUE" | "DUE_TODAY" | "STALE" | "POOL_RISK" | "NO_FOLLOW";

const OPEN_STAGE_OPTIONS = {
  LEAD: FOLLOW_STAGE_MAP.LEAD,
  CONTACTING: FOLLOW_STAGE_MAP.CONTACTING,
  QUOTED: FOLLOW_STAGE_MAP.QUOTED,
  SAMPLING: FOLLOW_STAGE_MAP.SAMPLING,
  NEGOTIATING: FOLLOW_STAGE_MAP.NEGOTIATING,
};

const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();
const { run: runSummaryLatest } = useLatestAsync();
const { run: runTasksLatest } = useLatestAsync();
const { run: runFunnelLatest } = useLatestAsync();
const { run: runFeedLatest } = useLatestAsync();
const { isBusy: isLocked, runLocked: withLock } = useActionLock();

function formatYmd(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function getPresetRange(preset: "TODAY" | "LAST_7D" | "THIS_MONTH"): [string, string] {
  const now = new Date();
  const end = formatYmd(now);
  if (preset === "TODAY") return [end, end];
  if (preset === "THIS_MONTH") {
    const start = new Date(now.getFullYear(), now.getMonth(), 1);
    return [formatYmd(start), end];
  }
  const start = new Date(now);
  start.setDate(start.getDate() - 6);
  return [formatYmd(start), end];
}

const datePreset = ref<"TODAY" | "LAST_7D" | "THIS_MONTH" | "CUSTOM">("LAST_7D");
const dateRange = ref<[string, string]>(getPresetRange("LAST_7D"));
const shopFilter = ref<number | undefined>(undefined);
const activeTab = ref<"tasks" | "funnel" | "feed">("tasks");
const exporting = ref(false);
const isCompactViewport = ref(typeof window !== "undefined" ? window.innerWidth <= 900 : false);

function syncCompactViewport() {
  isCompactViewport.value = typeof window !== "undefined" ? window.innerWidth <= 900 : false;
}

const loadingSummary = ref(false);
const summary = ref<FollowUpSummaryResponse | null>(null);
const canViewAll = computed(() => summary.value?.can_view_all ?? authStore.canViewAllFollowUps);

const loadingTasks = ref(false);
const taskBucket = ref<TaskBucket>("ALL");
const taskRows = ref<Customer[]>([]);
const taskPage = ref(1);
const taskPageSize = ref(20);
const taskTotal = ref(0);
const taskKeyword = ref("");
const taskStageFilter = ref("");
const taskEmployeeFilter = ref<number | undefined>(undefined);
const selectedTaskIds = ref<number[]>([]);
const taskCounts = ref({
  all: 0,
  overdue: 0,
  due_today: 0,
  stale: 0,
  pool_risk: 0,
  no_follow: 0,
});
const taskThresholds = ref({ stale_warning_days: 7, pool_risk_days: 15 });

const taskBuckets = computed<Array<{ value: TaskBucket; label: string; count: number; danger?: boolean }>>(() => [
  { value: "ALL", label: "全部待办", count: taskCounts.value.all },
  { value: "OVERDUE", label: "已逾期", count: taskCounts.value.overdue, danger: true },
  { value: "DUE_TODAY", label: "今日待跟进", count: taskCounts.value.due_today },
  { value: "STALE", label: `超${taskThresholds.value.stale_warning_days}天沉睡`, count: taskCounts.value.stale },
  {
    value: "POOL_RISK",
    label: `掉保预警(${taskThresholds.value.pool_risk_days}天+)`,
    count: taskCounts.value.pool_risk,
    danger: true,
  },
  { value: "NO_FOLLOW", label: "从未跟进", count: taskCounts.value.no_follow },
]);

const loadingFunnel = ref(false);
const funnel = ref<FollowUpFunnelResponse | null>(null);

const loadingFeed = ref(false);
const feedRows = ref<CustomerFollowUp[]>([]);
const feedPage = ref(1);
const feedPageSize = ref(20);
const feedTotal = ref(0);
const feedKeyword = ref("");
const feedEmployeeFilter = ref<number | undefined>(undefined);
const feedTypeFilter = ref("");
const feedStageFilter = ref("");

const drawerOpen = ref(false);
const drawerCustomerId = ref<number | null>(null);
const drawerCustomerName = ref("");

const quickPickDialog = ref(false);
const quickPickCustomerId = ref<number | undefined>(undefined);
const quickPickCustomerName = ref("");

const feedCommentDialog = ref(false);
const feedCommentTargetId = ref<number | null>(null);
const feedCommentDraft = ref("");
const feedCommentSaving = ref(false);

const batchReleaseDialog = ref(false);
const batchReleaseReason = ref("");
const batchReleasing = ref(false);

function urgencyLabel(row: Customer): string {
  if (row.urgency === "OVERDUE" && row.follow_overdue_days) {
    return `逾期 ${row.follow_overdue_days} 天`;
  }
  if (row.urgency === "POOL_RISK" && row.stale_days) {
    return `沉睡 ${row.stale_days} 天`;
  }
  if (row.urgency === "STALE" && row.stale_days) {
    return `${row.stale_days} 天未跟`;
  }
  return FOLLOW_URGENCY_MAP[row.urgency || "NO_FOLLOW"]?.label || "待跟进";
}

function currentDates(): { start_date?: string; end_date?: string } {
  if (dateRange.value && dateRange.value.length === 2) {
    return { start_date: dateRange.value[0], end_date: dateRange.value[1] };
  }
  return {};
}

function validateRange(): boolean {
  if (dateRange.value && dateRange.value.length === 2) {
    if (isDateSpanExceedingDays(dateRange.value[0], dateRange.value[1], 366)) {
      ElMessage.warning("跟进督导统计跨度不能超过 366 天（含首尾），请缩小日期范围");
      return false;
    }
  }
  return true;
}

function onPresetChange() {
  if (datePreset.value !== "CUSTOM") {
    dateRange.value = getPresetRange(datePreset.value);
    reloadAll();
  }
}

function onCustomDateChange(val: [string, string] | null) {
  if (!val || val.length !== 2) {
    datePreset.value = "LAST_7D";
    dateRange.value = getPresetRange("LAST_7D");
  }
  if (!validateRange()) return;
  reloadAll();
}

function onShopFilterChange() {
  feedEmployeeFilter.value = undefined;
  taskEmployeeFilter.value = undefined;
  reloadAll();
}

async function loadSummary() {
  if (!validateRange()) return;
  loadingSummary.value = true;
  try {
    const res = await runSummaryLatest((signal) =>
      partnerApi.getFollowUpSummary(
        {
          ...currentDates(),
          shop_id: shopFilter.value || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) summary.value = res.data;
  } catch (err) {
    if (!isAbortError(err)) {
      // Handled by interceptor
    }
  } finally {
    loadingSummary.value = false;
  }
}

async function loadTasks() {
  loadingTasks.value = true;
  try {
    const res = await runTasksLatest((signal) =>
      partnerApi.listFollowUpTasks(
        {
          bucket: taskBucket.value,
          shop_id: shopFilter.value || undefined,
          employee_id: taskEmployeeFilter.value || undefined,
          stage: taskStageFilter.value || undefined,
          keyword: taskKeyword.value.trim() || undefined,
          page: taskPage.value,
          page_size: taskPageSize.value,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      taskRows.value = res.data.items;
      taskTotal.value = res.data.pagination.total;
      taskCounts.value = res.data.counts;
      taskThresholds.value = res.data.thresholds;
      selectedTaskIds.value = [];
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Handled by interceptor
    }
  } finally {
    loadingTasks.value = false;
  }
}

async function loadFunnel() {
  loadingFunnel.value = true;
  try {
    const res = await runFunnelLatest((signal) =>
      partnerApi.getFollowUpFunnel(
        { shop_id: shopFilter.value || undefined },
        { signal },
      ),
    );
    if (res.latest && res.data) funnel.value = res.data;
  } catch (err) {
    if (!isAbortError(err)) {
      // Handled by interceptor
    }
  } finally {
    loadingFunnel.value = false;
  }
}

async function loadFeed() {
  if (!validateRange()) return;
  loadingFeed.value = true;
  try {
    const res = await runFeedLatest((signal) =>
      partnerApi.listFollowUps(
        {
          page: feedPage.value,
          page_size: feedPageSize.value,
          ...currentDates(),
          shop_id: shopFilter.value || undefined,
          employee_id: feedEmployeeFilter.value || undefined,
          follow_type: feedTypeFilter.value || undefined,
          stage: feedStageFilter.value || undefined,
          keyword: feedKeyword.value.trim() || undefined,
        },
        { signal },
      ),
    );
    if (res.latest && res.data) {
      feedRows.value = res.data.items;
      feedTotal.value = res.data.pagination.total;
    }
  } catch (err) {
    if (!isAbortError(err)) {
      // Handled by interceptor
    }
  } finally {
    loadingFeed.value = false;
  }
}

function selectTaskBucket(bucket: TaskBucket) {
  activeTab.value = "tasks";
  taskBucket.value = bucket;
  taskPage.value = 1;
  loadTasks();
}

function searchTasks() {
  taskPage.value = 1;
  loadTasks();
}

function resetTaskFilters() {
  taskKeyword.value = "";
  taskStageFilter.value = "";
  taskEmployeeFilter.value = undefined;
  searchTasks();
}

function searchFeed() {
  feedPage.value = 1;
  loadFeed();
}

function clearFeedFilters() {
  feedKeyword.value = "";
  feedEmployeeFilter.value = undefined;
  feedTypeFilter.value = "";
  feedStageFilter.value = "";
  searchFeed();
}

function onTabChange(tab: string | number) {
  if (tab === "tasks") loadTasks();
  else if (tab === "funnel") loadFunnel();
  else if (tab === "feed") loadFeed();
}

function reloadAll() {
  if (!validateRange()) return;
  taskPage.value = 1;
  feedPage.value = 1;
  loadSummary();
  loadTasks();
  loadFunnel();
  loadFeed();
}

function filterFeedByEmployee(employeeId: number) {
  feedEmployeeFilter.value = employeeId;
  activeTab.value = "feed";
  searchFeed();
}

function jumpCustomersByStage(stage: string) {
  const query: Record<string, string> = {
    follow_stage: stage,
    pool_scope: "PRIVATE",
  };
  if (shopFilter.value) query.owner_shop_id = String(shopFilter.value);
  router.push({ path: "/customers", query });
}

function openCustomerDrawer(customerId: number, customerName?: string) {
  drawerCustomerId.value = customerId;
  drawerCustomerName.value = customerName || "";
  drawerOpen.value = true;
}

function goCreateSample(customerId: number) {
  router.push({ path: "/samples", query: { action: "create", customer_id: String(customerId) } });
}

function goCreateOrder(customerId: number) {
  router.push({ path: "/orders", query: { action: "create", customer_id: String(customerId) } });
}

function openQuickPick() {
  quickPickCustomerId.value = undefined;
  quickPickCustomerName.value = "";
  quickPickDialog.value = true;
}

function onQuickCustomerPicked(customer: Customer | null) {
  quickPickCustomerName.value = customer?.customer_name || "";
}

function confirmQuickPick() {
  if (!quickPickCustomerId.value) {
    ElMessage.warning("请先选择客户");
    return;
  }
  quickPickDialog.value = false;
  openCustomerDrawer(quickPickCustomerId.value, quickPickCustomerName.value);
}

function openFeedCommentDialog(row: CustomerFollowUp) {
  feedCommentTargetId.value = row.id;
  feedCommentDraft.value = row.manager_comment || "";
  feedCommentDialog.value = true;
}

async function submitFeedComment() {
  if (!feedCommentTargetId.value) return;
  if (!feedCommentDraft.value.trim()) {
    ElMessage.warning("请输入主管点评内容");
    return;
  }
  feedCommentSaving.value = true;
  try {
    await partnerApi.commentFollowUp(feedCommentTargetId.value, feedCommentDraft.value.trim());
    ElMessage.success("主管点评已保存");
    feedCommentDialog.value = false;
    loadFeed();
  } catch {
    // Handled by interceptor
  } finally {
    feedCommentSaving.value = false;
  }
}

function onTaskSelectionChange(rows: Customer[]) {
  selectedTaskIds.value = rows.map((r) => r.id);
}

function openBatchReleaseDialog() {
  if (!selectedTaskIds.value.length) return;
  batchReleaseReason.value = `超过 ${taskThresholds.value.pool_risk_days} 天未跟进，管理员回收至公海`;
  batchReleaseDialog.value = true;
}

async function confirmBatchRelease() {
  if (!selectedTaskIds.value.length) return;
  batchReleasing.value = true;
  try {
    const res = await partnerApi.batchReleaseCustomers({
      customer_ids: selectedTaskIds.value,
      reason: batchReleaseReason.value.trim(),
    });
    ElMessage.success(`已释放 ${res.released_count} 位客户至公海`);
    batchReleaseDialog.value = false;
    reloadAll();
  } catch {
    // Handled by interceptor
  } finally {
    batchReleasing.value = false;
  }
}

async function exportFollowUps() {
  if (!validateRange()) return;
  exporting.value = true;
  try {
    await partnerApi.exportFollowUps({
      ...currentDates(),
      shop_id: shopFilter.value || undefined,
      employee_id: feedEmployeeFilter.value || undefined,
      follow_type: feedTypeFilter.value || undefined,
      stage: feedStageFilter.value || undefined,
      keyword: feedKeyword.value.trim() || undefined,
    });
    ElMessage.success("已开始下载跟进记录 Excel");
  } catch {
    // Handled by interceptor
  } finally {
    exporting.value = false;
  }
}

async function removeFollowUp(id: number) {
  if (!(await confirmAction("确认删除该条跟进记录？", "删除跟进记录"))) return;
  await withLock(`del-fu:${id}`, async () => {
    try {
      await partnerApi.deleteFollowUp(id);
      ElMessage.success("已删除");
      reloadAll();
    } catch {
      // Handled by interceptor
    }
  });
}

onMounted(() => {
  syncCompactViewport();
  window.addEventListener("resize", syncCompactViewport);
  if (!appStore.shops.length || !appStore.skus.length) {
    appStore.loadBaseOptions().catch(() => {});
  }
  reloadAll();
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", syncCompactViewport);
});
</script>

<style scoped>
.followup-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.overview-shell {
  padding: 16px;
}
.overview-toolbar {
  margin-bottom: 14px;
}
.custom-range-picker {
  width: 240px;
}
.shop-filter-select {
  width: 170px;
}
.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 12px;
  align-items: stretch;
}
.focus-banner {
  display: grid;
  grid-template-columns: 1fr 1px 1fr 1px 1fr;
  align-items: center;
  padding: 14px 16px;
  border-radius: 10px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}
.focus-banner.has-urgent {
  border-color: rgba(185, 28, 28, 0.28);
  background: rgba(185, 28, 28, 0.05);
}
.focus-block {
  padding: 4px 12px;
  border-radius: 8px;
  transition: background-color 140ms var(--xc-ease);
}
.focus-block.is-clickable:hover {
  background: var(--xc-nav-hover-bg);
}
.focus-divider {
  height: 44px;
  background: var(--xc-border);
}
.secondary-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.mini-metric {
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
}
.mini-metric.is-clickable {
  cursor: pointer;
}
.mini-metric.is-clickable:hover {
  border-color: var(--xc-primary);
}
.metric-label {
  font-size: 12px;
  color: var(--xc-text-muted);
  margin-bottom: 4px;
}
.metric-value {
  font-size: 26px;
  font-weight: 700;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  color: var(--xc-text);
}
.mini-value {
  font-size: 18px;
  font-weight: 600;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
  color: var(--xc-text);
}
.is-primary {
  color: var(--xc-primary);
}
.is-danger {
  color: var(--xc-negative, #dc2626);
}
.is-warning {
  color: var(--el-color-warning);
}
.metric-sub {
  margin-top: 4px;
  font-size: 11px;
  color: var(--xc-text-muted);
}
.is-clickable {
  cursor: pointer;
}
.workbench-card {
  padding: 12px 16px 16px;
}
.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.tab-badge {
  padding: 0 6px;
  border-radius: 6px;
  font-size: 11px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
  background: var(--xc-primary-soft, rgba(22, 101, 52, 0.1));
  color: var(--xc-primary);
  font-weight: 600;
}
.bucket-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.bucket-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid var(--xc-border);
  background: var(--xc-card-bg);
  color: var(--xc-text-secondary);
  font-size: 12.5px;
  cursor: pointer;
  transition: border-color 140ms var(--xc-ease), background-color 140ms var(--xc-ease), color 140ms var(--xc-ease);
}
.bucket-btn:hover {
  border-color: var(--xc-primary);
  color: var(--xc-text);
}
.bucket-btn.is-active {
  border-color: var(--xc-primary);
  background: var(--xc-primary);
  color: #ffffff;
}
.bucket-btn.is-danger:not(.is-active) {
  border-color: rgba(185, 28, 28, 0.35);
  color: var(--xc-negative, #dc2626);
}
.bucket-count {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.task-filter-bar {
  margin-bottom: 12px;
}
.search-input {
  width: 240px;
}
.filter-select {
  width: 145px;
}
.filter-select-sm {
  width: 125px;
}
.cust-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.cust-sub {
  font-size: 12px;
  color: var(--xc-text-muted);
}
.muted-inline {
  color: var(--xc-text-muted);
  font-size: 12px;
}
.num-text {
  font-variant-numeric: tabular-nums;
}
.overdue-text {
  color: var(--xc-negative, #dc2626);
  font-weight: 600;
}
.tag-pair {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.feed-content {
  font-size: 13px;
  line-height: 1.5;
  color: var(--xc-text);
  word-break: break-word;
}
.feed-meta-line {
  margin-top: 4px;
}
.feed-comment-line {
  margin-top: 6px;
  padding: 4px 8px;
  border-radius: 6px;
  border-left: 3px solid var(--xc-primary);
  background: var(--xc-surface-muted);
  font-size: 12px;
  color: var(--xc-text-secondary);
}
.funnel-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.funnel-panel,
.conversion-summary,
.lost-reason-panel {
  padding: 14px 16px;
  border-radius: 10px;
  border: 1px solid var(--xc-border);
  background: var(--xc-surface-muted);
}
.funnel-side {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.funnel-bars {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.funnel-row {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
  transition: border-color 140ms var(--xc-ease);
}
.funnel-row:hover {
  border-color: var(--xc-primary);
}
.funnel-row-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
  flex-wrap: wrap;
}
.funnel-stage-name {
  display: flex;
  align-items: center;
  gap: 8px;
}
.funnel-count {
  font-size: 13px;
  font-weight: 600;
  color: var(--xc-text);
}
.funnel-row-nums {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.funnel-amount {
  color: var(--xc-text);
  font-weight: 600;
}
.funnel-conv {
  color: var(--xc-primary);
  font-weight: 500;
}
.funnel-track {
  height: 7px;
  border-radius: 4px;
  background: var(--xc-border);
  overflow: hidden;
}
.funnel-fill {
  height: 100%;
  border-radius: 4px;
  background: var(--xc-primary);
  transition: width 220ms var(--xc-ease);
}
.funnel-fill.is-won {
  background: #15803d;
}
.funnel-fill.is-lost {
  background: #94a3b8;
}
.conv-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.conv-item {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
}
.conv-val {
  font-size: 20px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--xc-text);
}
.lost-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.lost-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--xc-card-bg);
  border: 1px solid var(--xc-border);
  font-size: 12.5px;
}
.supervision-block {
  padding-top: 4px;
}
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.section-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--xc-text);
}
.section-sub {
  margin-left: 10px;
  font-size: 12px;
  color: var(--xc-text-muted);
}
.dialog-hint {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--xc-text-secondary);
}

@media (max-width: 1120px) {
  .overview-grid,
  .funnel-layout {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 760px) {
  .focus-banner {
    grid-template-columns: 1fr;
    gap: 8px;
  }
  .focus-divider {
    height: 1px;
    width: 100%;
  }
  .secondary-metrics {
    grid-template-columns: 1fr;
  }
  .search-input,
  .filter-select,
  .filter-select-sm,
  .shop-filter-select,
  .custom-range-picker {
    width: 100%;
  }
}
</style>
