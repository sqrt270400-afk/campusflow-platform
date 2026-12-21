<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, ArrowDownLeft, ArrowDownToLine, ArrowRight, ArrowUpRight, Check, ChevronDown, CircleParking, FlaskConical, Play, RefreshCw, RotateCcw, ShieldCheck, Trash2 } from 'lucide-vue-next'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { SimulationCase, Site } from '@/types'
import { asRecord, asText, errorText, firstValue, optionalNumber, siteId, siteLabelById, siteName } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import SourceTag from '@/components/SourceTag.vue'
import DataState from '@/components/DataState.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'

const auth = useAuthStore()
const cases = ref<SimulationCase[]>([])
const sites = ref<Site[]>([])
const loading = ref(true)
const casesError = ref('')
const sitesError = ref('')
const mode = ref<'replay' | 'custom'>('replay')
const replayBusy = ref('')
const injecting = ref(false)
const replayError = ref('')
const eventError = ref('')
const cleanupError = ref('')
const replayResult = ref<{ title: string; runId: string; response: unknown } | null>(null)
const eventResult = ref<unknown>(null)
const cleanupPanel = ref<HTMLDetailsElement>()
const cleanupInput = ref<HTMLInputElement>()
const cleanupRunId = ref('')
const cleanupPreview = ref<unknown>(null)
const cleanupResult = ref<unknown>(null)
const cleanupBusy = ref(false)
const eventForm = reactive({ site_id: '', event_type: 'INVENTORY_DELTA', delta: 10, quantity: 0, reason: '', aggregate_passengers: 150, vehicle_capacity: 50, scheduled_trips: 2, interval_minutes: 15 })
const writeEnvironment = computed(() => ['DEV', 'TEST'].includes(auth.environment))
const canWrite = computed(() => writeEnvironment.value && ['ADM', 'DISP', 'AI'].includes(auth.role))
const casesByOrder = computed(() => [...cases.value].sort((a, b) => caseOrder(a) - caseOrder(b)))
const replayData = computed(() => asRecord(replayResult.value?.response))
const replayEvents = computed(() => Array.isArray(replayData.value.events) ? replayData.value.events : [])
const simulationMetrics = computed(() => [
  { label: '预设回放场景', value: casesError.value ? null : cases.value.length, unit: '个', icon: Play },
  { label: '可选站点', value: sitesError.value ? null : sites.value.length, unit: '站', icon: FlaskConical },
  { label: '最近回放事件数', value: replayResult.value ? replayEvents.value.length : '尚未回放', unit: replayResult.value ? '条' : undefined, note: replayResult.value?.title, icon: RotateCcw, tone: 'good' },
])
const replayCounts = computed(() => asRecord(replayData.value.derivative_counts))
const stockChanges = computed(() => Object.entries(asRecord(asRecord(replayData.value.semantic_summary).inventory_effects)).map(([site, delta]) => ({ site: siteLabelById(sites.value, site), delta: optionalNumber(delta) })))
const replayChecks = computed(() => Array.isArray(replayData.value.assertion_results) ? replayData.value.assertion_results.map(asRecord) : [])
const eventOutcome = computed(() => asRecord(asRecord(asRecord(eventResult.value).event).result))
const eventStock = computed(() => asRecord(eventOutcome.value.inventory_ledger))
const preview = computed(() => asRecord(asRecord(cleanupPreview.value).plan))
const previewTotal = computed(() => Object.values(asRecord(preview.value.will_delete)).reduce<number>((sum, value) => sum + (optionalNumber(value) ?? 0), 0))

const presets = {
  'RPL-PRE-CLASS': { title: '上课前，教学区缺车', note: '学生集中取车，教学区北门的车不够用。', watch: '看看系统何时提示缺车，以及会从哪个站补车。', icon: ArrowDownLeft, order: 0 },
  'RPL-POST-CLASS': { title: '下课后，教学区车太多', note: '学生集中还车，教学区南门的停车位迅速变少。', watch: '看看系统是否建议调走车辆，以及计划调走多少。', icon: ArrowUpRight, order: 1 },
  'RPL-SINGLE-STATION': { title: '图书馆旁单车堆积', note: '图书馆附近的车辆持续堆积，影响后续停放。', watch: '看看系统怎样结合路线和可用人车判断能否调拨。', icon: CircleParking, order: 2 },
}
const eventTypes = [
  { value: 'INVENTORY_DELTA', label: '增加或减少单车', help: '填 10 表示增加 10 辆，填 −10 表示减少 10 辆。' },
  { value: 'INVENTORY_SET', label: '把库存设为指定数量', help: '填写修改后的库存总量，例如 20 表示让该站剩下 20 辆。' },
  { value: 'CLASS_TIDE', label: '模拟上下课集中借还', help: '填写预计变化量。还车用正数，借车用负数。' },
  { value: 'BUS_DEMAND', label: '估算校巴运力', help: '填写候车人数、每班载客量和班次，单车库存不会变化。' },
]
const eventHelp = computed(() => eventTypes.find(({ value }) => value === eventForm.event_type)?.help)

function caseId(item: SimulationCase) {
  return String(firstValue(item, ['case_id', 'id', 'code']) || '')
}

function preset(item: SimulationCase) {
  return presets[caseId(item) as keyof typeof presets]
}

function caseTitle(item: SimulationCase) {
  return preset(item)?.title || asText(firstValue(item, ['name', 'title', 'label']), '未命名场景')
}

function caseOrder(item: SimulationCase) {
  return preset(item)?.order ?? 3
}

async function load() {
  loading.value = true
  casesError.value = sitesError.value = ''
  const [caseResult, siteResult] = await Promise.allSettled([api.simulationCases(), api.sites()])
  if (caseResult.status === 'fulfilled') cases.value = caseResult.value
  else casesError.value = errorText(caseResult.reason)
  if (siteResult.status === 'fulfilled') sites.value = siteResult.value
  else sitesError.value = errorText(siteResult.reason)
  loading.value = false
}

async function replay(item: SimulationCase) {
  const id = caseId(item)
  if (!canWrite.value || !id || replayBusy.value || cleanupBusy.value || injecting.value) return
  replayBusy.value = id
  replayError.value = ''
  replayResult.value = null
  try {
    const response = await api.replaySimulation(id, { speed: firstValue(item, ['speed', 'default_speed']) ?? 1 })
    const runId = asText(asRecord(response).replay_run_id, '')
    replayResult.value = { title: caseTitle(item), runId, response }
    cleanupRunId.value = runId
    ElMessage.success('回放已完成')
  } catch (reason) {
    replayError.value = errorText(reason)
  } finally {
    replayBusy.value = ''
  }
}

async function inject() {
  if (!canWrite.value || injecting.value || replayBusy.value || cleanupBusy.value) return
  eventError.value = ''
  eventResult.value = null
  if (!eventForm.site_id || !eventForm.reason.trim()) {
    eventError.value = '请选择站点并填写模拟原因'
    return
  }
  if (eventForm.event_type === 'BUS_DEMAND') {
    const values = [eventForm.aggregate_passengers, eventForm.vehicle_capacity, eventForm.scheduled_trips, eventForm.interval_minutes]
    if (values.some((value) => !Number.isInteger(value)) || eventForm.aggregate_passengers < 0 || eventForm.vehicle_capacity < 1 || eventForm.scheduled_trips < 1 || eventForm.interval_minutes < 1) {
      eventError.value = '请填写有效的候车人数、每班载客量、班次和间隔'
      return
    }
  } else if (eventForm.event_type === 'INVENTORY_SET' && (!Number.isInteger(eventForm.quantity) || eventForm.quantity < 0)) {
    eventError.value = '库存总量应为 0 或正整数'
    return
  } else if (eventForm.event_type !== 'INVENTORY_SET' && !Number.isInteger(eventForm.delta)) {
    eventError.value = '库存变化量必须是整数'
    return
  }
  injecting.value = true
  try {
    const body: Record<string, unknown> = { site_id: eventForm.site_id, event_type: eventForm.event_type }
    if (eventForm.event_type === 'BUS_DEMAND') {
      body.payload = { aggregate_passengers: eventForm.aggregate_passengers, vehicle_capacity: eventForm.vehicle_capacity, scheduled_trips: eventForm.scheduled_trips, interval_minutes: eventForm.interval_minutes, schedule_version: 'ui-simulated-bus-v1', reason: eventForm.reason.trim() }
    } else {
      if (eventForm.event_type === 'INVENTORY_SET') body.quantity = eventForm.quantity
      else body.delta = eventForm.delta
      body.payload = { reason: eventForm.reason.trim() }
    }
    eventResult.value = await api.injectSimulationEvent(body)
    ElMessage.success('仿真已完成')
  } catch (reason) {
    eventError.value = errorText(reason)
  } finally {
    injecting.value = false
  }
}

async function previewCleanupPlan() {
  const runId = cleanupRunId.value.trim()
  if (!runId || cleanupBusy.value || replayBusy.value || injecting.value) return
  cleanupBusy.value = true
  cleanupError.value = ''
  cleanupPreview.value = null
  cleanupResult.value = null
  try {
    cleanupPreview.value = await api.previewCleanup(runId)
  } catch (reason) {
    cleanupError.value = errorText(reason)
  } finally {
    cleanupBusy.value = false
  }
}

async function executeCleanupPlan() {
  const runId = cleanupRunId.value.trim()
  if (!canWrite.value || cleanupBusy.value || replayBusy.value || injecting.value || preview.value.replay_run_id !== runId) return
  cleanupBusy.value = true
  cleanupError.value = ''
  try {
    const confirmed = await ElMessageBox.confirm('清理将移除这次回放生成的记录，并恢复站点库存和路线。审计记录会保留。', '确认清理本次回放？', { confirmButtonText: '确认清理', cancelButtonText: '返回', type: 'warning' }).catch(() => false)
    if (!confirmed) return
    cleanupResult.value = await api.executeCleanup(runId)
    cleanupPreview.value = null
    ElMessage.success('已清理回放数据')
  } catch (reason) {
    cleanupError.value = errorText(reason)
  } finally {
    cleanupBusy.value = false
  }
}

async function reviewCleanup(runId: string) {
  cleanupRunId.value = runId
  await nextTick()
  if (cleanupPanel.value) cleanupPanel.value.open = true
  cleanupInput.value?.focus()
}

watch(cleanupRunId, () => {
  cleanupPreview.value = cleanupResult.value = null
  cleanupError.value = ''
}, { flush: 'sync' })

watch(sites, (items) => {
  if (!items.some((site) => String(siteId(site)) === eventForm.site_id)) eventForm.site_id = items.length ? String(siteId(items[0])) : ''
}, { immediate: true })

onMounted(load)
</script>

<template>
  <div class="page simulation-page">
    <PageHeader eyebrow="调度演练" title="仿真与回放" description="先演练一次缺车或堆积，再看库存和调度建议怎么变。">
      <template #actions><button class="btn" :disabled="loading" @click="load"><RefreshCw aria-hidden="true" />刷新场景</button></template>
    </PageHeader>
    <PageMetrics v-if="!loading" label="演练概况" :items="simulationMetrics" />

    <div class="simulation-nav" role="group" aria-label="演练方式">
      <button type="button" :aria-pressed="mode === 'replay'" @click="mode = 'replay'"><Play aria-hidden="true" /><span><strong>回放预设场景</strong><small>用现成的例子走一遍调度流程</small></span></button>
      <button type="button" :aria-pressed="mode === 'custom'" @click="mode = 'custom'"><FlaskConical aria-hidden="true" /><span><strong>自定义仿真</strong><small>指定站点和数量，试一试会发生什么</small></span></button>
    </div>
    <p class="environment-note"><ShieldCheck aria-hidden="true" />{{ canWrite ? '演练会更新当前环境的数据，并注明来源。回放结束后可恢复回放前的库存和路线。' : writeEnvironment ? '当前账号可以查看场景和清理预览。请由有权限的人员启动演练。' : '生产环境只开放场景查看。' }}</p>

    <template v-if="mode === 'replay'">
      <section class="simulation-section" aria-labelledby="replay-heading">
        <div class="section-heading">
          <h2 id="replay-heading">选一个场景开始</h2>
          <p>回放会按预设顺序执行。完成后可查看库存变动、预测和建议数量。</p>
        </div>
        <DataState :loading="loading && !cases.length" :error="casesError" :empty="!cases.length" empty-title="暂无回放场景" empty-text="点击「刷新场景」重新读取。" @retry="load">
          <div class="case-grid">
            <article v-for="item in casesByOrder" :key="caseId(item)" class="panel case-card">
              <div class="case-icon"><component :is="preset(item)?.icon || RotateCcw" aria-hidden="true" /></div>
              <h3>{{ caseTitle(item) }}</h3>
              <p>{{ preset(item)?.note || asText(item.description, '查看场景详情，了解会执行哪些操作。') }}</p>
              <p class="case-watch">{{ preset(item)?.watch || '完成后可查看各站点的库存变化和生成的建议。' }}</p>
              <JsonBlock title="场景详情" :value="item" />
              <button v-if="canWrite" type="button" class="btn case-start" :disabled="!caseId(item) || Boolean(replayBusy) || cleanupBusy || injecting" :aria-label="'开始回放：' + caseTitle(item)" @click="replay(item)">
                {{ replayBusy === caseId(item) ? '正在回放…' : '开始回放' }}<ArrowRight aria-hidden="true" />
              </button>
            </article>
          </div>
        </DataState>
        <div v-if="replayError" class="error-banner" role="alert"><AlertCircle aria-hidden="true" /><span>{{ replayError }}</span></div>
        <section v-if="replayResult" class="panel run-summary" aria-label="回放结果">
          <div class="panel-header">
            <div><h2>回放完成</h2><p>{{ replayResult.title }}</p></div>
            <SourceTag source="REPLAY" compact />
          </div>
          <div class="panel-body">
            <dl class="result-metrics">
              <div><dt>已执行步骤</dt><dd>{{ replayEvents.length }}</dd></div>
              <div><dt>生成的预测点</dt><dd>{{ replayCounts.forecasts ?? '—' }}</dd></div>
              <div><dt>生成的调度建议</dt><dd>{{ replayCounts.suggestions ?? '—' }}</dd></div>
            </dl>
            <ul v-if="stockChanges.length" class="stock-changes" aria-label="站点库存净变动">
              <li v-for="change in stockChanges" :key="change.site"><span>{{ change.site }}</span><strong>{{ change.delta === null ? '未记录' : (change.delta > 0 ? '+' : '') + change.delta + ' 辆' }}</strong></li>
            </ul>
            <ul v-if="replayChecks.length" class="result-checks" aria-label="回放检查">
              <li v-for="(check, index) in replayChecks" :key="index"><Check v-if="check.passed === true" aria-hidden="true" /><AlertCircle v-else aria-hidden="true" /><span>{{ asText(check.assertion).replace('派生物来源为REPLAY', '生成记录已标为回放') }}</span><strong>{{ check.passed === true ? '通过' : '未通过' }}</strong></li>
            </ul>
            <div class="run-actions">
              <button v-if="replayResult.runId" type="button" class="btn" @click="reviewCleanup(replayResult.runId)"><RotateCcw aria-hidden="true" />查看本次清理计划</button>
              <RouterLink class="btn" to="/dashboard">查看调度大屏<ArrowRight aria-hidden="true" /></RouterLink>
            </div>
            <JsonBlock title="技术记录" :value="replayResult.response" />
          </div>
        </section>
      </section>

      <AiAdvicePanel scope="simulation" title="AI 回放复盘" />

      <details ref="cleanupPanel" class="panel cleanup-section">
        <summary><RotateCcw aria-hidden="true" /><span><strong>清理回放数据</strong><small>预览这次回放产生的记录和可恢复的内容，再确认清理。</small></span><ChevronDown class="details-chevron" aria-hidden="true" /></summary>
        <div class="cleanup-body">
          <form class="cleanup-controls" @submit.prevent="previewCleanupPlan">
            <label for="simulation-run">回放运行编号</label>
            <input id="simulation-run" ref="cleanupInput" v-model="cleanupRunId" class="field" :disabled="cleanupBusy" placeholder="完成回放后自动填写" />
            <button class="btn" type="submit" :disabled="cleanupBusy || Boolean(replayBusy) || injecting || !cleanupRunId.trim()">预览清理计划</button>
          </form>
          <div v-if="cleanupError" class="error-banner" role="alert"><AlertCircle aria-hidden="true" /><span>{{ cleanupError }}</span></div>
          <div v-if="cleanupPreview" class="cleanup-preview">
            <h3>清理预览</h3>
            <p>将移除这次回放生成的 {{ previewTotal }} 条记录，并恢复回放前的站点库存与路线。案例、审计和清理记录会保留。</p>
            <p v-if="(optionalNumber(preview.later_inventory_changes) ?? 0) > 0" class="cleanup-conflict" role="status">回放后已有其他库存变更，系统会阻止覆盖。</p>
            <button v-if="canWrite" type="button" class="btn btn-danger" :disabled="cleanupBusy || Boolean(replayBusy) || injecting || (optionalNumber(preview.later_inventory_changes) ?? 0) > 0" @click="executeCleanupPlan"><Trash2 aria-hidden="true" />继续清理</button>
            <JsonBlock title="查看清理明细" :value="cleanupPreview" />
          </div>
          <div v-if="cleanupResult" class="cleanup-preview" role="status"><h3>已清理本次回放</h3><p>站点库存和路线已恢复，审计记录已保留。</p><JsonBlock title="查看清理结果" :value="cleanupResult" /></div>
        </div>
      </details>
    </template>

    <section v-else class="custom-workspace" aria-labelledby="custom-heading">
      <div class="panel custom-form">
        <div class="panel-header"><div><h2 id="custom-heading">设置要模拟的变化</h2><p>选站点、填数量，提交后在右侧查看结果。</p></div></div>
        <div class="panel-body">
          <div v-if="sitesError" class="error-banner" role="alert"><AlertCircle aria-hidden="true" /><span>{{ sitesError }}</span></div>
          <el-form label-position="top" @submit.prevent="inject">
            <div class="form-two">
              <el-form-item label="目标站点" required><el-select v-model="eventForm.site_id" :disabled="!canWrite || injecting || loading"><el-option v-for="site in sites" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select></el-form-item>
              <el-form-item label="模拟内容" required><el-select v-model="eventForm.event_type" :disabled="!canWrite || injecting"><el-option v-for="option in eventTypes" :key="option.value" :label="option.label" :value="option.value" /></el-select></el-form-item>
            </div>
            <p class="event-help">{{ eventHelp }}</p>
            <el-form-item v-if="eventForm.event_type === 'INVENTORY_SET'" label="修改后的总量（辆）" required><el-input-number v-model="eventForm.quantity" :min="0" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
            <el-form-item v-else-if="eventForm.event_type !== 'BUS_DEMAND'" label="增加或减少（辆）" required><el-input-number v-model="eventForm.delta" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
            <div v-else class="form-two">
              <el-form-item label="候车人数" required><el-input-number v-model="eventForm.aggregate_passengers" :min="0" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
              <el-form-item label="每班可载人数" required><el-input-number v-model="eventForm.vehicle_capacity" :min="1" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
              <el-form-item label="计划发车班次" required><el-input-number v-model="eventForm.scheduled_trips" :min="1" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
              <el-form-item label="发车间隔（分钟）" required><el-input-number v-model="eventForm.interval_minutes" :min="1" :step="1" step-strictly :disabled="!canWrite || injecting" /></el-form-item>
            </div>
            <el-form-item label="本次模拟的原因" required><el-input v-model="eventForm.reason" type="textarea" :rows="2" :disabled="!canWrite || injecting" placeholder="例如：验证下课后集中还车是否触发堆积提醒" /></el-form-item>
            <div v-if="eventError" class="error-banner form-error" role="alert"><AlertCircle aria-hidden="true" /><span>{{ eventError }}</span></div>
            <button v-if="canWrite" type="submit" class="btn btn-primary" :disabled="injecting || Boolean(replayBusy) || cleanupBusy || !eventForm.site_id"><FlaskConical aria-hidden="true" />{{ injecting ? '正在运行…' : '运行仿真' }}</button>
          </el-form>
        </div>
      </div>
      <section class="panel custom-result" aria-label="仿真结果">
        <div class="panel-header"><h2>仿真结果</h2><SourceTag source="SIMULATED" compact /></div>
        <div class="panel-body" aria-live="polite">
          <template v-if="eventResult !== null">
            <div v-if="eventStock.before_quantity !== undefined" class="inventory-comparison">
              <div><span>变化前</span><strong>{{ asText(eventStock.before_quantity) }} <small>辆</small></strong></div><ArrowRight aria-hidden="true" /><div><span>变化后</span><strong>{{ asText(eventStock.after_quantity) }} <small>辆</small></strong></div>
            </div>
            <p v-else-if="eventOutcome.independent_bus_input">校巴运力评估已保存，单车库存没有变化。</p>
            <p v-else>仿真已完成。</p>
            <p v-if="asRecord(asRecord(eventResult).evaluation).suggestion">已生成调度建议，可到调度页面查看。</p>
            <div class="run-actions"><RouterLink class="btn" to="/dashboard">查看调度大屏<ArrowRight aria-hidden="true" /></RouterLink></div>
            <JsonBlock title="技术记录" :value="eventResult" />
          </template>
          <div v-else class="result-placeholder"><ArrowDownToLine aria-hidden="true" /><p>{{ injecting ? '正在运行仿真…' : '运行后将在这里显示结果。' }}</p></div>
        </div>
      </section>
    </section>
  </div>
</template>

<style scoped>
.simulation-page { max-width: 1320px; padding-top: clamp(24px, 4vw, 50px); }
.simulation-page :deep(.page-header) { margin-bottom: 25px; }
.simulation-nav { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.simulation-nav button { display: flex; align-items: center; gap: 13px; padding: 16px; color: var(--text-soft); text-align: left; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-md); cursor: pointer; }
.simulation-nav button[aria-pressed="true"] { color: var(--text); background: var(--accent-dim); border-color: var(--accent-line); box-shadow: inset 0 -2px var(--accent); }
.simulation-nav svg { flex: none; width: 19px; height: 19px; color: var(--accent); }
.simulation-nav strong, .simulation-nav small { display: block; }
.simulation-nav strong { font-size: 15px; }
.simulation-nav small { margin-top: 3px; color: var(--text-soft); font-size: 12px; text-wrap: pretty; }
.environment-note { display: flex; gap: 8px; align-items: center; margin: 11px 0 30px; color: var(--text-soft); font-size: 12px; line-height: 1.6; text-wrap: pretty; }
.environment-note svg { flex: none; width: 15px; height: 15px; }
.section-heading { margin-bottom: 14px; }
.section-heading h2 { font-size: clamp(20px, 2.2vw, 26px); }
.section-heading p { margin-top: 5px; color: var(--text-soft); font-size: 13px; text-wrap: pretty; }
.case-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; align-items: start; }
.case-card { display: flex; flex-direction: column; gap: 9px; padding: clamp(16px, 2vw, 24px); box-shadow: none; }
.case-icon { display: grid; place-items: center; width: 42px; height: 42px; margin-bottom: 8px; color: var(--accent); background: var(--accent-dim); border: 1px solid var(--accent-line); border-radius: var(--radius-md); }
.case-icon svg { width: 21px; height: 21px; }
.case-card h3 { font-size: clamp(16px, 1.5vw, 22px); font-weight: 620; }
.case-card p, .run-summary p, .custom-result p, .cleanup-body p { color: var(--text-soft); font-size: 13px; line-height: 1.65; text-wrap: pretty; }
.case-watch { flex: 1; padding-bottom: 6px; }
.case-start.btn { justify-content: space-between; margin-top: 4px; min-height: 42px; color: var(--accent); border-color: var(--accent-line); box-shadow: none; }
.case-start.btn:hover { background: var(--accent-dim); }
.simulation-section { margin-bottom: 18px; }
.simulation-section > .error-banner, .run-summary, .cleanup-section { margin-top: 14px; }
.run-summary h2, .custom-workspace h2 { font-size: 18px; }
.run-summary .panel-header p, .custom-form .panel-header p { margin-top: 4px; color: var(--text-soft); font-size: 13px; }
.result-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0 0 12px; }
.result-metrics > div, .inventory-comparison > div { min-width: 0; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--surface-soft); }
.result-metrics dt, .inventory-comparison span { color: var(--text-soft); font-size: 12px; }
.result-metrics dd, .inventory-comparison strong { display: block; margin: 4px 0 0; font-size: 23px; font-weight: 650; }
.stock-changes, .result-checks { display: flex; flex-wrap: wrap; gap: 7px; padding: 0; margin: 10px 0; list-style: none; }
.stock-changes li, .result-checks li { display: flex; align-items: center; gap: 7px; padding: 6px 9px; color: var(--text-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); font-size: 12px; }
.stock-changes strong, .result-checks strong { color: var(--text); }
.result-checks svg { width: 13px; height: 13px; color: var(--accent); }
.run-actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.cleanup-section > summary { display: flex; align-items: center; gap: 11px; padding: 15px 16px; cursor: pointer; list-style: none; }
.cleanup-section > summary::-webkit-details-marker { display: none; }
.cleanup-section > summary span { flex: 1; }
.cleanup-section > summary small { display: block; margin-top: 4px; color: var(--text-soft); font-size: 12px; }
.cleanup-section > summary > svg { flex: none; width: 16px; height: 16px; color: var(--accent); }
.cleanup-section .details-chevron { transition: transform var(--motion-fast) var(--ease-out); }
.cleanup-section[open] .details-chevron { transform: rotate(180deg); }
.cleanup-body { display: grid; gap: 12px; padding: 15px 16px; border-top: 1px solid var(--line); }
.cleanup-controls { display: grid; justify-content: start; grid-template-columns: minmax(210px, 330px) auto; gap: 6px 9px; }
.cleanup-controls label { grid-column: 1 / -1; color: var(--text-soft); font-size: 13px; }
.cleanup-controls input { min-width: 0; min-height: 38px; padding: 7px 9px; color: var(--text); background: var(--surface-soft); border: 1px solid var(--line-strong); border-radius: var(--radius-sm); }
.cleanup-preview { display: grid; justify-items: start; gap: 8px; }
.cleanup-preview .cleanup-conflict { color: var(--amber); }
.custom-workspace { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(280px, 1fr); gap: 16px; align-items: start; }
.form-two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 12px; }
.form-two :deep(.el-input-number), .form-two :deep(.el-select) { width: 100%; }
.event-help { margin: 0 0 13px; color: var(--text-soft); font-size: 12px; }
.form-error { margin-bottom: 12px; }
.result-placeholder { display: grid; place-items: center; gap: 7px; padding: 24px 12px; color: var(--text-soft); text-align: center; }
.result-placeholder svg { width: 24px; height: 24px; color: var(--muted); }
.inventory-comparison { display: grid; grid-template-columns: minmax(0, 1fr) 18px minmax(0, 1fr); gap: 8px; align-items: center; margin-bottom: 12px; }
.inventory-comparison > svg { width: 17px; color: var(--accent); }
.inventory-comparison small { color: var(--text-soft); font-size: 12px; }
@media (max-width: 780px) { .case-grid, .custom-workspace { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 520px) {
  .simulation-nav { gap: 7px; }
  .simulation-nav button { gap: 7px; padding: 10px; }
  .simulation-nav svg { display: none; }
  .simulation-nav strong { font-size: 13px; }
  .simulation-nav small { font-size: 11px; }
  .form-two, .cleanup-controls { grid-template-columns: minmax(0, 1fr); }
  .cleanup-controls { justify-content: stretch; }
}
</style>
