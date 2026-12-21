import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '@/services/api'
import type { DashboardData, ForecastPoint, UnknownRecord } from '@/types'
import type { DemoSnapshot } from '@/types/demo'
import { errorText, inventoryOf, optionalNumber } from '@/utils/domain'

export const useDemoStore = defineStore('demo', () => {
  const snapshot = ref<DemoSnapshot | null>(null)
  const dashboard = ref<DashboardData | null>(null)
  const inventoryHistory = ref<Array<{ sampledAt: number; quantity: number | null }>>([])
  const loading = ref(false)
  const error = ref('')
  let timer: number | undefined
  let activeRequest: { controller: AbortController; promise: Promise<void> } | null = null
  let running = false
  let generation = 0
  let useDashboard = false

  const sites = computed(() => snapshot.value?.sites || [])
  const suggestions = computed(() => snapshot.value?.suggestions || [])
  const observations = computed(() => snapshot.value?.observations || [])
  const simulationCases = computed(() => snapshot.value?.simulation_cases || [])
  const operations = computed(() => snapshot.value?.operations || {})

  function forecastSamplesFor(siteId: string | number): ForecastPoint[] {
    const configured = snapshot.value?.forecasts?.[String(siteId)]
    return Array.isArray(configured) ? configured : []
  }

  function forecastsFor(siteId: string | number): ForecastPoint[] {
    const points = forecastSamplesFor(siteId)
    const batchTime = (point: ForecastPoint) => Date.parse(point.generated_at ?? '')
    const times = points.map(batchTime).filter(Number.isFinite)
    if (!times.length) return points
    const latest = Math.max(...times)
    return points.filter((point) => batchTime(point) === latest)
  }

  function forecastEvaluation(siteId: string | number): UnknownRecord {
    return snapshot.value?.forecast_evaluations?.[String(siteId)] || { status: 'NOT_MEASURED' }
  }

  function reportFor(source: string) {
    const report = snapshot.value?.reports || {}
    if (source === 'ALL') return report
    const items = (report.items || []).filter((item) => String(item.source_label || '').toUpperCase() === source)
    return { ...report, items }
  }

  function saveDashboard(data: DashboardData) {
    dashboard.value = data
    const sampledAt = Date.parse(data.generated_at || '')
    if (!Number.isFinite(sampledAt) || sampledAt <= (inventoryHistory.value.at(-1)?.sampledAt ?? 0)) return
    const counts = (data.sites || []).map(inventoryOf)
    const quantity = counts.length && counts.every((count) => count !== null) ? counts.reduce((total, count) => total + count, 0) : null
    inventoryHistory.value = [...inventoryHistory.value.filter((sample) => sampledAt - sample.sampledAt <= 120000), { sampledAt, quantity }].slice(-24)
  }

  async function refresh() {
    if (activeRequest) return activeRequest.promise
    loading.value = useDashboard ? !dashboard.value : !snapshot.value
    const controller = new AbortController()
    const promise = (async () => {
      try {
        const [preview, runtime] = await Promise.allSettled([
          useDashboard && snapshot.value ? Promise.resolve(null) : api.demoSnapshot(controller.signal),
          useDashboard ? api.dashboard(controller.signal) : Promise.resolve(null),
        ])
        if (controller.signal.aborted) return
        if (preview.status === 'fulfilled' && preview.value && preview.value.revision !== snapshot.value?.revision) snapshot.value = preview.value
        if (runtime.status === 'fulfilled' && runtime.value) saveDashboard(runtime.value)
        const required = useDashboard ? runtime : preview
        error.value = required.status === 'rejected' ? errorText(required.reason) : ''
      } catch (reason) {
        if (!controller.signal.aborted) error.value = errorText(reason)
      } finally {
        if (!controller.signal.aborted) {
          loading.value = false
          activeRequest = null
        }
      }
    })()
    activeRequest = { controller, promise }
    return promise
  }

  function stop() {
    running = false
    generation += 1
    if (timer !== undefined) window.clearTimeout(timer)
    timer = undefined
    activeRequest?.controller.abort()
    activeRequest = null
    loading.value = false
    document.removeEventListener('visibilitychange', resume)
    window.removeEventListener('online', resume)
  }

  function resume() {
    if (!running || document.hidden || !navigator.onLine) return
    if (timer !== undefined) window.clearTimeout(timer)
    void poll(++generation)
  }

  async function poll(serial: number) {
    if (!document.hidden && navigator.onLine) await refresh()
    if (!running || serial !== generation || document.hidden || !navigator.onLine) return
    const configured = useDashboard ? 5000 : optionalNumber(snapshot.value?.refresh_interval_ms) ?? 2000
    timer = window.setTimeout(() => { void poll(serial) }, Math.min(10000, Math.max(1000, configured)))
  }

  function start(runtimeDashboard = false) {
    stop()
    useDashboard = runtimeDashboard
    running = true
    document.addEventListener('visibilitychange', resume)
    window.addEventListener('online', resume)
    void poll(generation)
  }

  function clear() {
    stop()
    snapshot.value = null
    dashboard.value = null
    inventoryHistory.value = []
    useDashboard = false
    error.value = ''
  }

  return { snapshot, loading, error, sites, dashboard, inventoryHistory, suggestions, observations, simulationCases, operations, forecastsFor, forecastSamplesFor, forecastEvaluation, reportFor, refresh, start, stop, clear }
})
