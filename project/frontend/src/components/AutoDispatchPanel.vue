<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, Bot, CheckCircle2, ClipboardList, Play, RefreshCw, ShieldCheck, XCircle } from 'lucide-vue-next'
import { api } from '@/services/api'
import type { Site } from '@/types'
import type { AutoDispatchRun, AutoDispatchStatus } from '@/types/demo'
import { errorText, formatDate, inventoryOf, siteId, siteName } from '@/utils/domain'

const props = defineProps<{ sites: Site[] }>()
const emit = defineEmits<{ refresh: []; showWorkorder: [id: string] }>()
const sourceId = ref('SITE-04')
const targetId = ref('SITE-03')
const quantity = ref(10)
const allAvailable = ref(false)
const reason = ref('模拟调度：宿舍区单车调往教学与办公区域')
const active = ref<AutoDispatchRun | null>(null)
const recent = ref<AutoDispatchRun[]>([])
const loading = ref(true)
const starting = ref(false)
const error = ref('')
let timer = 0
let controller: AbortController | undefined

const targetSites = computed(() => props.sites.filter((site) => String(siteId(site)) !== sourceId.value))
const canSubmit = computed(() => sourceId.value && targetId.value && reason.value.trim().length >= 5 && !starting.value && (allAvailable.value || quantity.value > 0))
const statusLabels: Record<AutoDispatchStatus, string> = {
  QUEUED: '等待分析', ANALYZING: 'AI 分析中', ADVICE_READY: '建议已生成', WORKORDER_CREATED: '工单已创建',
  ASSIGNED: '已自动派发', EXECUTING: '调拨执行中', SUBMITTED: '等待自动验收', COMPLETED: '已完成', FAILED: '已停止',
}
const isActive = computed(() => Boolean(active.value && !['COMPLETED', 'FAILED'].includes(active.value.status)))

watch(sourceId, () => {
  if (sourceId.value === targetId.value) targetId.value = targetSites.value[0] ? String(siteId(targetSites.value[0])) : ''
})

async function loadRuns() {
  loading.value = true
  try {
    const response = await api.autoDispatches()
    recent.value = response.items
    if (!active.value && response.items.length) active.value = response.items[0]!
    if (isActive.value && active.value) schedulePoll(active.value.id)
  } catch (reason) {
    error.value = errorText(reason)
  } finally {
    loading.value = false
  }
}

function schedulePoll(runId: string) {
  window.clearTimeout(timer)
  controller?.abort()
  timer = window.setTimeout(() => poll(runId), 500)
}

async function poll(runId: string) {
  controller?.abort()
  controller = new AbortController()
  try {
    const run = await api.autoDispatchDetail(runId, controller.signal)
    active.value = run
    recent.value = [run, ...recent.value.filter((item) => item.id !== run.id)]
    if (isActive.value) schedulePoll(runId)
    else emit('refresh')
  } catch (reason) {
    if (!controller.signal.aborted) error.value = errorText(reason)
  }
}

async function selectRun(run: AutoDispatchRun) {
  error.value = ''
  try {
    active.value = await api.autoDispatchDetail(run.id)
    if (isActive.value) schedulePoll(run.id)
  } catch (reason) {
    error.value = errorText(reason)
  }
}

async function start() {
  if (!canSubmit.value) return
  starting.value = true
  error.value = ''
  window.clearTimeout(timer)
  try {
    const run = await api.createAutoDispatch({
      source_site_id: sourceId.value,
      target_site_id: targetId.value,
      planned_quantity: allAvailable.value ? undefined : quantity.value,
      all_available: allAvailable.value,
      reason: reason.value.trim(),
      request_key: `auto_${Date.now()}_${crypto.randomUUID().replaceAll('-', '').slice(0, 12)}`,
    })
    active.value = run
    recent.value = [run, ...recent.value.filter((item) => item.id !== run.id)]
    schedulePoll(run.id)
  } catch (reason) {
    error.value = errorText(reason)
  } finally {
    starting.value = false
  }
}

onMounted(loadRuns)
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  controller?.abort()
})
</script>

<template>
  <div class="auto-dispatch-layout">
    <section class="panel auto-form-panel">
      <header class="panel-header"><div class="panel-title"><Bot /><div><h2>AI 自动调度</h2><span class="panel-subtitle">SIMULATED 沙箱 · 全程自动执行</span></div></div><span class="sandbox-badge">无需人工审核</span></header>
      <div class="auto-form-body">
        <div class="simulation-notice"><ShieldCheck /><p>仅修改模拟库存。AI 先分析建议，再由后端自动建单、派发、执行和独立模拟验收；REAL 数据仍走人工审核。</p></div>
        <div class="route-inputs">
          <label><span>调出站点</span><select v-model="sourceId" :disabled="starting || isActive"><option v-for="site in sites" :key="siteId(site)" :value="String(siteId(site))">{{ siteName(site) }} · {{ inventoryOf(site) ?? '—' }} 辆</option></select></label>
          <ArrowRight class="route-arrow" aria-hidden="true" />
          <label><span>调入站点</span><select v-model="targetId" :disabled="starting || isActive"><option v-for="site in targetSites" :key="siteId(site)" :value="String(siteId(site))">{{ siteName(site) }} · {{ inventoryOf(site) ?? '—' }} 辆</option></select></label>
        </div>
        <div class="quantity-row">
          <label><span>调拨数量</span><input v-model.number="quantity" type="number" min="1" max="1000" :disabled="allAvailable || starting || isActive" /></label>
          <label class="all-available"><input v-model="allAvailable" type="checkbox" :disabled="starting || isActive" /><span>调出安全库存以上的全部单车</span></label>
        </div>
        <label class="reason-field"><span>调度原因</span><textarea v-model="reason" rows="3" maxlength="500" :disabled="starting || isActive"></textarea></label>
        <p class="form-hint">最终数量仍需通过开放路线、来源安全库存、目标容量、人员和车辆上限校验。</p>
        <div v-if="error" class="auto-error" role="alert"><XCircle />{{ error }}</div>
        <button class="btn btn-primary start-auto" :disabled="!canSubmit" @click="start"><Play />{{ starting ? '正在启动…' : isActive ? '自动调度进行中' : 'AI 分析并自动派发' }}</button>
      </div>
    </section>

    <section class="panel auto-progress-panel">
      <header class="panel-header"><div class="panel-title"><ClipboardList /><div><h2>执行全过程</h2><span class="panel-subtitle">服务端真实阶段事件</span></div></div><button class="btn btn-sm" :disabled="loading" @click="loadRuns"><RefreshCw />刷新</button></header>
      <div v-if="active" class="progress-body">
        <div class="run-summary"><div><span class="run-status" :class="active.status.toLowerCase()"><CheckCircle2 v-if="active.status === 'COMPLETED'" /><Bot v-else />{{ statusLabels[active.status] }}</span><h3>{{ active.source_name }} <ArrowRight /> {{ active.target_name }}</h3><p>{{ active.planned_quantity }} 辆 · {{ active.reason }}</p></div><span class="run-id">{{ active.id }}</span></div>
        <ol class="run-timeline">
          <li v-for="event in active.events" :key="event.id" :class="event.status.toLowerCase()"><i></i><div><strong>{{ event.message }}</strong><span>{{ formatDate(event.created_at) }}</span></div></li>
        </ol>
        <div v-if="active.advice_text" class="advice-card"><span><Bot />AI 调度建议 · {{ active.advice_model }}</span><p>{{ active.advice_text }}</p></div>
        <div v-if="active.error_message" class="auto-error"><XCircle />{{ active.error_code }} · {{ active.error_message }}</div>
        <div class="run-footer"><span>关联号 {{ active.correlation_id }}</span><button v-if="active.workorder_id" class="btn" @click="emit('showWorkorder', active.workorder_id)">查看关联工单</button></div>
      </div>
      <div v-else class="auto-empty"><Bot /><p>提交一次模拟调度后，AI 分析、建单、派发、执行和验收会在这里逐步显示。</p></div>
    </section>

    <section class="panel recent-runs">
      <header class="panel-header"><div class="panel-title"><ClipboardList /><h2>最近自动调度</h2></div><span class="panel-subtitle">{{ recent.length }} 条</span></header>
      <div class="recent-list"><button v-for="run in recent" :key="run.id" :class="{ active: active?.id === run.id }" @click="selectRun(run)"><div><strong>{{ run.source_name }} → {{ run.target_name }}</strong><span>{{ formatDate(run.created_at) }}</span></div><span>{{ run.planned_quantity }} 辆 · {{ statusLabels[run.status] }}</span></button><p v-if="!loading && !recent.length" class="small-empty">暂无自动调度记录。</p></div>
    </section>
  </div>
</template>

<style scoped>
.auto-dispatch-layout { display: grid; grid-template-columns: minmax(310px, .8fr) minmax(0, 1.2fr); gap: 14px; align-items: start; }
.auto-form-body, .progress-body { padding: 14px; }
.sandbox-badge { padding: 4px 8px; color: var(--accent); font-size: 10px; background: var(--accent-dim); border: 1px solid var(--accent-line); border-radius: var(--radius-xs); }
.simulation-notice { display: flex; gap: 9px; margin-bottom: 16px; padding: 10px; color: var(--text-soft); background: var(--accent-dim); border: 1px solid var(--accent-line); border-radius: var(--radius-sm); }
.simulation-notice svg { flex: none; width: 17px; color: var(--accent); }
.simulation-notice p { font-size: 11px; line-height: 1.65; }
.route-inputs { display: grid; grid-template-columns: minmax(0, 1fr) 20px minmax(0, 1fr); align-items: end; gap: 8px; }
.route-inputs label, .quantity-row > label:first-child, .reason-field { display: grid; gap: 6px; }
.route-inputs label > span, .quantity-row label > span, .reason-field > span { color: var(--text-soft); font-size: 11px; }
.route-arrow { width: 15px; margin-bottom: 10px; color: var(--accent); }
.quantity-row { display: grid; grid-template-columns: 120px minmax(0, 1fr); align-items: end; gap: 12px; margin-top: 14px; }
.all-available { display: flex; align-items: center; gap: 7px; min-height: 38px; }
.all-available input { accent-color: var(--accent); }
.reason-field { margin-top: 14px; }
.form-hint { margin: 8px 0 12px; color: var(--muted); font-size: 10px; line-height: 1.6; }
.auto-error { display: flex; align-items: flex-start; gap: 7px; margin: 10px 0; padding: 9px; color: var(--red); font-size: 11px; background: var(--red-dim); border: 1px solid var(--red-line); border-radius: var(--radius-sm); }
.auto-error svg { flex: none; width: 15px; }
.start-auto { width: 100%; }
.run-summary { display: flex; align-items: start; justify-content: space-between; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.run-summary h3 { display: flex; align-items: center; gap: 7px; margin-top: 8px; font-size: 16px; }
.run-summary h3 svg { width: 15px; color: var(--accent); }
.run-summary p { margin-top: 5px; color: var(--text-soft); font-size: 11px; }
.run-status { display: inline-flex; align-items: center; gap: 5px; color: var(--accent); font-size: 11px; }
.run-status svg { width: 14px; }
.run-status.failed { color: var(--red); }
.run-id { max-width: 180px; overflow: hidden; color: var(--muted); font-family: var(--mono); font-size: 9px; text-overflow: ellipsis; }
.run-timeline { max-height: 330px; margin: 14px 0; overflow-y: auto; list-style: none; }
.run-timeline li { position: relative; display: grid; grid-template-columns: 14px minmax(0, 1fr); gap: 10px; padding: 0 0 16px 2px; }
.run-timeline li:not(:last-child)::before { position: absolute; top: 10px; bottom: -2px; left: 6px; width: 1px; content: ''; background: var(--line-strong); }
.run-timeline li > i { position: relative; z-index: 1; width: 11px; height: 11px; margin-top: 3px; background: var(--accent); border: 3px solid var(--surface); border-radius: 50%; box-shadow: 0 0 0 1px var(--accent-line); }
.run-timeline li.failed > i { background: var(--red); }
.run-timeline strong, .run-timeline span { display: block; }
.run-timeline strong { font-size: 11px; font-weight: 500; line-height: 1.5; }
.run-timeline span { margin-top: 3px; color: var(--muted); font-size: 9px; }
.advice-card { margin: 10px 0; padding: 12px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.advice-card > span { display: flex; align-items: center; gap: 5px; color: var(--accent); font-size: 10px; }
.advice-card p { margin-top: 8px; color: var(--text-soft); font-size: 12px; line-height: 1.7; white-space: pre-wrap; }
.run-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 12px; color: var(--muted); font-size: 9px; }
.auto-empty { display: grid; min-height: 180px; padding: 24px; place-items: center; align-content: center; color: var(--muted); text-align: center; }
.auto-empty svg { width: 36px; margin-bottom: 12px; color: var(--accent); }
.auto-empty p { max-width: 380px; font-size: 12px; line-height: 1.7; }
.recent-runs { grid-column: 1 / -1; }
.recent-list { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; padding: 12px; }
.recent-list button { min-width: 0; padding: 10px; text-align: left; cursor: pointer; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.recent-list button.active { border-color: var(--accent-line); }
.recent-list button > div { display: flex; justify-content: space-between; gap: 8px; }
.recent-list strong, .recent-list span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-list strong { font-size: 11px; }
.recent-list span { color: var(--muted); font-size: 9px; }
.recent-list button > span { display: block; margin-top: 5px; color: var(--accent); }
@media (max-width: 1050px) {
  .auto-dispatch-layout { grid-template-columns: minmax(0, 1fr); }
  .recent-list { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .route-inputs { grid-template-columns: minmax(0, 1fr); }
  .route-arrow { margin: 0 auto; transform: rotate(90deg); }
  .quantity-row { grid-template-columns: minmax(0, 1fr); }
  .recent-list { grid-template-columns: minmax(0, 1fr); }
  .run-summary { flex-direction: column; }
}
</style>