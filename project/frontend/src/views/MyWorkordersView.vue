<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { AlertCircle, CheckCircle2, ClipboardCheck, Clock3, RefreshCw, ShieldCheck } from 'lucide-vue-next'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { Site, WorkOrder } from '@/types'
import { countWorkordersByStatus, errorText, firstValue } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import WorkorderBoard from '@/components/WorkorderBoard.vue'

const auth = useAuthStore()
const route = useRoute()
const receiptId = computed(() => typeof route.query.order === 'string' ? route.query.order : undefined)
const orders = ref<WorkOrder[]>([])
const sites = ref<Site[]>([])
const loading = ref(true)
const error = ref('')

const myOrders = computed(() => orders.value.filter((order) => {
  const assignee = firstValue(order, ['assignee_id', 'operator_id', 'assigned_to'])
  if (assignee === undefined || assignee === null || assignee === '') return false
  return String(assignee) === String(auth.user?.id)
}))
const statDefinitions = [
  { label: '待接单', status: 'PENDING_ACCEPTANCE', icon: Clock3 },
  { label: '执行中', status: 'IN_PROGRESS', icon: ClipboardCheck },
  { label: '待验收', status: 'PENDING_VERIFICATION', icon: ShieldCheck },
  { label: '已完成', status: 'COMPLETED', icon: CheckCircle2, tone: 'good' },
]
const stats = computed(() => {
  const counts = countWorkordersByStatus(myOrders.value)
  return statDefinitions.map((item) => ({ ...item, value: counts.get(item.status) ?? 0, unit: '单' }))
})

async function load() {
  loading.value = true
  error.value = ''
  const results = await Promise.allSettled([api.workorders(receiptId.value), api.sites()] as const)
  if (results[0].status === 'fulfilled') orders.value = results[0].value
  if (results[1].status === 'fulfilled') sites.value = results[1].value
  error.value = results.flatMap((item) => item.status === 'rejected' ? [errorText(item.reason)] : []).join('；')
  loading.value = false
}

onMounted(load)
</script>

<template>
  <div class="page my-workorders-page">
    <PageHeader eyebrow="现场执行" title="我的工单">
      <template #actions><button class="btn" :disabled="loading" @click="load"><RefreshCw />刷新任务</button></template>
    </PageHeader>
    <div class="worker-scope"><div class="worker-avatar">{{ auth.displayName.slice(0, 1) }}</div><div><span>当前执行人</span><strong>{{ auth.displayName }}</strong></div><div class="scope-note"><ShieldCheck /><span>本人任务数据范围<br /><small>服务端授权 + 前端归属复核</small></span></div></div>
    <div v-if="error" class="error-banner worker-error"><AlertCircle /><span>{{ error }}</span><button class="btn btn-sm" @click="load">重试</button></div>
    <PageMetrics v-if="!loading && !error" label="本人任务概况" :items="stats" />
    <div class="worker-instruction"><span>执行提示</span><p>提交时填写实际完成数量、现场说明与至少一份完成凭证名称（PROPOSED 默认）。验收由独立 ACC 完成，OPS 不能验收本人任务。</p></div>
    <WorkorderBoard :orders="orders" :sites="sites" :loading="loading" :receipt-id="receiptId" my-tasks compact @refresh="load" />
  </div>
</template>

<style scoped>
.worker-scope { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; padding: 14px 16px; background: rgba(13,19,27,.75); border: 1px solid var(--line); border-radius: 8px; }
.worker-avatar { display: grid; width: 38px; height: 38px; place-items: center; color: var(--accent); font-size: 16px; background: var(--accent-dim); border: 1px solid rgba(71,221,176,.2); border-radius: 8px; }
.worker-scope > div:nth-child(2) { flex: 1; }
.worker-scope span { color: var(--muted); font-size: 9px; }
.worker-scope strong { display: block; margin-top: 4px; font-size: 12px; font-weight: 500; }
.worker-scope strong small { margin-left: 6px; color: var(--muted); font-family: var(--mono); font-size: 8px; font-weight: 400; }
.scope-note, .responsive-note { display: flex; align-items: center; gap: 8px; padding-left: 18px; border-left: 1px solid var(--line); }
.scope-note svg, .responsive-note svg { width: 16px; color: var(--accent); }
.scope-note small { font-size: 8px; }
.responsive-note { color: var(--text-soft); font-size: 10px; }
.worker-error { margin-bottom: 14px; }
.worker-error .btn { margin-left: auto; }
.worker-instruction { display: flex; align-items: center; gap: 14px; margin-bottom: 14px; padding: 10px 13px; background: rgba(238,183,93,.035); border-left: 2px solid var(--amber); }
.worker-instruction span { flex-shrink: 0; color: var(--amber); font-size: 10px; }
.worker-instruction p { color: var(--muted); font-size: 9px; line-height: 1.6; }
@media (max-width: 700px) { .scope-note { display: none; } .worker-instruction { align-items: flex-start; } }
@media (max-width: 450px) { .responsive-note { display: none; } .worker-scope { padding: 12px; } }
</style>
