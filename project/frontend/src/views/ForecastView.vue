<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, ArrowDownRight, ArrowUpRight, CalendarClock, Clock3, Database, RefreshCw, Waves } from 'lucide-vue-next'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { useDemoStore } from '@/stores/demo'
import type { ForecastPoint, UnknownRecord } from '@/types'
import { displayLabel, asText, errorText, firstValue, formatDate, inventoryOf, qualityOf, siteId, siteName, sourceOf, statusTone } from '@/utils/domain'
import { forecastHorizon, forecastInflow, forecastInventory, forecastLabel, forecastNet, forecastOutflow } from '@/utils/forecast'
import PageMetrics from '@/components/PageMetrics.vue'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import TrendChart from '@/components/TrendChart.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'
import AnimatedNumber from '@/components/AnimatedNumber.vue'
import ForecastNetwork from '@/components/ForecastNetwork.vue'

const demo = useDemoStore()
const auth = useAuthStore()
const sampleMode = ref(false)
const generating = ref(false)
const generationNotice = ref('')
const generationError = ref('')
const canGenerate = computed(() => !sampleMode.value && ['DISP', 'AI'].includes(auth.role) && ['DEV', 'TEST'].includes(auth.environment))
let disposed = false
const sites = computed(() => sampleMode.value ? demo.sites : demo.dashboard?.sites || [])
const routes = computed(() => (sampleMode.value ? demo.snapshot?.dashboard.routes : demo.dashboard?.routes) || [])
const selectedSiteId = ref('')
const selectedSite = computed(() => sites.value.find((site) => String(siteId(site)) === selectedSiteId.value) || null)
const points = computed(() => sampleMode.value ? demo.forecastsFor(selectedSiteId.value) : selectedSite.value?.forecasts || [])
const runtimeEvaluation = ref<UnknownRecord | null>(null)
const evaluation = computed(() => sampleMode.value ? demo.forecastEvaluation(selectedSiteId.value) : runtimeEvaluation.value)
let evaluationRequest = 0
const viewMode = ref<'compare' | '5' | '15' | '30'>('compare')
const history = ref<ForecastPoint[]>([])
const historyError = ref('')
const loading = computed(() => demo.loading)
const error = computed(() => demo.error)
const sortedPoints = computed(() => [...points.value].sort((a, b) => {
  const timeA = new Date(String(firstValue(a, ['target_at', 'target_time', 'forecast_time']) || '')).getTime()
  const timeB = new Date(String(firstValue(b, ['target_at', 'target_time', 'forecast_time']) || '')).getTime()
  if (Number.isFinite(timeA) && Number.isFinite(timeB) && timeA !== timeB) return timeA - timeB
  return forecastHorizon(a) - forecastHorizon(b)
}))
const windowPoints = computed(() => [5, 15, 30].map((horizon) => ({ horizon, point: sortedPoints.value.filter((point) => forecastHorizon(point) === horizon).at(-1) || null })))
const forecastMetrics = computed(() => {
  const covered = sites.value.filter((site) =>
    (sampleMode.value ? demo.forecastsFor(siteId(site)) : site.forecasts || []).some((point) => forecastInventory(point) !== null),
  ).length
  const availableWindows = windowPoints.value.filter(({ point }) => point && forecastInventory(point) !== null).length
  return [
    { label: '预测覆盖', value: covered, unit: '站', note: `共 ${sites.value.length} 个站点`, icon: Waves },
    { label: '本站可用时间窗', value: `${availableWindows} / 3`, note: '5、15、30 分钟', icon: CalendarClock, tone: availableWindows ? 'good' : 'warn' },
    { label: '本站台账库存', value: selectedSite.value ? inventoryOf(selectedSite.value) : null, unit: '辆', icon: Database },
  ]
})
const latestBatch = computed(() => String(firstValue(sortedPoints.value[0] || {}, ['generated_at', 'created_at']) || ''))
const windowHistory = computed(() => {
  if (sampleMode.value) return demo.forecastSamplesFor(selectedSiteId.value)
    .filter((point) => forecastHorizon(point) === Number(viewMode.value))
    .sort((left, right) => String(left.target_time ?? '').localeCompare(String(right.target_time ?? '')))
  return history.value.length ? history.value : sortedPoints.value.filter((point) => forecastHorizon(point) === Number(viewMode.value))
})
const chartContext = computed(() => [selectedSiteId.value, sampleMode.value, viewMode.value].join(':'))
const chartKeys = computed(() => viewMode.value === 'compare' ? ['5', '15', '30'] : windowHistory.value.map((point, index) => String(point.id || index)))
const chartLabels = computed(() => {
  if (viewMode.value === 'compare') return windowPoints.value.map(({ horizon }) => `${horizon} 分钟`)
  return windowHistory.value.map((point) => shortTime(String(firstValue(point, ['target_at', 'target_time', 'forecast_time']) || forecastLabel(point))))
})
const chartSeries = computed(() => {
  const values = viewMode.value === 'compare'
    ? windowPoints.value.map(({ point }) => point ? forecastInventory(point) : null)
    : windowHistory.value.map(forecastInventory)
  const current = selectedSite.value ? inventoryOf(selectedSite.value) : null
  const prediction = { name: '推算库存', data: values, color: '#47ddb0', valueLabels: values.length <= 4 }
  return current === null ? [prediction] : [prediction, { name: '当前库存参考', data: values.map(() => current), color: '#a1acc0', dashed: true }]
})
const chartHasValues = computed(() => chartSeries.value[0].data.some((value) => value !== null))
const firstPoint = computed(() => sortedPoints.value[0] || null)
const unavailableCount = computed(() => points.value.filter((point) => forecastInventory(point) === null || ['FAILED', 'UNAVAILABLE', 'DEGRADED'].includes(String(point.status || '').toUpperCase())).length)

function shortTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(date)
}

watch([chartContext, latestBatch], ([context], previous, cleanup) => {
  if (context !== previous?.[0]) history.value = []
  historyError.value = ''
  if (viewMode.value === 'compare' || sampleMode.value || !selectedSiteId.value) return
  const request = new AbortController()
  cleanup(() => request.abort())
  void api.forecastHistory(selectedSiteId.value, Number(viewMode.value), request.signal).then((response) => {
    if (!request.signal.aborted) history.value = response.items
  }).catch((reason) => {
    if (!request.signal.aborted) historyError.value = errorText(reason)
  })
}, { immediate: true })

async function loadEvaluation() {
  const serial = ++evaluationRequest
  if (sampleMode.value || !selectedSiteId.value) return
  try {
    const value = await api.forecastEvaluation(selectedSiteId.value)
    if (serial === evaluationRequest) runtimeEvaluation.value = value as UnknownRecord
  } catch {
    if (serial === evaluationRequest) runtimeEvaluation.value = null
  }
}

async function loadForecast() {
  await Promise.all([demo.refresh(), loadEvaluation()])
}

async function generateForecast() {
  if (!canGenerate.value || generating.value || !selectedSiteId.value) return
  generating.value = true
  generationNotice.value = ''
  generationError.value = ''
  try {
    const batch = await api.generateForecast(selectedSiteId.value)
    if (disposed) return
    await loadForecast()
    generationNotice.value = `已生成三窗预测 · ${formatDate(batch.generated_at)}`
  } catch (reason) {
    generationError.value = errorText(reason)
  } finally {
    generating.value = false
  }
}

watch(sites, (items) => {
  if (!items.some((site) => String(siteId(site)) === selectedSiteId.value)) selectedSiteId.value = items.length ? String(siteId(items[0])) : ''
}, { immediate: true })

watch([selectedSiteId, sampleMode], () => {
  generationNotice.value = ''
  generationError.value = ''
  runtimeEvaluation.value = null
  void loadEvaluation()
}, { immediate: true })

onMounted(() => demo.start(true))
onBeforeUnmount(() => {
  disposed = true
  evaluationRequest += 1
  demo.stop()
})
</script>

<template>
  <div class="page forecast-page">
    <ForecastNetwork :sites="sites" :routes="routes" :selected-id="selectedSiteId" :disabled="generating" @select="selectedSiteId = $event">
      <template #empty>
        <DataState :loading="loading" :error="sampleMode ? '' : error" empty empty-title="暂无站点可绘制" empty-text="可刷新预测数据或查看演示样例。" @retry="loadForecast" />
      </template>
    </ForecastNetwork>
    <header class="page-header forecast-controls">
      <div class="page-heading">
        <h2>站点预测</h2>
        <p>{{ sampleMode ? '当前使用演示数据。可切换站点查看三窗走势。' : '查看站点在 5、15、30 分钟后的推算库存。运行预测使用规则基线。' }}</p>
      </div>
      <div class="page-actions">
        <el-select v-model="selectedSiteId" class="site-selector" aria-label="选择预测站点" placeholder="选择站点" :disabled="generating" filterable><el-option v-for="site in sites" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select>
        <button v-if="canGenerate" class="btn btn-primary" :disabled="generating || !selectedSiteId" @click="generateForecast">{{ generating ? '生成中…' : '生成预测' }}</button>
        <button class="btn" :aria-pressed="sampleMode" :disabled="generating" @click="sampleMode = !sampleMode">{{ sampleMode ? '返回运行数据' : '查看演示样例' }}</button>
        <button class="btn" :disabled="loading || generating" @click="loadForecast"><RefreshCw />刷新预测</button>
      </div>
    </header>
    <div v-if="sites.length && error && !sampleMode" class="error-banner forecast-error"><AlertCircle /><span>刷新失败：{{ error }}</span></div>
    <p v-if="generationNotice" role="status" class="forecast-notice">{{ generationNotice }}</p>
    <div v-if="generationError" class="error-banner forecast-error" role="alert"><AlertCircle /><span>{{ generationError }}</span></div>
    <template v-if="selectedSiteId">
      <PageMetrics :label="sampleMode ? '演示预测概况' : '运行预测概况'" :items="forecastMetrics" />
      <section class="panel forecast-chart-panel">
        <div class="panel-header forecast-chart-header">
          <div><h2 class="panel-title"><Waves aria-hidden="true" />{{ selectedSite ? siteName(selectedSite) : '站点' }} · {{ viewMode === 'compare' ? '三窗库存走势' : `${viewMode} 分钟预测趋势` }}</h2>
            <p class="chart-caption">{{ sampleMode ? '模型演示样例' : latestBatch ? `规则基线 · ${formatDate(latestBatch)}` : '规则基线 · 尚无已保存批次' }}</p>
          </div>
          <div class="segmented" role="group" aria-label="预测时间窗"><button type="button" :aria-pressed="viewMode === 'compare'" :class="{ active: viewMode === 'compare' }" @click="viewMode = 'compare'">三窗对比</button><button v-for="horizon in [5, 15, 30]" :key="horizon" type="button" :aria-pressed="viewMode === String(horizon)" :class="{ active: viewMode === String(horizon) }" @click="viewMode = String(horizon) as '5' | '15' | '30'">{{ horizon }} 分钟</button></div>
        </div>
        <div class="forecast-chart-body">
          <p v-if="historyError" class="chart-caption" role="status">历史趋势暂不可用。{{ historyError }}</p>
          <DataState :empty="!chartHasValues" empty-title="当前时间窗没有数据" :empty-text="canGenerate && !points.length ? '点击「生成预测」可保存首批结果。' : '可切换站点、窗口或演示样例。'"><TrendChart :labels="chartLabels" :point-keys="chartKeys" :series="chartSeries" :transition-key="chartContext" :height="312" showcase /></DataState>
        </div>
        <div class="chart-footnote"><span>{{ viewMode === 'compare' ? '曲线为推算库存，虚线为当前库存参照，缺测处断开。' : '横轴为预测目标时间，按历史批次顺序展示。' }}</span><span>单位 辆 · 北京时间</span></div>
      </section>
      <section class="window-grid">
        <button v-for="item in windowPoints" :key="item.horizon" type="button" class="window-card" :aria-pressed="viewMode === String(item.horizon)" :class="{ unavailable: !item.point || forecastInventory(item.point) === null }" @click="viewMode = String(item.horizon) as '5' | '15' | '30'">
          <div class="window-top"><span>{{ item.horizon }} 分钟后</span><SourceTag v-if="item.point" :source="sourceOf(item.point)" compact /><StatusBadge v-else label="缺测" /></div>
          <template v-if="item.point">
            <strong class="window-value"><AnimatedNumber :value="forecastInventory(item.point)" placeholder="缺测" /><small>辆</small></strong>
            <div class="window-flow"><span :class="forecastNet(item.point) >= 0 ? 'positive' : 'negative'"><ArrowUpRight v-if="forecastNet(item.point) >= 0" /><ArrowDownRight v-else />{{ forecastNet(item.point) > 0 ? '+' : '' }}{{ forecastNet(item.point) }} 辆</span><small>净流入 − 净流出</small></div>
            <div class="window-time"><Clock3 />{{ formatDate(firstValue(item.point, ['target_at', 'target_time', 'forecast_time'])) }}</div>
          </template>
          <div v-else class="window-unavailable">预测不可用<small>未以 0 代替缺失结果</small></div>
        </button>
      </section>

      <div class="forecast-lower-grid">
        <section class="panel forecast-records">
          <div class="panel-header"><div class="panel-title"><Database />逐点预测记录</div><span class="panel-subtitle">{{ points.length }} 条</span></div>
          <div class="forecast-table-wrap"><table><thead><tr><th>时间窗</th><th>目标时间</th><th>净流入</th><th>净流出</th><th>推算库存</th><th>来源 / 状态</th></tr></thead><tbody><tr v-for="(point, index) in sortedPoints" :key="String(point.id || index)"><td>{{ forecastLabel(point) }}</td><td class="mono">{{ formatDate(firstValue(point, ['target_at', 'target_time', 'forecast_time'])) }}</td><td>{{ forecastInflow(point) ?? '未测量' }}</td><td>{{ forecastOutflow(point) ?? '未测量' }}</td><td class="forecast-stock">{{ forecastInventory(point) ?? '未测量' }}</td><td><div class="source-cell"><SourceTag :source="sourceOf(point)" compact /><StatusBadge :label="asText(point.status, 'PROTOTYPE')" :tone="statusTone(point.status)" /></div></td></tr></tbody></table><div v-if="!points.length && !loading" class="small-empty">暂无逐点记录</div></div>
        </section>
        <aside class="forecast-meta">
          <AiAdvicePanel v-if="!sampleMode && selectedSiteId" scope="forecast" :item-id="selectedSiteId" title="AI 预测解读" />
          <section class="panel"><div class="panel-header"><div class="panel-title"><CalendarClock />输入与版本</div></div><div class="forecast-meta-body"><dl><div><dt>生成时间</dt><dd>{{ formatDate(firstValue(firstPoint || {}, ['generated_at', 'created_at'])) }}</dd></div><div><dt>输入截止</dt><dd>{{ formatDate(firstValue(firstPoint || {}, ['input_cutoff', 'input_snapshot_at', 'as_of'])) }}</dd></div><div><dt>基线 / 模型版本</dt><dd>{{ asText(firstValue(firstPoint || {}, ['baseline_version', 'model_version', 'version'])) }}</dd></div><div><dt>数据质量</dt><dd>{{ firstPoint ? displayLabel(qualityOf(firstPoint)) : '未测量' }}</dd></div><div><dt>不可用 / 降级记录</dt><dd :class="{ amber: unavailableCount }">{{ unavailableCount }} 条</dd></div></dl><JsonBlock title="输入快照与质量记录" :value="firstValue(firstPoint || {}, ['input_snapshot', 'quality', 'metadata']) || {}" /></div></section>
          <div class="warning-banner"><AlertCircle /><span>评估按时间先后切分并与历史均值同集比较。当前结果仍待验证。</span></div>
          <JsonBlock v-if="evaluation" title="时间切分与同集基线评估" :value="evaluation" />
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.forecast-controls { margin-top: 20px; }
.forecast-controls h2 { font-size: clamp(20px, 2vw, 26px); font-weight: 650; }
.forecast-chart-panel { display: flex; flex-direction: column; }
.forecast-chart-body { flex: 1; }
.window-card { text-align: start; color: inherit; }
.window-card[aria-pressed='true'] { border-color: var(--accent-line); }
.site-selector { width: 180px; }
.forecast-error { margin-bottom: 14px; }
.forecast-notice { color: var(--accent); font-size: 13px; margin-bottom: 12px; }
.window-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 12px; }
.window-card { padding: 12px 15px; cursor: pointer; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-sm); transition: transform 160ms var(--ease-out); }
.window-card:hover { transform: translateY(-2px); }
.window-card:hover { border-color: rgba(71,221,176,.25); }
.window-card.unavailable { color: var(--text-soft); }
.window-top { display: flex; align-items: center; justify-content: space-between; }
.window-top > span:first-child { color: var(--accent); font-family: var(--mono); font-size: 12px; }
.window-top small { color: var(--muted); font-size: 8px; }
.window-value { display: block; margin-top: 8px; font-family: var(--mono); font-size: 28px; font-weight: 500; }
.window-value small { margin-left: 6px; color: var(--muted); font-family: inherit; font-size: 10px; }
.window-flow { display: flex; align-items: center; gap: 10px; margin-top: 9px; }
.window-flow > span { display: flex; align-items: center; gap: 3px; font-family: var(--mono); font-size: 10px; }
.window-flow svg { width: 12px; }
.window-flow .positive { color: var(--accent); }
.window-flow .negative { color: var(--red); }
.window-flow > small { color: var(--muted); font-size: 8px; }
.window-time { display: flex; align-items: center; gap: 5px; margin-top: 14px; padding-top: 10px; color: var(--muted); font-family: var(--mono); font-size: 8px; border-top: 1px solid var(--line); }
.window-time svg { width: 11px; }
.window-unavailable { margin-top: 18px; color: var(--amber); font-size: 18px; }
.window-unavailable small { display: block; margin-top: 8px; color: var(--muted); font-size: 9px; }
.forecast-chart-header { flex-wrap: wrap; gap: 10px 16px; }
.forecast-chart-header .panel-title { font-size: 17px; }
.chart-caption { margin: 5px 0 0; color: var(--text-soft); font-size: 12px; }
.forecast-chart-body { padding: 12px 12px 2px; }
.chart-footnote { display: flex; gap: 12px; padding: 12px 16px; color: var(--text-soft); font-size: 12px; border-top: 1px solid var(--line); }
.chart-footnote span { display: flex; align-items: center; gap: 5px; }
.chart-footnote span:last-child { margin-left: auto; }
.forecast-lower-grid { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; margin-top: 16px; align-items: start; }
.forecast-table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 10px; white-space: nowrap; }
th { padding: 10px 13px; color: var(--muted); font-size: 8px; font-weight: 500; text-align: left; background: var(--surface-soft); border-bottom: 1px solid var(--line); }
td { padding: 12px 13px; color: var(--text-soft); border-bottom: 1px solid var(--line); }
.forecast-stock { color: var(--accent); font-family: var(--mono); font-size: 13px; }
.source-cell { display: flex; gap: 5px; }
.forecast-meta { display: grid; gap: 12px; align-items: start; }
.forecast-meta-body { padding: 13px; }
dl { margin: 0 0 13px; }
dl > div { padding: 9px 0; border-bottom: 1px solid var(--line); }
dt { color: var(--muted); font-size: 8px; }
dd { margin: 4px 0 0; overflow-wrap: anywhere; color: var(--text-soft); font-family: var(--mono); font-size: 9px; }
.small-empty { padding: 25px; color: var(--muted); font-size: 10px; text-align: center; }
@media (max-width: 1000px) { .forecast-lower-grid { grid-template-columns: 1fr; } .forecast-meta { grid-template-columns: 1fr 1fr; } }
@media (max-width: 650px) { .window-grid { gap: 7px; } .window-card { padding: 12px 10px; } .window-value { font-size: 24px; } .window-flow > small, .window-time { display: none; } .forecast-chart-panel .panel-header { align-items: flex-start; flex-direction: column; } .forecast-chart-panel .segmented { width: 100%; } .forecast-chart-panel .segmented button { flex: 1; padding: 0 6px; } .chart-footnote { flex-wrap: wrap; gap: 8px; } .chart-footnote span:last-child { margin-left: 0; } .forecast-meta { grid-template-columns: 1fr; } }
@media (max-width: 420px) { .window-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
