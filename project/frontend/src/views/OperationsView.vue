<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Activity, AlertCircle, BarChart3, Braces, Clock3, FileClock, Gauge, RefreshCw, ScrollText, ShieldCheck } from 'lucide-vue-next'
import { api, listFrom } from '@/services/api'
import type { UnknownRecord } from '@/types'
import { displayLabel, asRecord, asText, errorText, firstValue, formatDate, optionalNumber, statusTone } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import TrendChart from '@/components/TrendChart.vue'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'

const source = ref('SIMULATED')
const rawReport = ref<UnknownRecord>({})
const operations = ref<UnknownRecord>({})
const sampleLogs = ref<UnknownRecord>({})
const report = computed(() => ({ ...rawReport.value, groups: listFrom<UnknownRecord>(rawReport.value, ['groups']).filter((group) => source.value === 'ALL' || source.value === group.source_label) }))
const loading = ref(false)
const error = ref('')
const logTab = ref<'technical' | 'business' | 'audit'>('audit')

const monitorDefinitions = [
  { code: 'API_AVAILABILITY', label: '接口可用性', aliases: ['API_HEALTH', 'API_UP'] },
  { code: 'TASK_BACKLOG', label: '任务积压', aliases: ['QUEUE_BACKLOG', 'TASK_QUEUE'] },
  { code: 'CAMERA_ONLINE', label: '摄像头在线', aliases: ['CAMERA_STATUS', 'CAMERA_HEALTH'] },
  { code: 'CAPTURE_FAILURES', label: '抓拍失败', aliases: ['CAPTURE_FAILED', 'SNAPSHOT_FAILURES'] },
  { code: 'RECOGNITION_LATENCY', label: '识别耗时', aliases: ['INFERENCE_LATENCY', 'MODEL_LATENCY'] },
  { code: 'LOW_CONFIDENCE', label: '低置信度', aliases: ['LOW_CONFIDENCE_COUNT'] },
  { code: 'FORECAST_FAILURES', label: '预测失败', aliases: ['FORECAST_FAILED', 'PREDICTION_FAILURES'] },
  { code: 'WORKORDER_FAILURES', label: '工单创建失败', aliases: ['WORKORDER_CREATE_FAILED', 'OA_FAILURES'] },
  { code: 'REALTIME_CONNECTION', label: '实时连接状态', aliases: ['WEBSOCKET_STATUS', 'REALTIME_STATUS'] },
]

const reportRows = computed<UnknownRecord[]>(() => report.value.groups.map((group) => {
  const counts = asRecord(group.record_counts)
  return { source_label: group.source_label, environment_kind: group.environment_kind, current_inventory_quantity: group.current_inventory_quantity, workorders: counts.workorders, inventory_ledger: counts.inventory_ledger, acceptances: counts.acceptances, observations: counts.observations }
}))
const reportColumns = { source_label: '来源', environment_kind: '运行域', current_inventory_quantity: '库存（辆）', workorders: '工单', inventory_ledger: '库存台账', acceptances: '验收记录', observations: '观测' }
const reportMetrics = computed(() => {
  const group = source.value !== 'ALL' && reportRows.value[0]
  return group ? [
    { label: '库存', value: optionalNumber(group.current_inventory_quantity), unit: '辆', icon: Gauge, tone: 'good' },
    { label: '工单', value: optionalNumber(group.workorders), unit: '单', icon: FileClock },
    { label: '库存台账', value: optionalNumber(group.inventory_ledger), unit: '条', icon: ScrollText },
    { label: '验收记录', value: optionalNumber(group.acceptances), unit: '条', icon: ShieldCheck },
    { label: '观测', value: optionalNumber(group.observations), unit: '条', icon: Activity },
  ] : []
})
const reportActivity = [
  { key: 'workorders', label: '工单', color: '#79d6f4' },
  { key: 'acceptances', label: '验收', color: '#47ddb0' },
  { key: 'observations', label: '观测', color: '#a8a3e2' },
]
const reportChartLabels = computed(() => reportRows.value.map((row) => displayLabel(row.source_label)))
const reportChartSeries = computed(() => reportActivity.map(({ key, label, color }) => ({
  name: label, color, kind: 'bar' as const, valueLabels: true, data: reportRows.value.map((row) => optionalNumber(row[key])),
})))
const metrics = computed<UnknownRecord[]>(() => {
  const raw = firstValue(operations.value, ['items', 'metrics', 'monitors', 'monitoring'])
  if (Array.isArray(raw)) return raw.map(asRecord)
  return Object.entries(asRecord(raw)).map(([code, value]) => ({ code, ...asRecord(value), ...(typeof value !== 'object' ? { value } : {}) }))
})
const monitorRows = computed(() => monitorDefinitions.map((definition, index) => {
  const record = metrics.value.find((item) => {
    const code = asText(firstValue(item, ['code', 'key', 'metric', 'name', 'id']), '').toUpperCase()
    return [`MON-${String(index + 1).padStart(2, '0')}`, definition.code, ...definition.aliases].includes(code)
  }) || {}
  return { ...definition, record }
}))
const logRows = computed(() => {
  const keys = logTab.value === 'technical' ? ['technical_logs', 'tech_logs'] : logTab.value === 'business' ? ['business_logs', 'events'] : ['audits', 'audit_logs', 'audit']
  return listFrom<UnknownRecord>(firstValue(sampleLogs.value, keys) || [], keys)
})

function cellText(value: unknown) {
  if (value === null || value === undefined || value === '') return '未测量'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function metricValue(record: UnknownRecord) {
  return asText(firstValue(record, ['value', 'current_value', 'count', 'total', 'latency_ms']), 'NOT_MEASURED')
}

async function loadAll() {
  if (loading.value) return
  loading.value = true
  const [reports, metrics] = await Promise.allSettled([api.reports(), api.operations()] as const)
  if (reports.status === 'fulfilled') rawReport.value = reports.value
  if (metrics.status === 'fulfilled') operations.value = metrics.value
  error.value = [reports, metrics].flatMap((result) => result.status === 'rejected' ? [errorText(result.reason)] : []).join('；')
  loading.value = false
}

onMounted(() => {
  void loadAll()
  void api.demoSnapshot().then((snapshot) => { sampleLogs.value = snapshot.operations || {} }).catch(() => { sampleLogs.value = {} })
})
</script>

<template>
  <div class="page operations-page">
    <PageHeader eyebrow="运营检查" title="报表与运行">
      <template #actions><button class="btn" :disabled="loading" @click="loadAll"><RefreshCw />刷新运行快照</button></template>
    </PageHeader>

    <section class="panel report-panel">
      <div class="panel-header report-controls"><div class="panel-title"><BarChart3 />分来源业务报表</div><div class="source-filter segmented"><button v-for="item in ['REAL', 'SIMULATED', 'REPLAY', 'ALL']" :key="item" :class="{ active: source === item }" @click="source = item">{{ item === 'ALL' ? '全部来源' : displayLabel(item) }}</button></div></div>
      <div v-if="source === 'ALL'" class="warning-banner cross-source"><AlertCircle /><span>授权真实、仿真和回放按来源分别展示。</span></div>
      <DataState :loading="loading" :error="error" @retry="loadAll">
        <PageMetrics v-if="reportMetrics.length" class="report-metrics" :label="`${displayLabel(source)}报表汇总`" :items="reportMetrics" />
        <figure v-if="source === 'ALL' && reportChartSeries.some(({ data }) => data.some((value) => value !== null))" class="report-chart">
          <figcaption>按来源对比业务记录数</figcaption>
          <TrendChart :labels="reportChartLabels" :series="reportChartSeries" unit="条" :height="200" compact />
        </figure>
        <div v-if="reportRows.length" class="report-table-wrap"><table><thead><tr><th v-for="(label, column) in reportColumns" :key="column" scope="col">{{ label }}</th></tr></thead><tbody><tr v-for="row in reportRows" :key="String(row.source_label)"><td v-for="(_, column) in reportColumns" :key="column"><SourceTag v-if="column === 'source_label'" :source="row[column]" compact /><span v-else :class="{ mono: typeof row[column] === 'number' }">{{ cellText(row[column]) }}</span></td></tr></tbody></table></div>
        <div v-else class="report-empty"><div class="empty-state"><Braces /><strong>没有列表型报表记录</strong><p>当前来源下集中快照未提供可表格化记录；原始响应保留在下方，不补零。</p></div></div>
        <div class="report-raw"><JsonBlock title="报表原始记录" :value="report" /></div>
      </DataState>
    </section>

    <AiAdvicePanel scope="reports" :source="source === 'ALL' ? undefined : source" title="AI 报表解读" />

    <section class="operations-section">
      <div class="section-heading"><div><h2>九类关键运行监控</h2></div><div><Clock3 />{{ formatDate(operations.generated_at) }}</div></div>
      <div v-if="error" class="error-banner operations-error"><AlertCircle /><span>{{ error }}</span><button class="btn btn-sm" @click="loadAll">重试</button></div>
      <DataState :loading="loading && !Object.keys(operations).length">
        <div class="monitor-grid">
          <article v-for="(monitor, index) in monitorRows" :key="monitor.code" class="monitor-card">
            <div class="monitor-top"><span>指标 {{ String(index + 1).padStart(2, '0') }}</span><StatusBadge :label="asText(firstValue(monitor.record, ['status', 'state']), 'NOT_MEASURED')" :tone="statusTone(firstValue(monitor.record, ['status', 'state']))" /></div>
            <div class="monitor-name"><Activity /><span>{{ monitor.label }}</span></div>
            <strong class="monitor-value">{{ metricValue(monitor.record) }}<small>{{ asText(firstValue(monitor.record, ['unit', 'uom']), '') }}</small></strong>
            <div class="monitor-meta"><span>{{ monitor.label }}</span><span>{{ displayLabel(firstValue(monitor.record, ['threshold_status', 'approval_status']) ?? 'NOT_MEASURED') }}</span></div>
            <div class="monitor-time">最后采集：{{ formatDate(monitor.record.last_measured_at) }}</div>
          </article>
        </div>
      </DataState>
      <div class="monitor-note"><Gauge /><span>监控阈值等待审批，图中显示当前实测值。</span></div>
      <AiAdvicePanel scope="operations" title="AI 运行排查" />
    </section>

    <section class="panel logs-panel">
      <div class="panel-header logs-header"><div class="panel-title"><ScrollText />日志只读样例</div><div class="log-tabs segmented"><button :aria-pressed="logTab === 'technical'" :class="{ active: logTab === 'technical' }" @click="logTab = 'technical'">技术日志</button><button :aria-pressed="logTab === 'business'" :class="{ active: logTab === 'business' }" @click="logTab = 'business'">业务日志</button><button :aria-pressed="logTab === 'audit'" :class="{ active: logTab === 'audit' }" @click="logTab = 'audit'">独立审计</button></div></div>
      <div class="log-context"><ShieldCheck v-if="logTab === 'audit'" /><FileClock v-else /><span>{{ logTab === 'audit' ? '审计事实追加保留，覆盖操作者、对象、动作、前后状态、结果与关联编号。' : logTab === 'business' ? '业务日志记录领域事实，与技术诊断和独立审计分离。' : '技术日志用于故障定位，不展示秘密、个人课表、轨迹或原始敏感材料。' }}</span><strong>{{ logRows.length }} RECORDS</strong></div>
      <DataState :empty="!logRows.length" :empty-title="logTab === 'audit' ? '集中快照未提供审计记录' : '当前分类暂无日志'" empty-text="不以其他分类记录补位，保留空结果。">
        <div class="log-list"><div v-for="(row, index) in logRows" :key="String(firstValue(row, ['id', 'event_id', 'audit_id']) || index)" class="log-row"><span class="log-time">{{ formatDate(firstValue(row, ['created_at', 'timestamp', 'time'])) }}</span><StatusBadge :label="asText(firstValue(row, ['result', 'level', 'status']), 'RECORDED')" :tone="statusTone(firstValue(row, ['result', 'level', 'status']))" /><div class="log-message"><strong>{{ asText(firstValue(row, ['action', 'event', 'event_type', 'message', 'title']), '未命名记录') }}</strong><small>{{ asText(firstValue(row, ['actor_name', 'operator', 'actor', 'service', 'module']), 'NOT_MEASURED') }} · {{ asText(firstValue(row, ['object_id', 'resource_id', 'target']), '') }}</small></div><code>{{ asText(firstValue(row, ['correlation_id', 'request_id', 'trace_id']), '无关联编号') }}</code><JsonBlock title="查看" :value="row" /></div></div>
      </DataState>
    </section>
  </div>
</template>

<style scoped>
.report-panel { margin-bottom: 24px; }
.report-controls { flex-wrap: wrap; }
.source-filter button.active { color: var(--accent); }
.cross-source { margin: 12px 14px 0; }
.report-metrics { margin: 11px 12px; }
.report-chart { margin: 0; padding: 11px 14px 5px; border-bottom: 1px solid var(--line); }
.report-chart figcaption { font-size: 13px; color: var(--text-soft); }
.report-table-wrap { max-height: 450px; overflow: auto; }
table { width: 100%; border-collapse: collapse; white-space: nowrap; }
th { position: sticky; z-index: 1; top: 0; padding: 10px 13px; color: var(--muted); font-family: var(--mono); font-size: 8px; font-weight: 500; text-align: left; background: #0a1017; border-bottom: 1px solid var(--line); }
td { max-width: 260px; padding: 11px 13px; overflow: hidden; color: var(--text-soft); font-size: 10px; text-overflow: ellipsis; border-bottom: 1px solid var(--line); }
.report-raw { padding: 12px; }
.section-heading { display: flex; align-items: flex-end; justify-content: space-between; margin-bottom: 13px; }
.section-heading h2 { margin-top: 6px; font-size: 18px; font-weight: 540; }
.section-heading > div:last-child { display: flex; align-items: center; gap: 6px; color: var(--muted); font-family: var(--mono); font-size: 8px; }
.section-heading svg { width: 12px; }
.operations-error { margin-bottom: 12px; }
.operations-error .btn { margin-left: auto; }
.monitor-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
.monitor-card { padding: 14px 15px; background: rgba(13,19,27,.75); border: 1px solid var(--line); border-radius: 7px; }
.monitor-top { display: flex; align-items: center; justify-content: space-between; }
.monitor-top > span { color: #475663; font-family: var(--mono); font-size: 8px; }
.monitor-name { display: flex; align-items: center; gap: 7px; margin-top: 13px; color: var(--text-soft); font-size: 10px; }
.monitor-name svg { width: 13px; color: var(--accent); }
.monitor-value { display: block; margin-top: 8px; overflow: hidden; font-family: var(--mono); font-size: 24px; font-weight: 450; text-overflow: ellipsis; white-space: nowrap; }
.monitor-value small { margin-left: 5px; color: var(--muted); font-size: 9px; }
.monitor-meta { display: flex; justify-content: space-between; gap: 8px; margin-top: 11px; padding-top: 9px; border-top: 1px solid var(--line); }
.monitor-meta code { color: #53616e; font-family: var(--mono); font-size: 7px; }
.monitor-meta span { color: var(--amber); font-family: var(--mono); font-size: 7px; }
.monitor-time { margin-top: 7px; color: #45535f; font-size: 7px; }
.monitor-note { display: flex; align-items: center; gap: 8px; margin: 11px 0 24px; color: var(--muted); font-size: 9px; }
.monitor-note svg { width: 13px; color: var(--amber); }
.logs-header { flex-wrap: wrap; }
.log-context { display: flex; align-items: center; gap: 8px; padding: 10px 14px; color: var(--muted); font-size: 9px; background: var(--surface-soft); border-bottom: 1px solid var(--line); }
.log-context svg { flex-shrink: 0; width: 13px; color: var(--accent); }
.log-context span { flex: 1; }
.log-context strong { font-family: var(--mono); font-size: 8px; font-weight: 400; }
.log-row { display: grid; grid-template-columns: 150px auto minmax(180px, 1fr) minmax(120px, auto) 70px; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1px solid var(--line); }
.log-time { color: var(--muted); font-family: var(--mono); font-size: 8px; }
.log-message { min-width: 0; }
.log-message strong, .log-message small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.log-message strong { font-size: 10px; font-weight: 500; }
.log-message small { margin-top: 4px; color: var(--muted); font-size: 8px; }
.log-row > code { overflow: hidden; color: #52616e; font-family: var(--mono); font-size: 8px; text-overflow: ellipsis; white-space: nowrap; }
.log-row :deep(.json-block button) { padding: 6px; font-size: 8px; }

@media (max-width: 1000px) { .monitor-grid { grid-template-columns: repeat(2, 1fr); } .log-row { grid-template-columns: 120px auto minmax(160px, 1fr) 65px; } .log-row > code { display: none; } }
@media (max-width: 650px) { .source-filter { width: 100%; } .source-filter button { flex: 1; padding: 0 5px; } .monitor-grid { grid-template-columns: 1fr; } .section-heading { align-items: flex-start; flex-direction: column; gap: 8px; } .log-tabs { width: 100%; } .log-tabs button { flex: 1; padding: 0 6px; } .log-context strong { display: none; } .log-row { grid-template-columns: 1fr auto; gap: 7px; } .log-time { grid-column: 1; } .log-row > .status-badge { grid-column: 2; grid-row: 1; } .log-message { grid-column: 1 / -1; } .log-row > .json-block { grid-column: 1 / -1; } }
</style>
