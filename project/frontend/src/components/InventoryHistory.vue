<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { api } from '@/services/api'
import { errorText, formatDate, siteId, siteName } from '@/utils/domain'
import { sourceNames } from '@/utils/siteMeasurement'
import type { Site } from '@/types'
import DataState from './DataState.vue'
import TrendChart from './TrendChart.vue'

const props = defineProps<{ sites: Site[] }>()
interface LedgerPoint {
  id: string
  occurred_at: string
  entry_type: string
  source_label: string
  before_quantity: number
  after_quantity: number
  delta: number
  reason: string | null
  workorder_id: string | null
}
interface InventoryHistoryResponse { items: LedgerPoint[]; truncated: boolean }

const labelsByEvent: Record<string, string> = {
  SEED: '初始库存', SITE_INITIAL: '站点初始化', TRANSFER_ACCEPTANCE: '调拨验收',
  BUSINESS_CALIBRATION: '库存校准', POST_ACCEPTANCE_CORRECTION: '验收后库存更正',
  SIMULATION_SET: '仿真设置', SIMULATION_DELTA: '仿真变更', REPLAY_SET: '回放设置', REPLAY_DELTA: '回放变更',
}
const timeFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
const campusToday = Date.now() + 8 * 3_600_000
const start = ref(new Date(campusToday - 6 * 86_400_000).toISOString().slice(0, 10))
const end = ref(new Date(campusToday).toISOString().slice(0, 10))
const id = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<InventoryHistoryResponse | null>(null)
const loadedRange = ref('')
let controller: AbortController | undefined

const points = computed(() => result.value?.items ?? [])
const labels = computed(() => points.value.map((point) => timeFormat.format(new Date(point.occurred_at))))
const keys = computed(() => points.value.map((point) => point.id))
const series = computed(() => Object.keys(sourceNames)
  .filter((source) => points.value.some((point) => point.source_label === source))
  .map((source) => ({
    name: sourceNames[source],
    data: points.value.map((point) => point.source_label === source ? point.after_quantity : null),
    step: 'end' as const,
  })))

function clearResult() {
  controller?.abort()
  loading.value = false
  result.value = null
  error.value = ''
}

watch(() => props.sites, (sites) => {
  if (!sites.some((site) => String(siteId(site)) === id.value)) id.value = sites.length ? String(siteId(sites[0])) : ''
}, { immediate: true })
watch([start, end, id], clearResult, { flush: 'sync' })
onBeforeUnmount(() => controller?.abort())

async function loadHistory() {
  clearResult()
  if (!id.value || !start.value || !end.value || start.value > end.value) {
    error.value = '请选择站点和有效的起止日期'
    return
  }
  const request = new AbortController()
  controller = request
  loading.value = true
  try {
    const data = await api.siteInventoryHistory<InventoryHistoryResponse>(id.value, start.value, end.value, request.signal)
    if (request.signal.aborted) return
    loadedRange.value = `${start.value} 至 ${end.value}`
    result.value = data
  } catch (reason) {
    if (!request.signal.aborted) error.value = errorText(reason)
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}
</script>

<template>
  <details class="inventory-history">
    <summary>按站点查历史台账</summary>
    <form class="history-filter" aria-label="库存历史查询" @submit.prevent="loadHistory">
      <div><label for="history-site">站点</label><select id="history-site" v-model="id" required><option v-for="site in sites" :key="siteId(site)" :value="String(siteId(site))">{{ siteName(site) }}</option></select></div>
      <div><label for="history-start">起始日期</label><input id="history-start" v-model="start" type="date" required /></div>
      <div><label for="history-end">结束日期</label><input id="history-end" v-model="end" type="date" required :min="start" /></div>
      <button class="btn btn-primary" type="submit" :disabled="loading || !id">查询台账</button>
    </form>
    <p class="history-note">按北京时间查询，最多 90 天。每个点显示事件发生后的库存。</p>
    <div aria-live="polite">
      <DataState v-if="loading || error || result" :loading="loading" :error="error" :empty="Boolean(result && !points.length)"
        empty-title="所选日期内没有台账事件" empty-text="该区间没有可绘制的变更记录。" @retry="loadHistory">
        <p class="history-note">{{ loadedRange }} · {{ points.length }} 条<span v-if="result?.truncated">，仅显示最近 200 条。缩短日期可查看更早记录</span></p>
        <TrendChart :labels="labels" :point-keys="keys" :series="series" :height="180" />
        <details class="history-events">
          <summary>查看库存变更明细</summary>
          <ul aria-label="库存变更明细">
            <li v-for="point in points" :key="point.id">
              <strong>{{ formatDate(point.occurred_at) }} · {{ labelsByEvent[point.entry_type] || point.entry_type }}</strong>
              <span>{{ sourceNames[point.source_label] }} · {{ point.before_quantity }} → {{ point.after_quantity }} 辆（{{ point.delta > 0 ? '+' : '' }}{{ point.delta }}）</span>
              <span v-if="point.reason">{{ point.reason }}</span>
              <RouterLink v-if="point.workorder_id" :to="{ path: '/dispatch', query: { tab: 'workorders', order: point.workorder_id } }">查看关联工单</RouterLink>
            </li>
          </ul>
        </details>
      </DataState>
    </div>
  </details>
</template>

<style scoped>
.inventory-history { border-top: 1px solid var(--line); }
summary { cursor: pointer; padding-block: 10px; font-weight: 600; }
.history-filter { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 8px 12px; }
.history-filter > div { display: grid; gap: 4px; font-size: 12px; }
.history-filter :is(select, input) { min-height: 36px; max-width: 100%; padding: 4px 8px; color: var(--text); background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); color-scheme: dark; }
.history-note { margin-block: 8px; color: var(--text-soft); font-size: 12px; }
.history-events ul { display: grid; gap: 6px; list-style: none; padding: 0; }
.history-events li { display: grid; gap: 3px; padding: 8px; border: 1px solid var(--line); border-radius: var(--radius-xs); overflow-wrap: anywhere; }
.history-events a { color: var(--accent); text-decoration: underline; }
</style>
