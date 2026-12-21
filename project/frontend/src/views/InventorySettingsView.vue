<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { Site } from '@/types'
import { displayLabel, errorText, inventoryOf, optionalNumber, siteName } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import DataState from '@/components/DataState.vue'

const auth = useAuthStore()
const route = useRoute()
const sites = ref<Site[]>([])
const selectedId = ref('')
const selected = computed(() => sites.value.find((site) => String(site.id) === selectedId.value))
const loading = ref(false)
const loadError = ref('')
const dispatchError = ref('')
const saving = ref('')
const result = reactive({ inventory: '', site: '', dispatch: '' })
const failures = reactive({ inventory: '', site: '', dispatch: '' })
const inventory = reactive({ new_quantity: 0, reason: '', source_label: 'SIMULATED', expected_quantity: 0 })
const siteFields = [
  { key: 'capacity', label: '最大容量', unit: '辆', min: 1, max: 100000, step: 1 },
  { key: 'target_quantity', label: '目标库存', unit: '辆', min: 0, max: 100000, step: 1 },
  { key: 'safety_stock', label: '安全库存', unit: '辆', min: 0, max: 100000, step: 1 },
  { key: 'low_threshold', label: '低库存预警阈值', unit: '辆', min: 0, max: 100000, step: 1 },
  { key: 'high_threshold', label: '高库存预警阈值', unit: '辆', min: 0, max: 100000, step: 1 },
  { key: 'demand_bias', label: '预测需求偏向', unit: '', min: -3, max: 3, step: 0.1 },
] as const
const dispatchFields = [
  { key: 'consecutive_k', setting: 'dispatch.consecutive_k', label: '连续触发次数', group: '触发与任务', min: 1, max: 20, step: 1 },
  { key: 'duration_minutes', setting: 'dispatch.duration_minutes', label: '风险持续时间（分钟）', group: '触发与任务', min: 0, max: 1440, step: 1 },
  { key: 'cooldown_minutes', setting: 'dispatch.cooldown_minutes', label: '同源冷却（分钟）', group: '触发与任务', min: 0, max: 1440, step: 1 },
  { key: 'minimum_quantity', setting: 'dispatch.minimum_quantity', label: '最小调拨量（辆）', group: '触发与任务', min: 3, max: 1000, step: 1 },
  { key: 'max_task_quantity', setting: 'dispatch.max_task_quantity', label: '单任务上限（辆）', group: '触发与任务', min: 3, max: 1000, step: 1 },
  { key: 'suggestion_valid_minutes', setting: 'dispatch.suggestion_valid_minutes', label: '建议有效期（分钟）', group: '触发与任务', min: 5, max: 1440, step: 1 },
  { key: 'route_travel_weight', setting: 'dispatch.route_travel_weight', label: '通行时间权重', group: '路线评分', min: 0, max: 10, step: 0.1 },
  { key: 'route_distance_weight', setting: 'dispatch.route_distance_weight', label: '路线距离权重', group: '路线评分', min: 0, max: 10, step: 0.1 },
  { key: 'route_cost_weight', setting: 'dispatch.route_cost_weight', label: '路线成本权重', group: '路线评分', min: 0, max: 10, step: 0.1 },
  { key: 'forecast_recent_window', setting: 'forecast.recent_window_size', label: '近期样本窗口（条）', group: '预测基线', min: 3, max: 20, step: 1 },
  { key: 'forecast_sensitivity', setting: 'forecast.sensitivity', label: '预测规则灵敏度', group: '预测基线', min: 0, max: 2, step: 0.1 },
] as const
const dispatchGroups = ['触发与任务', '路线评分', '预测基线'].map((title) => ({ title, fields: dispatchFields.filter((field) => field.group === title) }))
const parameters = reactive({ expected_version: 1, capacity: 1, target_quantity: 0, safety_stock: 0, low_threshold: 0, high_threshold: 0, demand_bias: 0, reason: '' })
const dispatch = reactive({ expected_version: '', consecutive_k: 1, minimum_quantity: 3, duration_minutes: 0, cooldown_minutes: 0, max_task_quantity: 3, suggestion_valid_minutes: 30, route_travel_weight: 1, route_distance_weight: 0, route_cost_weight: 0, forecast_recent_window: 5, forecast_sensitivity: 1, reason: '' })
const utilization = computed(() => selected.value && Number(selected.value.capacity) > 0 ? Math.round(inventory.expected_quantity / Number(selected.value.capacity) * 100) : 0)
const inventoryDelta = computed(() => inventory.new_quantity - inventory.expected_quantity)
const stationMetrics = computed(() => [
  { label: '已登记容量', value: optionalNumber(selected.value?.capacity), unit: '辆' },
  { label: '目标库存', value: optionalNumber(selected.value?.target_quantity), unit: '辆', tone: 'good' },
  { label: '低库存预警线', value: optionalNumber(selected.value?.low_threshold), unit: '辆', tone: 'warn' },
  { label: '高库存预警线', value: optionalNumber(selected.value?.high_threshold), unit: '辆', tone: 'warn' },
])

function fillDispatch(value: Awaited<ReturnType<typeof api.dispatchParameters>>) {
  for (const field of dispatchFields) {
    const saved = value[field.setting]?.value
    if (saved !== undefined) dispatch[field.key] = Number(saved)
  }
  dispatch.expected_version = value['dispatch.consecutive_k'].version
  dispatch.reason = ''
}

async function load() {
  loading.value = true
  loadError.value = ''
  dispatchError.value = ''
  const [siteResult, rules] = await Promise.allSettled([api.sites(), api.dispatchParameters()] as const)
  if (siteResult.status === 'fulfilled') {
    sites.value = siteResult.value
    if (!selected.value) {
      const requested = sites.value.find((site) => String(site.id) === route.query.site)
      selectedId.value = String(requested?.id ?? sites.value[0]?.id ?? '')
    }
  } else loadError.value = errorText(siteResult.reason)
  if (rules.status === 'fulfilled') fillDispatch(rules.value)
  else dispatchError.value = errorText(rules.reason)
  loading.value = false
}

watch(selected, (site) => {
  if (!site) return
  const quantity = inventoryOf(site) ?? 0
  Object.assign(inventory, { new_quantity: quantity, expected_quantity: quantity, reason: '', source_label: auth.environment === 'PROD' || site.source_label === 'REAL' ? 'REAL' : 'SIMULATED' })
  for (const field of siteFields) parameters[field.key] = Number(site[field.key])
  parameters.expected_version = Number(site.version)
  parameters.reason = ''
})

watch(selectedId, () => {
  result.inventory = result.site = ''
  failures.inventory = failures.site = ''
})

async function save(kind: 'inventory' | 'site' | 'dispatch') {
  if (saving.value || !selected.value && kind !== 'dispatch') return
  saving.value = kind
  failures[kind] = result[kind] = ''
  try {
    if (kind === 'inventory') {
      if (!Number.isInteger(inventory.new_quantity) || inventory.new_quantity < 0 || !inventory.reason.trim()) throw new Error('请填写非负整数库存和盘点原因')
      const { site } = await api.calibrateInventory({ ...inventory, site_id: selectedId.value, reason: inventory.reason.trim() })
      Object.assign(selected.value!, site, { operational_quantity: site.current_quantity })
      inventory.expected_quantity = Number(site.current_quantity)
      inventory.new_quantity = inventory.expected_quantity
      inventory.reason = ''
      result.inventory = '已写入运营库存台账'
    } else if (kind === 'site') {
      const saved = await api.updateSiteParameters(selectedId.value, { ...parameters, reason: parameters.reason.trim() })
      Object.assign(selected.value!, saved)
      parameters.expected_version = Number(saved.version)
      parameters.reason = ''
      result.site = `站点参数已保存 · v${saved.version}`
    } else {
      fillDispatch(await api.updateDispatchParameters({ ...dispatch, reason: dispatch.reason.trim() }))
      result.dispatch = '调度与预测参数已保存，后续评估和预测批次生效'
    }
  } catch (reason) {
    failures[kind] = errorText(reason)
  } finally {
    saving.value = ''
  }
}

onMounted(load)
</script>

<template>
  <div class="page inventory-settings-page">
    <PageHeader eyebrow="运营维护" title="库存与参数" description="按现场盘点更新运营库存，在同一页面维护站点阈值、路线评分和预测基线。">
      <template #actions><button class="btn" type="button" :disabled="loading || Boolean(saving)" @click="load">刷新数据</button></template>
    </PageHeader>
    <DataState :loading="loading && !sites.length" :error="loadError" :empty="!sites.length" @retry="load">
      <div class="panel settings-selector">
        <label for="maintained-site">选择站点</label>
        <select id="maintained-site" v-model="selectedId" :disabled="Boolean(saving)"><option v-for="site in sites" :key="site.id" :value="String(site.id)">{{ siteName(site) }}</option></select>
        <RouterLink v-if="selected" :to="{ path: '/dashboard', query: { site: selectedId } }">查看站点台账与地图</RouterLink>
      </div>
      <PageMetrics v-if="selected" class="station-metrics" label="当前站点参数快照" :items="stationMetrics" />
      <div v-if="selected" class="settings-columns">
        <section class="panel settings-card">
          <header class="panel-header"><h2 class="panel-title">运营库存盘点</h2><strong>当前 {{ inventory.expected_quantity }} / {{ selected.capacity }} 辆</strong></header>
          <form class="panel-body" @submit.prevent="save('inventory')">
            <fieldset :disabled="Boolean(saving)">
              <div class="inventory-snapshot full-row"><div><span>容量使用率</span><strong>{{ utilization }}%</strong></div><div><span>本次盘点差异</span><strong :class="{ negative: inventoryDelta < 0 }">{{ inventoryDelta > 0 ? '+' : '' }}{{ inventoryDelta }} 辆</strong></div><div><span>站点来源</span><strong>{{ displayLabel(selected.source_label) }}</strong></div></div>
              <label>盘点后库存（辆）<input v-model.number="inventory.new_quantity" type="number" required min="0" :max="Number(selected.capacity)" step="1" /></label>
              <label>数据来源<select v-model="inventory.source_label"><option value="REAL">授权真实</option><option v-if="auth.environment !== 'PROD'" value="SIMULATED">仿真</option></select></label>
              <label class="full-row">盘点原因<textarea v-model="inventory.reason" required maxlength="500" rows="2" /></label>
              <button class="btn btn-primary full-row" type="submit">保存库存</button>
            </fieldset>
            <p v-if="failures.inventory" role="alert" class="form-failure">{{ failures.inventory }}</p><p v-if="result.inventory" role="status">{{ result.inventory }}</p>
          </form>
        </section>
        <section class="panel settings-card">
          <header class="panel-header"><h2 class="panel-title">站点参数</h2><span>v{{ parameters.expected_version }}</span></header>
          <form class="panel-body" @submit.prevent="save('site')">
            <fieldset :disabled="Boolean(saving)">
              <label v-for="field in siteFields" :key="field.key">{{ field.label }}{{ field.unit ? `（${field.unit}）` : '' }}<input v-model.number="parameters[field.key]" type="number" :min="field.min" :max="field.max" required :step="field.step" /></label>
              <p class="full-row form-note">安全库存 ≤ 低阈值 ≤ 目标库存 ≤ 高阈值 ≤ 容量。需求偏向正数偏向流入、负数偏向流出，仅影响后续规则预测。</p>
              <label class="full-row">修改站点参数的原因<textarea v-model="parameters.reason" required maxlength="500" rows="2" /></label>
              <button class="btn btn-primary full-row" type="submit">保存站点参数</button>
            </fieldset>
            <p v-if="failures.site" role="alert" class="form-failure">{{ failures.site }}</p><p v-if="result.site" role="status">{{ result.site }}</p>
          </form>
        </section>
      </div>
      <section class="panel dispatch-settings">
        <header class="panel-header"><h2 class="panel-title">全校调度与预测参数</h2><span>{{ auth.role === 'ADM' ? '管理员维护' : '只读 · 管理员可修改' }}</span></header>
        <form class="panel-body" @submit.prevent="save('dispatch')">
          <p v-if="dispatchError" role="alert" class="form-failure">{{ dispatchError }}</p>
          <fieldset v-else-if="dispatch.expected_version" :disabled="Boolean(saving) || auth.role !== 'ADM'">
            <section v-for="group in dispatchGroups" :key="group.title" class="parameter-group full-row"><h3>{{ group.title }}</h3><div class="parameter-fields"><label v-for="field in group.fields" :key="field.key">{{ field.label }}<input v-model.number="dispatch[field.key]" type="number" :min="field.min" :max="field.max" required :step="field.step" /></label></div></section>
            <p class="full-row form-note">路线评分在调拨数量相同的候选路线间比较；新参数只影响后续建议与预测批次，不改写历史记录。</p>
            <template v-if="auth.role === 'ADM'"><label class="full-row">修改参数的原因<textarea v-model="dispatch.reason" required maxlength="500" rows="2" /></label><button class="btn btn-primary full-row" type="submit">保存全部参数</button></template>
          </fieldset>
          <p v-if="failures.dispatch" role="alert" class="form-failure">{{ failures.dispatch }}</p><p v-if="result.dispatch" role="status">{{ result.dispatch }}</p>
        </form>
      </section>
    </DataState>
  </div>
</template>

<style scoped>
.settings-selector { display: flex; align-items: center; flex-wrap: wrap; gap: 10px 14px; padding: 12px 16px; margin-bottom: 14px; }
.settings-selector a { color: var(--accent); text-decoration: underline; }
.settings-columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr); gap: 14px; align-items: stretch; }
.settings-card { display: flex; flex-direction: column; }
.settings-card .panel-body { flex: 1; }
.dispatch-settings { margin-top: 14px; }
fieldset { min-width: 0; border: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
label { display: grid; gap: 5px; color: var(--text-soft); font-size: 13px; font-weight: 550; }
input, select, textarea { width: 100%; min-height: 38px; padding: 7px 9px; color: var(--text); background: var(--surface-soft); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); color-scheme: dark; }
.settings-selector select { width: min(100%, 260px); }
textarea { resize: vertical; }
.full-row { grid-column: 1 / -1; }
button.full-row { justify-self: start; }
.form-note { color: var(--text-soft); font-size: 12px; line-height: 1.6; }
.panel-body > p { margin-top: 10px; }
.form-failure { color: var(--red); }
.inventory-snapshot { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.inventory-snapshot > div { padding: 10px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.inventory-snapshot span, .inventory-snapshot strong { display: block; }
.inventory-snapshot span { color: var(--muted); font-size: 10px; }
.inventory-snapshot strong { margin-top: 5px; color: var(--accent); font-family: var(--mono); font-size: 14px; }
.inventory-snapshot strong.negative { color: var(--amber); }
.parameter-group { padding: 12px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.parameter-group h3 { margin-bottom: 10px; color: var(--text); font-size: 13px; font-weight: 550; }
.parameter-fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 900px) { .parameter-fields { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { .settings-columns { grid-template-columns: 1fr; align-items: start; } }
@media (max-width: 560px) { .parameter-fields, .inventory-snapshot { grid-template-columns: 1fr; } }
</style>
