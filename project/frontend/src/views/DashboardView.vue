<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, AlertTriangle, Bike, ChevronDown, ChevronRight, ClipboardList, Database, Plus, Radio, RefreshCw, Route, ScanLine, Video, Waves } from 'lucide-vue-next'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { useDemoStore } from '@/stores/demo'
import type { ForecastPoint, Site, WorkOrder } from '@/types'
import type { ManualWorkorderPrefill, RegionAsset, RegionRecognition } from '@/types/demo'
import { displayLabel, shortReference, asNumber, capacityOf, errorText, firstValue, formatDate, formatQuantity, inventoryOf, optionalNumber, qualityOf, riskOf, siteId, siteName, sourceOf, statusTone, workorderStatusLabel, workorderTitle } from '@/utils/domain'
import { forecastHorizon, forecastInventory, forecastLabel } from '@/utils/forecast'
import { useResponsiveDrawerSize } from '@/utils/useResponsiveDrawerSize'
import { basisNames, measurementAge, siteMeasurement, sourceNames, updateHintHours, type InventoryBasis } from '@/utils/siteMeasurement'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import CampusMap from '@/components/CampusMap.vue'
import SiteTimeline from '@/components/SiteTimeline.vue'
import TrendChart from '@/components/TrendChart.vue'
import RegionImageDialog from '@/components/RegionImageDialog.vue'
import ManualWorkorderDialog from '@/components/ManualWorkorderDialog.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import InventoryHistory from '@/components/InventoryHistory.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const demo = useDemoStore()
const dashboard = computed(() => demo.dashboard)
const loading = computed(() => demo.loading)
const error = computed(() => demo.error)
const mode = ref<'scenario' | 'quantity' | 'risk'>('scenario')
const basis = ref<InventoryBasis>('operation')
const selectedSite = ref<Site | null>(null)
const inventoryBases = ['operation', 'ai'] as const
const drawerMeasurements = computed(() => {
  const site = selectedSite.value
  return site ? inventoryBases.map((kind) => {
    const measurement = siteMeasurement(site, kind)
    return { kind, ...measurement, age: measurementAge(measurement.at, measurementReferenceAt.value) }
  }) : []
})
const drawerOpen = ref(false)
const drawerSize = useResponsiveDrawerSize(460)
const activeForecastSite = ref<Site | null>(null)
const forecasts = computed<ForecastPoint[]>(() => Array.isArray(activeForecastSite.value?.forecasts) ? activeForecastSite.value.forecasts : [])
const showTideSample = ref(false)
const panelForecasts = computed(() => showTideSample.value && activeForecastSite.value
  ? [...demo.forecastsFor(siteId(activeForecastSite.value))].sort((left, right) => forecastHorizon(left) - forecastHorizon(right))
  : forecasts.value)
const forecastLoading = computed(() => demo.loading && !forecasts.value.length)
const regions = ref<RegionAsset[]>([])
const mappedRegions = computed(() => regions.value.filter((item) => item.map_point))
const selectedRegion = ref<RegionAsset | null>(null)
const regionOpen = ref(false)
const manualOpen = ref(false)
const lastReceipt = ref<WorkOrder | null>(null)
const showHeatmap = ref(true)
const workorderPrefill = ref<ManualWorkorderPrefill | null>(null)
const regionError = ref('')
let pendingWorkorder = false
let pendingReceipt: WorkOrder | null = null

const sites = computed(() => dashboard.value?.sites || [])
const terminalOrderStatuses = new Set(['COMPLETED', 'CANCELLED', 'REJECTED'])
const isStale = computed(() => {
  const timestamp = new Date(String(dashboard.value?.generated_at || '')).getTime()
  return Number.isFinite(timestamp) && Date.now() - timestamp > 5 * 60 * 1000
})
const summary = computed(() => {
  const raw = dashboard.value?.summary || {}
  const inventory = sites.value.map(inventoryOf)
  const capacity = sites.value.map(capacityOf)
  const total = (values: Array<number | null>) => values.length && values.every((value) => value !== null)
    ? values.reduce<number>((sum, value) => sum + (value ?? 0), 0) : null
  return {
    inventory: optionalNumber(firstValue(raw, ['total_inventory', 'inventory_total', 'total_stock'])) ?? total(inventory),
    capacity: optionalNumber(firstValue(raw, ['total_capacity', 'capacity_total'])) ?? total(capacity),
    risks: optionalNumber(firstValue(raw, ['risk_sites', 'risk_site_count', 'at_risk_sites'])) ?? riskSites.value.length,
    orders: optionalNumber(firstValue(raw, ['pending_workorders', 'active_workorders', 'open_workorders'])) ??
      (dashboard.value?.workorder_status_counts ? orderBreakdown.value.reduce((count, item) => count + (terminalOrderStatuses.has(item.status) ? 0 : item.count), 0) : null),
  }
})
const riskRank = (site: Site) => ['CRITICAL', 'HIGH'].includes(riskOf(site)) ? 2 : ['MEDIUM', 'WARNING'].includes(riskOf(site)) ? 1 : 0
const riskSites = computed(() => sites.value.filter(riskRank).sort((left, right) => riskRank(right) - riskRank(left)))
const highRiskCount = computed(() => riskSites.value.filter((site) => riskRank(site) === 2).length)
const orderBreakdown = computed(() => Object.entries(dashboard.value?.workorder_status_counts || {})
  .map(([status, count]) => ({ status, count: asNumber(count) })).filter(({ count }) => count > 0))
const activeOrders = computed(() => (dashboard.value?.workorders || []).filter((order) => !terminalOrderStatuses.has(String(order.status))).slice(0, 5))
const coverage = computed(() => {
  const total = mappedRegions.value.length
  const regional = mappedRegions.value.filter(({ video_kind }) => video_kind === 'regional').length
  const sample = mappedRegions.value.filter(({ video_kind }) => video_kind === 'sample').length
  return { regional, sample, missing: total - regional - sample, total, ratio: total ? Math.round(regional / total * 100) : null }
})
const coverageSegments = computed(() => [
  { label: '区域录像', value: coverage.value.regional, color: 'var(--accent)' },
  { label: '示例录像', value: coverage.value.sample, color: 'var(--cyan)' },
  { label: '未配置录像', value: coverage.value.missing, color: 'var(--instrument-line)' },
])
const fillRatio = computed(() => summary.value.capacity && summary.value.inventory !== null ? Math.round(summary.value.inventory / summary.value.capacity * 100) : null)
const openRouteCount = computed(() => dashboard.value?.routes?.filter(({ is_open }) => is_open === true || is_open === 1 || is_open === '1' || is_open === 'true').length)
const observedSiteCount = computed(() => sites.value.filter((site) => siteMeasurement(site, 'ai').count !== null).length)
const forecastBaseline = computed(() => {
  const site = activeForecastSite.value
  if (!site) return []
  return [
    { label: '当前库存', value: inventoryOf(site) },
    { label: '目标库存', value: optionalNumber(site.target_quantity) },
    { label: '安全库存', value: optionalNumber(site.safety_stock) },
  ]
})
const metricCards = computed(() => [
  { label: '运营库存', value: summary.value.inventory, unit: '辆', note: '业务台账汇总', icon: Bike, tone: 'good' },
  { label: '登记容量', value: summary.value.capacity, unit: '辆', note: `${sites.value.length} 个站点`, icon: Database },
  { label: '风险站点', value: summary.value.risks, unit: '站', note: `其中 ${highRiskCount.value} 站高风险`, icon: AlertTriangle, tone: summary.value.risks ? 'warn' : 'good' },
  { label: '活动工单', value: summary.value.orders, unit: '单', note: '待处理及进行中', icon: ClipboardList },
  { label: '地图点位', value: coverage.value.total || null, unit: '处', note: `${coverage.value.regional} 处已配置区域录像`, icon: Video },
])
function forecastSeries(points: ForecastPoint[]) {
  return [{ name: '推算库存', data: points.map(forecastInventory), color: '#47ddb0' }]
}
const miniSeries = computed(() => forecastSeries(panelForecasts.value))
const drawerSeries = computed(() => forecastSeries(forecasts.value))
const tideSample = computed(() => {
  const offsets = demo.snapshot?.animation?.inventory_offsets ?? []
  const teaching = demo.sites.find((site) => siteId(site) === 'SITE-01')
  const dormitory = demo.sites.find((site) => siteId(site) === 'SITE-04')
  if (!teaching || !dormitory || offsets.length < 2) return null
  const teachingStock = inventoryOf(teaching)
  const dormitoryStock = inventoryOf(dormitory)
  const teachingCapacity = capacityOf(teaching)
  const dormitoryCapacity = capacityOf(dormitory)
  if (teachingStock === null || dormitoryStock === null || teachingCapacity === null || dormitoryCapacity === null) return null
  const minimum = Math.max(-teachingStock, dormitoryStock - dormitoryCapacity)
  const maximum = Math.min(teachingCapacity - teachingStock, dormitoryStock)
  const redistribution = offsets.map((offset) => Math.max(minimum, Math.min(maximum, Math.round(offset))))
  return {
    labels: offsets.map((_, index) => `${index * 5} 分钟`),
    series: [
      { name: '教学北门', color: '#47ddb0', data: redistribution.map((offset) => teachingStock + offset) },
      { name: '东区宿舍', color: '#79d6f4', data: redistribution.map((offset) => dormitoryStock - offset) },
    ],
  }
})
const samplingClock = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
const inventoryLabels = computed(() => demo.inventoryHistory.map((sample) => samplingClock.format(sample.sampledAt)))
const inventoryKeys = computed(() => demo.inventoryHistory.map((sample) => String(sample.sampledAt)))
const inventorySeries = computed(() => [{ name: '运营库存', data: demo.inventoryHistory.map((sample) => sample.quantity) }])
const latestSample = computed(() => demo.inventoryHistory.at(-1))
const measurementReferenceAt = computed(() => latestSample.value?.sampledAt ?? Date.now())
const stationOccupancy = computed(() => sites.value.map((site) => ({
  site, id: String(siteId(site)), name: siteName(site), inventory: inventoryOf(site), capacity: capacityOf(site), utilization: utilization(site),
})).sort((left, right) => (right.utilization ?? -1) - (left.utilization ?? -1)))
const showInventoryTrend = computed(() => inventorySeries.value[0].data.filter((value) => value !== null).length >= 2)
const mapStockBars = computed(() => stationOccupancy.value.filter(({ inventory }) => inventory !== null)
  .sort((left, right) => (right.inventory ?? 0) - (left.inventory ?? 0)).slice(0, 4))
const mapStockLabels = computed(() => mapStockBars.value.map(({ name }) => name))
const mapStockSeries = computed(() => [{
  name: '运营库存', kind: 'bar' as const, color: '#79d6f4', data: mapStockBars.value.map(({ inventory }) => inventory),
}])
const snapshotTime = computed(() => {
  const timestamp = Date.parse(dashboard.value?.generated_at || '')
  return Number.isFinite(timestamp) ? samplingClock.format(timestamp) : '—'
})

function selectForecast(event: Event) {
  const id = (event.target as HTMLSelectElement).value
  activeForecastSite.value = sites.value.find((site) => String(siteId(site)) === id) ?? null
}

function openQuantityLayer(kind: InventoryBasis) {
  mode.value = 'quantity'
  basis.value = kind
}

function scrollToOverview() {
  const target = document.getElementById('operations-overview')
  if (!target) return
  window.history.replaceState(window.history.state, '', '#operations-overview')
  target.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function load() {
  return demo.refresh()
}

function openSite(site: Site) {
  selectedSite.value = site
  drawerOpen.value = true
  activeForecastSite.value = site
}

watch(() => {
  const id = route.query.site
  return typeof id === 'string' && sites.value.some((site) => String(siteId(site)) === id) ? id : undefined
}, (id) => {
  const site = sites.value.find((item) => String(siteId(item)) === id)
  if (site) openSite(site)
}, { immediate: true })

function utilization(site: Site) {
  const inventory = inventoryOf(site)
  const capacity = capacityOf(site)
  return inventory === null || !capacity ? null : Math.min(100, Math.max(0, inventory / capacity * 100))
}

let regionSelection = 0
async function openRegion(regionId: string) {
  const serial = ++regionSelection
  const region = regions.value.find((item) => item.id === regionId)
  regionError.value = ''
  if (region) {
    selectedRegion.value = region
    regionOpen.value = true
  }
  try {
    const catalog = await api.regions()
    if (serial !== regionSelection) return
    regions.value = catalog
    const updated = catalog.find((item) => item.id === regionId)
    if (updated) {
      selectedRegion.value = updated
      if (!region) regionOpen.value = true
    } else if (!region) regionError.value = '找不到该监控点的录像配置'
  } catch (reason) {
    if (serial === regionSelection && !region) regionError.value = errorText(reason)
  }
}

function createRegionWorkorder({ region, result }: { region: RegionAsset; result: RegionRecognition }) {
  const suggestion = result.suggestion
  if (suggestion.type !== 'BIKE_TRANSFER') return
  workorderPrefill.value = {
    source_site_id: suggestion.direction === 'OUT' ? suggestion.site_id : undefined,
    target_site_id: suggestion.direction === 'IN' ? suggestion.site_id : undefined,
    planned_quantity: suggestion.recommended_quantity,
    reason: `${region.name}识别${result.count}辆，${suggestion.reason}；模型规则 ${result.rule_version}`,
  }
  regionOpen.value = false
  pendingWorkorder = true
}

function regionClosed() {
  if (!pendingWorkorder || regionOpen.value) return
  pendingWorkorder = false
  manualOpen.value = true
}

function manualClosed() {
  if (!pendingReceipt) return
  const id = String(pendingReceipt.id)
  pendingReceipt = null
  void router.push({ path: '/dispatch', query: { tab: 'workorders', order: id } })
}

function manualSaved(order: WorkOrder) {
  lastReceipt.value = order
  void load()
}

watch(sites, (items) => {
  const current = activeForecastSite.value
  activeForecastSite.value = (current && items.find((site) => String(siteId(site)) === String(siteId(current))))
    || items.find((site) => site.forecasts?.some((point) => forecastInventory(point) !== null)) || items[0] || null
  if (selectedSite.value) {
    selectedSite.value = items.find((site) => String(siteId(site)) === String(siteId(selectedSite.value as Site))) || null
    if (!selectedSite.value) drawerOpen.value = false
  }
}, { immediate: true })

onMounted(() => {
  demo.start(true)
  void api.regions().then((items) => { regions.value = items }).catch((reason) => { regionError.value = errorText(reason) })
})

onBeforeUnmount(demo.stop)
</script>

<template>
  <div class="page dashboard-page">
    <div class="dashboard-hero">
      <header class="dashboard-heading">
        <div class="command-identity"><div><Radio aria-hidden="true" /></div><span>CampusFlow V1.0<small>校园潮汐预测与智能调度平台</small></span></div>
        <div class="dashboard-title"><h1>全校调度大屏</h1><p>校园运力态势与调度中枢</p></div>
        <div class="command-status">
          <span class="snapshot-status" :class="{ stale: isStale || error }"><i />{{ error ? '快照更新失败' : isStale ? '快照可能过期' : dashboard ? '数据已同步' : '连接数据' }}</span>
          <time :datetime="dashboard?.generated_at">{{ snapshotTime }} <small>北京时间</small></time>
        </div>
      </header>

      <DataState v-if="!dashboard" :loading="loading" :error="error" @retry="load()" />
      <template v-else>
        <PageMetrics class="command-metrics" label="校园关键指标" :items="metricCards" />
        <div class="command-grid">
          <section class="panel map-panel" aria-label="校园地图">
            <div v-if="regionError || error" class="map-notices" aria-live="polite">
              <div v-if="regionError" class="error-banner"><AlertTriangle aria-hidden="true" /><span>{{ regionError }}</span></div>
              <div v-if="error" class="error-banner"><AlertTriangle aria-hidden="true" /><span>刷新失败，当前显示最后一次有效快照。{{ error }}</span></div>
            </div>
            <CampusMap :regions="regions" :sites="sites" :map-mode="mode" :basis="basis" :selected-region-id="regionOpen ? selectedRegion?.id : undefined" :show-heatmap="showHeatmap" @region-select="openRegion">
              <template #controls>
                <div class="map-control-group">
                  <button type="button" class="btn heat-toggle" :class="{ active: showHeatmap }" :aria-pressed="showHeatmap" @click="showHeatmap = !showHeatmap">热力图</button>
                  <div class="segmented" role="group" aria-label="热力模式">
                    <button type="button" :aria-pressed="mode === 'scenario'" :class="{ active: mode === 'scenario' }" @click="mode = 'scenario'">分布示意</button>
                    <button v-for="kind in inventoryBases" :key="kind" type="button" :aria-pressed="mode === 'quantity' && basis === kind" :class="{ active: mode === 'quantity' && basis === kind }" @click="openQuantityLayer(kind)">{{ basisNames[kind] }}</button>
                    <button type="button" :aria-pressed="mode === 'risk'" :class="{ active: mode === 'risk' }" @click="mode = 'risk'">风险</button>
                  </div>
                </div>
              </template>
              <template #tools><button type="button" class="btn map-refresh" aria-label="刷新快照" title="刷新快照" :disabled="loading" @click="load()"><RefreshCw aria-hidden="true" /></button></template>
            </CampusMap>
          </section>

          <div class="command-wing command-wing-left">
            <section class="panel inventory-trend" aria-label="运营库存走势">
              <div class="panel-header"><h2 class="panel-title"><Activity aria-hidden="true" />库存走势</h2><span class="panel-counter">{{ showTideSample ? '潮汐演示' : showInventoryTrend ? '近 2 分钟' : '库存较多的站点' }}</span></div>
              <div class="instrument-body">
                <div class="meter-reading"><strong>{{ formatQuantity(summary.inventory) }}</strong><span>{{ fillRatio === null ? '台账容量使用率缺测' : `台账容量使用率 ${fillRatio}%` }}</span></div>
                <TrendChart v-if="showTideSample && tideSample" :labels="tideSample.labels" :series="tideSample.series" :height="154" transition-key="inventory-tide-sample" compact />
                <TrendChart v-else-if="showInventoryTrend" :labels="inventoryLabels" :point-keys="inventoryKeys" :series="inventorySeries" :height="154" :show-legend="false" transition-key="inventory-trend" compact />
                <TrendChart v-else-if="mapStockBars.length" :labels="mapStockLabels" :series="mapStockSeries" :height="154" :show-legend="false" transition-key="inventory-snapshot" compact />
                <p v-else class="command-empty">等待库存快照</p>
                <div class="instrument-note inventory-chart-footer">
                  <span>{{ showTideSample ? '两站之间的模拟流动' : latestSample ? `${inventoryKeys.length} 次采样 · ${samplingClock.format(latestSample.sampledAt)} 更新` : '页面可见时约每 5 秒采样' }}</span>
                  <button v-if="tideSample" type="button" class="btn btn-sm" :aria-pressed="showTideSample" @click="showTideSample = !showTideSample">{{ showTideSample ? '返回实况' : '看潮汐演示' }}</button>
                </div>
              </div>
            </section>

            <section class="panel coverage-panel">
              <div class="panel-header"><h2 class="panel-title"><ScanLine aria-hidden="true" />录像配置</h2><span class="panel-counter">{{ coverage.total }} 处</span></div>
              <div class="instrument-body">
                <div class="coverage-content">
                  <div class="coverage-ring" aria-hidden="true">
                    <svg viewBox="0 0 100 100">
                      <circle cx="50" cy="50" r="43" pathLength="100" class="coverage-ring-track" />
                      <circle v-for="(entry, index) in coverageSegments.slice(0, 2)" :key="entry.label" cx="50" cy="50" r="43" pathLength="100"
                        :stroke="entry.color" :stroke-dasharray="`${coverage.total ? entry.value / coverage.total * 100 : 0} 100`" :stroke-dashoffset="index ? -(coverage.total ? coverage.regional / coverage.total * 100 : 0) : 0" />
                      <circle cx="50" cy="50" r="34" pathLength="100" class="coverage-ring-ticks" />
                    </svg>
                    <span><strong>{{ coverage.ratio === null ? '—' : `${coverage.ratio}%` }}</strong><small>区域录像</small></span>
                  </div>
                  <dl class="coverage-key">
                    <div v-for="entry in coverageSegments" :key="entry.label"><dt><i :style="{ background: entry.color }" />{{ entry.label }}</dt><dd>{{ coverage.total ? entry.value : '—' }}</dd></div>
                  </dl>
                </div>
                <p class="instrument-note">点击地图标签或搜索点位查看录像</p>
              </div>
            </section>
            <section class="panel network-coverage">
              <div class="panel-header"><h2 class="panel-title"><Route aria-hidden="true" />路网与观测</h2></div>
              <dl class="paired-readouts instrument-body">
                <div><dt>开放线路方向</dt><dd>{{ openRouteCount ?? '—' }} <small>条</small></dd></div>
                <div><dt>有 AI 计数的站点</dt><dd>{{ observedSiteCount }}<small> / {{ sites.length }} 站</small></dd></div>
              </dl>
            </section>
          </div>

          <div class="command-wing command-wing-right">
            <section class="panel risk-panel">
              <div class="panel-header"><h2 class="panel-title"><AlertTriangle aria-hidden="true" />风险队列</h2><span class="panel-counter">{{ highRiskCount }} 站高风险</span></div>
              <div class="risk-list">
                <button v-for="site in riskSites" :key="String(siteId(site))" type="button" @click="openSite(site)">
                  <span class="risk-rail" :class="`rail-${statusTone(riskOf(site))}`" />
                  <span class="risk-site"><strong>{{ siteName(site) }}</strong><small>{{ displayLabel(riskOf(site)) }} · {{ displayLabel(qualityOf(site)) }}</small></span>
                  <span class="risk-stock"><strong>{{ inventoryOf(site) ?? '—' }}</strong><small>/ {{ capacityOf(site) ?? '—' }} 辆</small></span>
                  <ChevronRight aria-hidden="true" />
                </button>
                <p v-if="!riskSites.length" class="command-empty">暂无预警或高风险站点</p>
              </div>
            </section>

            <section class="panel forecast-mini">
              <div class="panel-header"><h2 class="panel-title"><Waves aria-hidden="true" />潮汐预测</h2><RouterLink v-if="['DISP', 'AI', 'RO'].includes(auth.role)" class="panel-link" to="/forecasts">详情 <ChevronRight aria-hidden="true" /></RouterLink></div>
              <div class="instrument-body">
                <select class="forecast-site-select" aria-label="选择大屏预测站点" :value="activeForecastSite ? String(siteId(activeForecastSite)) : ''" @change="selectForecast">
                  <option v-if="!sites.length" value="">暂无站点</option>
                  <option v-for="site in sites" :key="String(siteId(site))" :value="String(siteId(site))">{{ siteName(site) }}</option>
                </select>
                <template v-if="panelForecasts.some((point) => forecastInventory(point) !== null)">
                  <p v-if="showTideSample" class="chart-sample-label">潮汐演示样例</p>
                  <TrendChart :labels="panelForecasts.map(forecastLabel)" :series="miniSeries" :transition-key="`${activeForecastSite?.id ?? ''}:${showTideSample}`" :height="156" :show-legend="false" compact />
                  <div class="mini-values"><div v-for="point in panelForecasts" :key="forecastLabel(point)"><span>{{ forecastHorizon(point) || '—' }} 分钟</span><strong>{{ forecastInventory(point) ?? '—' }}</strong></div></div>
                </template>
                <template v-else>
                  <p class="command-empty">{{ showTideSample ? '本站暂无预测演示样例' : '本站尚无已保存的预测' }}</p>
                  <dl v-if="!showTideSample && forecastBaseline.length" class="forecast-baseline">
                    <div v-for="item in forecastBaseline" :key="item.label"><dt>{{ item.label }}</dt><dd>{{ formatQuantity(item.value) }}</dd></div>
                  </dl>
                </template>
              </div>
            </section>
          </div>
        </div>
        <div class="command-divider"><a class="overview-jump btn" href="#operations-overview" @click.prevent="scrollToOverview">查看运营概况 <ChevronDown aria-hidden="true" /></a></div>
      </template>
    </div>

    <section v-if="dashboard" id="operations-overview" class="dashboard-overview" aria-label="运营概况">
      <header class="overview-header">
        <div><h2>运营概况</h2><p>查看站点存量、工单进度和调度建议</p></div>
        <div class="page-actions">
          <button v-if="auth.role === 'DISP'" class="btn btn-primary" @click="workorderPrefill = null; manualOpen = true"><Plus aria-hidden="true" />手动创建工单</button>
          <RouterLink v-if="['ADM', 'DISP'].includes(auth.role)" class="btn" to="/inventory-settings">库存与参数</RouterLink>
        </div>
      </header>
      <div class="dashboard-layout">
        <section class="panel occupancy-panel" aria-label="站点库存与容量">
          <div class="panel-header"><h3 class="panel-title"><Database aria-hidden="true" />站点库存与容量</h3><span class="panel-counter">{{ stationOccupancy.length }} 站</span></div>
          <div class="occupancy-body">
            <div class="occupancy-labels" aria-hidden="true"><span>站点</span><span>容量使用率</span><span>库存 / 容量</span></div>
            <button v-for="row in stationOccupancy" :key="row.id" class="occupancy-row" type="button" @click="openSite(row.site)">
              <strong>{{ row.name }}</strong>
              <span class="occupancy-meter"><i v-if="row.utilization !== null" :style="{ transform: `scaleX(${row.utilization / 100})` }" :class="`tone-${statusTone(riskOf(row.site))}`" /><span>{{ row.utilization === null ? '缺测' : `${Math.round(row.utilization)}%` }}</span></span>
              <span class="occupancy-readout">{{ row.inventory ?? '—' }} / {{ row.capacity ?? '—' }}</span>
            </button>
            <p v-if="!stationOccupancy.length" class="command-empty">暂无站点库存记录</p>
            <InventoryHistory :sites="sites" />
          </div>
        </section>
        <section class="panel activity-panel">
          <div class="panel-header"><h3 class="panel-title"><ClipboardList aria-hidden="true" />待办工单</h3>
            <RouterLink v-if="['DISP', 'ACC', 'RO', 'OPS'].includes(auth.role)" class="panel-link" :to="auth.role === 'OPS' ? '/my-workorders' : '/dispatch?tab=workorders'">查看全部 <ChevronRight aria-hidden="true" /></RouterLink>
          </div>
          <dl v-if="orderBreakdown.length" class="order-breakdown"><div v-for="item in orderBreakdown" :key="item.status" :class="`tone-${statusTone(item.status)}`"><dt>{{ workorderStatusLabel({ id: '', status: item.status }) }}</dt><dd>{{ item.count }}</dd></div></dl>
          <div class="activity-list">
            <div v-for="order in activeOrders" :key="String(order.id)"><i :class="`tone-${statusTone(order.status)}`" /><span><strong>{{ workorderTitle(order) }}</strong><small>{{ workorderStatusLabel(order) }} · {{ formatDate(order.updated_at || order.created_at) }}</small></span><SourceTag :source="sourceOf(order)" compact /></div>
            <p v-if="!activeOrders.length" class="command-empty">暂无待处理或进行中的工单</p>
          </div>
          <RouterLink v-if="lastReceipt" class="dashboard-receipt" :to="{ path: '/dispatch', query: { tab: 'workorders', order: String(lastReceipt.id) } }">查看最近工单回执 <ChevronRight aria-hidden="true" /></RouterLink>
        </section>
        <AiAdvicePanel class="dashboard-advice" scope="dashboard" title="AI 调度建议" />
      </div>
    </section>

    <el-drawer v-model="drawerOpen" :title="selectedSite ? siteName(selectedSite) : '站点详情'" :size="drawerSize" destroy-on-close>
      <template v-if="selectedSite">
        <div class="drawer-site-head"><div><span class="section-label">站点 {{ shortReference(siteId(selectedSite)) }}</span><h2>{{ siteName(selectedSite) }}</h2></div></div>
        <RouterLink v-if="['ADM', 'DISP'].includes(auth.role)" class="btn btn-sm" :to="{ path: '/inventory-settings', query: { site: String(siteId(selectedSite)) } }">维护本站库存与参数</RouterLink>
        <div class="dual-inventory">
          <button v-for="measurement in drawerMeasurements" :key="measurement.kind" type="button"
            :aria-pressed="mode === 'quantity' && basis === measurement.kind"
            :class="{ active: mode === 'quantity' && basis === measurement.kind }" @click="openQuantityLayer(measurement.kind)">
            <span>{{ basisNames[measurement.kind] }}</span>
            <strong v-if="measurement.count !== null">{{ measurement.count }}<small>辆</small></strong>
            <p v-else>{{ measurement.missingReason }}</p>
            <p>{{ measurement.source ? sourceNames[measurement.source] : '来源未记录' }}</p>
            <p>{{ measurement.kind === 'ai' ? '观测时间' : '台账时间' }} {{ measurement.at ? formatDate(measurement.at) : '未记录' }}</p>
            <p v-if="measurement.count !== null && measurement.age !== null && measurement.age >= updateHintHours[measurement.kind]">
              距今 {{ measurement.age }} 小时 · 提示阈值 {{ updateHintHours[measurement.kind] }} 小时
            </p>
          </button>
        </div>
        <div class="data-grid drawer-grid">
          <div class="data-cell"><div class="data-label">最大容量</div><div class="data-value">{{ formatQuantity(capacityOf(selectedSite)) }}</div></div>
          <div class="data-cell"><div class="data-label">容量使用率</div><div class="data-value">{{ utilization(selectedSite) === null ? '未测量' : `${utilization(selectedSite)?.toFixed(1)}%` }}</div></div>
          <div class="data-cell"><div class="data-label">库存阈值风险</div><div class="data-value"><StatusBadge :label="riskOf(selectedSite)" :tone="statusTone(riskOf(selectedSite))" /></div></div>
          <div class="data-cell"><div class="data-label">站点最近观测质量</div><div class="data-value">{{ displayLabel(qualityOf(selectedSite)) }}</div></div>
        </div>
        <div v-if="utilization(selectedSite) !== null" class="capacity-track"><i :style="{ width: `${utilization(selectedSite)}%` }" /><span :style="{ left: `${utilization(selectedSite)}%` }" /></div>
        <div class="drawer-section"><div class="drawer-section-title">三窗预测 <span>待验证</span></div><DataState :loading="forecastLoading" :empty="!forecasts.length" empty-title="预测不可用"><TrendChart :labels="forecasts.map(forecastLabel)" :series="drawerSeries" :height="190" :show-legend="false" /><div class="drawer-forecast-values"><div v-for="point in forecasts" :key="forecastLabel(point)"><span>{{ forecastLabel(point) }}</span><strong>{{ forecastInventory(point) ?? '未测量' }} <small>辆</small></strong></div></div></DataState></div>
        <SiteTimeline v-if="drawerOpen" class="drawer-section" :site-id="String(siteId(selectedSite))" />
        <AiAdvicePanel v-if="drawerOpen" class="drawer-section" scope="site" :item-id="String(siteId(selectedSite))" title="AI 站点建议" />
      </template>
    </el-drawer>
    <RegionImageDialog v-model="regionOpen" :region="selectedRegion" @create-workorder="createRegionWorkorder" @closed="regionClosed" />
    <ManualWorkorderDialog v-model="manualOpen" :prefill="workorderPrefill" @saved="manualSaved" @open-order="pendingReceipt = $event" @closed="manualClosed" />
  </div>
</template>

<style scoped>
.dashboard-page {
  max-width: none;
  padding: 0;
  --command-gutter: clamp(12px, 2.2vw, 36px);
  background-color: #070f19;
  background-image: radial-gradient(ellipse 74% 44% at 50% 0%, #123c5266, transparent 90%), var(--workspace-grid);
  background-size: auto, var(--workspace-grid-size);
}
.dashboard-hero, .dashboard-overview { width: min(100%, 1920px); margin-inline: auto; padding-inline: var(--command-gutter); }
.dashboard-hero { padding-top: 14px; }
.dashboard-heading { position: relative; isolation: isolate; display: grid; min-height: 79px; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); align-items: center; gap: 18px; margin-bottom: 12px; }
.dashboard-heading::before, .dashboard-heading::after {
  position: absolute;
  z-index: -1;
  top: 14px;
  width: 46%;
  height: 62px;
  content: '';
  background: linear-gradient(90deg, #71d3f150, #82dff4cf);
  clip-path: polygon(0 39px, 37% 39px, calc(37% + 13px) 27px, 72% 27px, calc(72% + 13px) 14px, 100% 14px, 100% 15px, calc(72% + 14px) 15px, calc(72% + 1px) 28px, calc(37% + 14px) 28px, calc(37% + 1px) 40px, 0 40px, 0 51px, 24% 51px, calc(24% + 11px) 61px, 61% 61px, 61% 62px, calc(24% + 10px) 62px, calc(24% - 1px) 52px, 0 52px);
  pointer-events: none;
}
.dashboard-heading::before { left: 0; }
.dashboard-heading::after { right: 0; transform: scaleX(-1); }
.command-identity, .command-status { display: flex; align-items: center; gap: 9px; }
.command-identity { justify-self: start; margin-left: 42px; padding-right: 8px; color: var(--text); font-size: 14px; font-weight: 670; background: #0a1722; }
.command-identity > div { display: grid; flex: none; width: 33px; height: 33px; place-items: center; color: var(--cyan); background: #0d2232; border: 1px solid var(--instrument-line); border-radius: var(--radius-xs); }
.command-identity svg { width: 17px; height: 17px; }
.command-identity small { display: block; color: var(--muted); font-size: 10px; font-weight: 400; }
.dashboard-title { position: relative; min-width: 0; padding: 8px clamp(16px, 4vw, 80px); text-align: center; isolation: isolate; }
.dashboard-title::before { position: absolute; z-index: -1; inset: 0; content: ''; background: var(--scan-texture), linear-gradient(90deg, #102839, #1c4a60 48%, #102839); border-block: 1px solid #63c5e099; clip-path: polygon(0 0, 100% 0, 100% 50%, calc(100% - 22px) 100%, 22px 100%, 0 50%); }
.dashboard-title::after { position: absolute; bottom: -4px; left: 30%; width: 40%; height: 4px; background: var(--trace-stripes); content: ''; }
.dashboard-title h1 { color: #e3f6ff; font-size: clamp(25px, 3vw, 43px); font-weight: 760; line-height: 1.13; letter-spacing: .11em; text-shadow: 0 0 20px #6ad8fa40; }
.dashboard-title p { margin-top: 6px; color: #a1c2d5; font-size: 11px; }
.command-status { justify-content: flex-end; justify-self: end; flex-wrap: wrap; padding-left: 7px; background: #0a1722; }
.command-status time { text-align: right; color: var(--text); font: 14px var(--mono); white-space: nowrap; }
.command-status time small { display: block; color: var(--muted); font: 10px var(--font-ui); }
.snapshot-status { display: inline-flex; align-items: center; gap: 6px; padding: 5px 8px; color: var(--accent); border: 1px solid var(--accent-line); background: var(--accent-dim); border-radius: var(--radius-xs); font-size: 11px; white-space: nowrap; }
.snapshot-status i { flex: none; width: 6px; height: 6px; background: currentColor; border-radius: 50%; }
.snapshot-status.stale { color: var(--amber); background: var(--surface-soft); border-color: var(--instrument-line); }

.command-metrics { margin-bottom: 12px; }
.command-grid { display: grid; grid-template-columns: minmax(216px, 1fr) minmax(0, 2.8fr) minmax(216px, 1fr); grid-template-areas: 'left map right'; min-height: clamp(565px, calc(100dvh - 267px), 815px); gap: 12px; }
.command-wing { display: flex; min-width: 0; flex-direction: column; gap: 12px; }
.command-wing-left { grid-area: left; }
.command-wing-right { grid-area: right; }
.command-wing .inventory-trend, .command-wing .forecast-mini { flex: 1; }
.map-panel { grid-area: map; isolation: isolate; min-height: 0; }
.dashboard-page :is(.map-panel, .command-wing .panel, .dashboard-layout > .panel) { background: #0a1723; border-color: var(--instrument-line); border-radius: var(--radius-xs); }
.dashboard-page :is(.command-wing, .dashboard-layout) .panel-header { min-height: 41px; gap: 6px; padding: 8px 11px; border-bottom-color: var(--instrument-line); }
.dashboard-page :is(.command-wing, .dashboard-layout) .panel-title { gap: 6px; font-size: 14px; font-weight: 660; }
.dashboard-page :is(.command-wing, .dashboard-layout) .panel-title svg { flex: none; width: 15px; height: 15px; color: var(--cyan); }
.map-notices { position: absolute; z-index: 8; top: 52px; left: 12px; right: 12px; display: grid; justify-items: start; gap: 6px; pointer-events: none; }
.map-notices .error-banner { max-width: 100%; background: var(--surface-raised); }
.map-refresh.btn { flex: none; display: grid; width: 34px; min-height: 34px; padding: 0; place-items: center; background: transparent; border-color: var(--line); box-shadow: none; }
.map-refresh.btn:hover:not(:disabled) { color: var(--accent); background: var(--accent-dim); border-color: var(--accent-line); }
.map-control-group { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; }
.map-control-group .segmented { display: flex; flex-wrap: wrap; padding: 2px; }
.map-control-group .segmented button, .heat-toggle.btn { min-height: 28px; padding-inline: 8px; font-size: 11px; white-space: nowrap; }
.heat-toggle.btn.active { color: var(--accent); background: var(--accent-dim); border-color: var(--accent-line); box-shadow: none; }

.instrument-body { display: grid; min-width: 0; gap: 7px; padding: 10px 11px; }
.inventory-trend .instrument-body, .forecast-mini .instrument-body { align-content: start; }
.meter-reading { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 8px; }
.meter-reading strong { color: var(--accent); font: 650 clamp(17px, 1.7vw, 24px) var(--mono); }
.meter-reading span, .instrument-note, .panel-counter { color: var(--muted); font-size: 11px; }
.instrument-note { padding-top: 6px; border-top: 1px solid var(--line); }
.inventory-chart-footer { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; }
.inventory-chart-footer .btn { min-height: 30px; white-space: nowrap; }
.chart-sample-label { color: var(--amber); font-size: 11px; }
.command-empty { padding: 13px 6px; color: var(--muted); font-size: 12px; text-align: center; }
.coverage-content { display: grid; grid-template-columns: minmax(60px, .95fr) minmax(0, 1.1fr); align-items: center; gap: 10px; }
.coverage-ring { position: relative; display: grid; width: min(100%, 118px); margin: 0 auto; place-items: center; aspect-ratio: 1; }
.coverage-ring svg { position: absolute; inset: 0; width: 100%; transform: rotate(-90deg); }
.coverage-ring circle { fill: none; stroke-width: 7; transition: stroke-dasharray var(--motion-chart), stroke-dashoffset var(--motion-chart); }
.coverage-ring-track { stroke: var(--instrument-line); }
.coverage-ring .coverage-ring-ticks { stroke: #9ee6f6a3; stroke-width: 2; stroke-dasharray: .5 2.625; }
.coverage-ring span { display: grid; justify-items: center; gap: 2px; }
.coverage-ring strong { color: var(--accent); font: 650 clamp(15px, 1.5vw, 23px) var(--mono); }
.coverage-ring small { color: var(--muted); font-size: 9px; }
.coverage-key { display: grid; gap: 8px; margin: 0; }
.coverage-key > div { display: flex; justify-content: space-between; gap: 4px; }
.coverage-key dt { display: flex; align-items: center; gap: 5px; color: var(--text-soft); font-size: 11px; }
.coverage-key i { flex: none; width: 6px; height: 6px; border-radius: 50%; }
.coverage-key dd { margin: 0; color: var(--text); font: 12px var(--mono); }
.paired-readouts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0; }
.paired-readouts > div + div { padding-left: 9px; border-left: 1px solid var(--line); }
.paired-readouts dt { color: var(--muted); font-size: 11px; }
.paired-readouts dd { margin: 3px 0 0; color: var(--cyan); font: 650 21px var(--mono); }
.paired-readouts small { color: var(--text-soft); font: 11px var(--font-ui); }
.risk-list { max-height: 258px; overflow-y: auto; scrollbar-width: thin; }
.risk-list button { position: relative; display: flex; width: 100%; min-height: 43px; align-items: center; gap: 7px; padding: 5px 9px 5px 12px; text-align: left; cursor: pointer; background: transparent; border: 0; border-bottom: 1px solid var(--line); }
.risk-list button:last-child { border-bottom: 0; }
.risk-list button:hover { background: #152c3d; }
.risk-rail { position: absolute; left: 0; width: 2px; height: 17px; background: var(--muted); }
.risk-rail.rail-red { background: var(--red); }
.risk-rail.rail-amber { background: var(--amber); }
.risk-site { flex: 1; min-width: 0; }
.risk-site strong, .activity-list strong { display: block; overflow: hidden; font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.risk-site small, .activity-list small { display: block; margin-top: 2px; color: var(--muted); font-size: 10px; }
.risk-stock { text-align: right; white-space: nowrap; }
.risk-stock strong { color: var(--text); font: 650 14px var(--mono); }
.risk-stock small { color: var(--muted); font-size: 9px; }
.risk-list button > svg { flex: none; width: 12px; height: 12px; color: var(--cyan); }
.forecast-site-select { width: 100%; min-width: 0; padding: 5px 6px; color: var(--text-soft); font-size: 12px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-xs); }
.forecast-baseline { display: grid; margin: 0; border-top: 1px solid var(--line); }
.forecast-baseline > div { display: flex; justify-content: space-between; gap: 6px; padding: 8px 2px; border-bottom: 1px solid var(--line); }
.forecast-baseline dt { color: var(--text-soft); font-size: 11px; }
.forecast-baseline dd { margin: 0; color: var(--cyan); font: 12px var(--mono); }
.mini-values { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); padding-top: 6px; border-top: 1px solid var(--line); }
.mini-values > div { display: grid; justify-items: center; gap: 2px; border-right: 1px solid var(--line); }
.mini-values > div:last-child { border-right: 0; }
.mini-values span { color: var(--muted); font-size: 10px; }
.mini-values strong { color: var(--cyan); font: 630 14px var(--mono); }
.panel-link { display: inline-flex; flex: none; align-items: center; gap: 3px; color: var(--text-soft); font-size: 11px; }
.panel-link:hover { color: var(--cyan); }
.panel-link svg { width: 12px; height: 12px; }

.command-divider { display: flex; align-items: center; gap: 12px; padding: 12px 0; }
.command-divider::before, .command-divider::after { flex: 1; height: 1px; background: var(--instrument-line); content: ''; }
.overview-jump.btn { min-height: 32px; padding-inline: 11px; font-size: 12px; white-space: nowrap; }
.overview-jump svg { width: 14px; height: 14px; }
.dashboard-overview { padding-top: 13px; padding-bottom: 38px; scroll-margin-top: 12px; }
.overview-header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 13px; }
.overview-header h2 { font-size: clamp(22px, 2.2vw, 29px); }
.overview-header p { margin-top: 3px; color: var(--muted); font-size: 12px; }
.dashboard-layout { display: grid; grid-template-columns: minmax(0, 1.75fr) minmax(0, 1fr); align-items: start; gap: 12px; }
.occupancy-panel { grid-row: span 2; }
.occupancy-body { display: grid; padding: 9px 12px 12px; }
.occupancy-labels, .occupancy-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(64px, 1.2fr) minmax(55px, .55fr); align-items: center; gap: 8px; }
.occupancy-labels { padding: 4px 6px 7px; color: var(--muted); font-size: 11px; }
.occupancy-labels span:last-child, .occupancy-readout { text-align: right; }
.occupancy-row { min-height: 38px; padding: 4px 6px; text-align: left; background: transparent; border: 0; border-top: 1px solid var(--line); cursor: pointer; }
.occupancy-row:hover { background: #152c3d; }
.occupancy-row strong { font-size: 12px; font-weight: 550; }
.occupancy-meter { position: relative; min-width: 0; background: #183247; }
.occupancy-meter i { position: absolute; inset: 0; background: currentColor; border: 0; opacity: .26; transform-origin: left; transition: transform var(--motion-chart) var(--ease-out); }
.occupancy-meter > span { position: relative; display: block; padding: 3px 6px; color: var(--text); font: 11px var(--mono); }
.occupancy-readout { color: var(--text-soft); font: 12px var(--mono); }
.order-breakdown { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 9px 11px; border-bottom: 1px solid var(--line); }
.order-breakdown > div { display: flex; align-items: center; gap: 7px; padding: 4px 6px; font-size: 11px; border-radius: var(--radius-xs); }
.order-breakdown dd { margin: 0; font: 650 12px var(--mono); }
.activity-list > div { display: flex; align-items: flex-start; gap: 7px; padding: 8px 11px; border-bottom: 1px solid var(--line); }
.activity-list > div:last-child { border-bottom: 0; }
.activity-list > div > i { flex: none; width: 5px; height: 5px; margin-top: 5px; background: currentColor; border-radius: 50%; }
.activity-list > div > span:not(.source-tag) { flex: 1; min-width: 0; }
.dashboard-receipt { display: flex; align-items: center; justify-content: space-between; padding: 9px 11px; color: var(--accent); font-size: 12px; border-top: 1px solid var(--line); }
.dashboard-receipt svg { width: 13px; height: 13px; }
.drawer-site-head { display: flex; align-items: flex-start; justify-content: space-between; margin-bottom: 20px; }
.drawer-site-head h2 { margin-top: 7px; font-size: 24px; font-weight: 560; }
.dual-inventory { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 16px; }
.dual-inventory button { padding: 16px; color: var(--text); text-align: left; cursor: pointer; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 7px; }
.dual-inventory button.active { background: var(--accent-dim); border-color: rgba(71,221,176,.25); }
.dual-inventory span { color: var(--text-soft); font-size: 10px; }
.dual-inventory strong { display: block; margin-top: 8px; font-family: var(--mono); font-size: 28px; font-weight: 500; }
.dual-inventory strong small { margin-left: 4px; color: var(--muted); font-size: 10px; }
.dual-inventory p { margin-top: 5px; color: var(--text-soft); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.drawer-grid { grid-template-columns: repeat(2, 1fr); }
.capacity-track { position: relative; height: 3px; margin: 18px 3px; background: #1a252f; }
.capacity-track i { display: block; height: 100%; background: var(--accent); }
.capacity-track span { position: absolute; top: -3px; width: 1px; height: 9px; background: #c8f9e9; }
.drawer-section { margin-top: 24px; padding-top: 18px; border-top: 1px solid var(--line); }
.drawer-section-title { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; font-size: 12px; }
.drawer-section-title svg { width: 14px; color: var(--accent); }
.drawer-section-title span { margin-left: auto; color: var(--amber); font-family: var(--mono); font-size: 8px; }
.drawer-forecast-values { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.drawer-forecast-values > div { padding: 10px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 5px; }
.drawer-forecast-values span { display: block; color: var(--muted); font-size: 9px; }
.drawer-forecast-values strong { display: block; margin-top: 5px; font-family: var(--mono); font-size: 13px; font-weight: 500; }
.drawer-forecast-values small { color: var(--muted); font-size: 8px; }

@media (max-width: 1060px) {
  .command-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-areas: 'map map' 'left right'; gap: 9px; }
  .command-wing { gap: 9px; }
}
@media (max-width: 660px) {
  .dashboard-heading { min-height: 72px; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; padding-left: 38px; }
  .dashboard-heading::before, .dashboard-heading::after { display: none; }
  .command-identity { display: none; }
  .dashboard-title { padding: 8px 6px; }
  .dashboard-title h1 { font-size: clamp(20px, 5.8vw, 31px); letter-spacing: .03em; }
  .command-status { flex-direction: column; align-items: flex-end; gap: 4px; }
  .command-status time { font-size: 11px; }
  .command-status time small { display: none; }
  .command-metrics { grid-template-columns: repeat(5, minmax(116px, 1fr)); overflow-x: auto; scrollbar-width: thin; padding-block: 2px 5px; }
  .command-grid { grid-template-columns: minmax(0, 1fr); grid-template-areas: 'map' 'right' 'left'; }
  .dashboard-layout { grid-template-columns: minmax(0, 1fr); }
  .occupancy-panel { grid-row: auto; }
}
</style>
