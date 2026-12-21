<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronRight, Crosshair, ImageOff, Layers2, MapPin, Minus, Plus } from 'lucide-vue-next'
import { api } from '@/services/api'
import type { Site } from '@/types'
import type { RegionAsset } from '@/types/demo'
import { riskOf, siteId } from '@/utils/domain'
import { drawHeatmap, heatGradient, heatScale, type HeatMode, type HeatSample } from '@/utils/campusHeatmap'
import { scenarioHotspots, SCENARIO_HOTSPOT_COUNT, SCENARIO_STEPS } from '@/utils/campusHeatScenario'
import { siteMeasurement, sourceNames, type InventoryBasis } from '@/utils/siteMeasurement'

const props = defineProps<{
  regions: RegionAsset[]
  sites: Site[]
  mapMode: HeatMode
  basis: InventoryBasis
  showHeatmap: boolean
  selectedRegionId?: string
}>()
const emit = defineEmits<{ regionSelect: [id: string] }>()
const sourceFilter = ref('ALL')
const searchedPoint = ref('')
const zoom = ref(175)
const dragging = ref(false)
const mapError = ref(false)
const mapRevision = ref(0)
const workspace = ref<HTMLDivElement>()
const viewport = ref<HTMLDivElement>()
const art = ref<HTMLDivElement>()
const legendOpen = ref(false)
const legendTrigger = ref<HTMLButtonElement>()
const inView = ref(true)
const pageVisible = ref(!document.hidden)
const timelineTarget = ref(0)
const timelineOffset = ref(0)
const timelinePlaying = ref(true)
const timelineDirection = ref(1)
const frame = ref(0)
const frameAt = ref(Date.now())
const timelineClock = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false })
const mapUrl = computed(() => api.campusMapUrl + (mapRevision.value ? '?retry=' + mapRevision.value : ''))
const mapped = computed(() => props.regions.flatMap((region) => region.map_point ? [{ region, point: region.map_point }] : []))
const mappedIds = computed(() => new Set(mapped.value.map(({ region }) => region.id)))
const byId = computed(() => new Map(props.sites.map((site) => [String(siteId(site)), site])))
const isScenario = computed(() => props.mapMode === 'scenario')
const animateScenario = computed(() => props.showHeatmap && isScenario.value && inView.value && pageVisible.value && !mapError.value && (timelinePlaying.value || Math.abs(timelineTarget.value - timelineOffset.value) > .005))
const riskLayer = computed(() => props.mapMode === 'risk')
const hotspots = computed(() => scenarioHotspots(frame.value, timelineOffset.value))
const timelineKind = computed(() => !isScenario.value ? '当前业务快照' : timelineOffset.value < -.5 ? '历史演示插值' : timelineOffset.value > .5 ? '预测演示 · 非模型预测' : '当前动态演示')
const timelineValue = computed(() => {
  const minutes = Math.round(timelineOffset.value)
  return Math.abs(timelineOffset.value) <= .5 ? '现在' : `${minutes > 0 ? '+' : ''}${minutes} 分钟`
})
const timelineTime = computed(() => timelineClock.format(new Date(frameAt.value + timelineOffset.value * 60_000)))
const featured = computed(() => hotspots.value.filter(({ monitorId }) => monitorId && mappedIds.value.has(monitorId)))
const anchorRows = computed(() => mapped.value.flatMap(({ region, point }) => {
  const site = region.site_id ? byId.value.get(region.site_id) : undefined
  if (!site) return []
  const measurement = siteMeasurement(site, riskLayer.value ? 'operation' : props.basis)
  const risk = riskOf(site)
  const riskValue = ['HIGH', 'CRITICAL', 'SEVERE', 'RED'].includes(risk) ? 1
    : ['MEDIUM', 'WARNING', 'AMBER', 'LOW_STOCK', 'OVERSTOCK'].includes(risk) ? 0.5
      : ['LOW', 'NORMAL', 'NONE', 'OK', 'HEALTHY'].includes(risk) ? 0 : null
  const { x, y } = point.scenario || point
  return [{
    x, y, source: measurement.source,
    value: riskLayer.value && measurement.count !== null ? riskValue : measurement.count,
  }]
}))
const visibleAnchors = computed(() => anchorRows.value.filter((row) => sourceFilter.value === 'ALL' || row.source === sourceFilter.value))
const campusContext = computed(() => mapped.value.flatMap(({ point }) => point.scenario ? [{
  x: point.scenario.x, y: point.scenario.y, value: Math.min(26, point.scenario.intensity * .53),
}] : []))
const samples = computed<HeatSample[]>(() => isScenario.value
  ? [...campusContext.value, ...hotspots.value.map(({ x, y, value, spreadX, spreadY }) => ({ x, y, value, spreadX, spreadY }))]
  : visibleAnchors.value.flatMap(({ x, y, value }) => value === null ? [] : [{ x, y, value }]))
const layerLabel = computed(() => isScenario.value ? '单车分布示意' : riskLayer.value ? '台账风险' : props.basis === 'ai' ? 'AI 观测' : '运营库存')
const layerSummary = computed(() => {
  if (isScenario.value) return `${SCENARIO_HOTSPOT_COUNT} 处重点区域 · 演示数据`
  const excluded = anchorRows.value.length - visibleAnchors.value.length
  return samples.value.length + ' 个点位有数据，' + (visibleAnchors.value.length - samples.value.length) + ' 个缺测' + (excluded ? '，筛除 ' + excluded + ' 个' : '') + '。仅显示已关联台账的点位。'
})
const scale = computed(() => heatScale(props.mapMode, Math.max(0, ...anchorRows.value.map(({ value }) => value ?? 0))))
const ticks = computed(() => scale.value.map(({ label }) => label))
const heat = ref('')
const heatCache = new Map<string, string>()
watch(() => props.showHeatmap && samples.value.length
  ? JSON.stringify([props.mapMode, scale.value, samples.value])
  : '', (key) => {
  if (!key) {
    heat.value = ''
    return
  }
  let image = heatCache.get(key)
  if (!image) {
    image = drawHeatmap(samples.value, props.mapMode, scale.value)
    heatCache.set(key, image)
    if (heatCache.size > 16) heatCache.delete(heatCache.keys().next().value!)
  }
  heat.value = image
}, { immediate: true })

watch(animateScenario, (active, _, onCleanup) => {
  if (!active) return
  let animation = 0
  let last = performance.now()
  const tick = (now: number) => {
    const elapsed = now - last
    if (elapsed >= 90) {
      const seconds = elapsed / 1000
      if (timelinePlaying.value) {
        frame.value = (frame.value + seconds * 1.6) % SCENARIO_STEPS
        timelineTarget.value += seconds * timelineDirection.value
        if (timelineTarget.value >= 30) {
          timelineTarget.value = 30
          timelineDirection.value = -1
        } else if (timelineTarget.value <= -30) {
          timelineTarget.value = -30
          timelineDirection.value = 1
        }
      }
      const difference = timelineTarget.value - timelineOffset.value
      timelineOffset.value += difference * (1 - Math.exp(-seconds * 10))
      if (Math.abs(difference) < .005) timelineOffset.value = timelineTarget.value
      frameAt.value = Date.now()
      last = now
    }
    animation = window.requestAnimationFrame(tick)
  }
  animation = window.requestAnimationFrame(tick)
  onCleanup(() => window.cancelAnimationFrame(animation))
}, { immediate: true })

watch(workspace, (element, _, onCleanup) => {
  if (!element) return
  const observer = new IntersectionObserver(([entry]) => { inView.value = entry.intersectionRatio >= .12 }, { threshold: .12 })
  observer.observe(element)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

function updateVisibility() { pageVisible.value = !document.hidden }
onMounted(() => {
  document.addEventListener('visibilitychange', updateVisibility)
})
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', updateVisibility)
})

let followCenter = true
let pendingCenter: { x: number; y: number } | undefined
let suppressClick = false
let pointer: { id: number; x: number; y: number; left: number; top: number } | undefined
const minZoom = 100
const maxZoom = 325
const zoomStep = 25
const mapAspect = 16 / 9

watch([viewport, art], ([frame, map], _, onCleanup) => {
  if (!frame || !map) return
  const resize = new ResizeObserver((entries) => {
    if (followCenter && entries.some(({ target }) => target === frame)) centerCampus()
    if (!pendingCenter) return
    const size = entries.find(({ target }) => target === map)?.contentRect
    const { width, height } = frame.getBoundingClientRect()
    const expectedWidth = Math.min(width, height * mapAspect) * zoom.value / 100
    if (!size || Math.abs(size.width - expectedWidth) > 2) return
    scrollToCenter(frame, size.width, size.height, pendingCenter)
    pendingCenter = undefined
  })
  resize.observe(frame)
  resize.observe(map)
  onCleanup(() => {
    resize.disconnect()
    pendingCenter = undefined
  })
}, { flush: 'post' })

function openPoint(id: string) {
  if (id) emit('regionSelect', id)
  searchedPoint.value = ''
}

function scrollToCenter(frame: HTMLDivElement, width: number, height: number, { x, y }: { x: number; y: number }) {
  frame.scrollTo(x * width - frame.clientWidth / 2, y * height - frame.clientHeight / 2)
}

function setZoom(value: number, center = false) {
  if (!viewport.value || !art.value) return
  const frame = viewport.value
  const oldWidth = art.value.offsetWidth
  const oldHeight = art.value.offsetHeight
  const anchor = center ? { x: 0.5, y: 0.5 } : pendingCenter ?? {
    x: oldWidth <= frame.clientWidth ? 0.5 : (frame.scrollLeft + frame.clientWidth / 2) / oldWidth,
    y: oldHeight <= frame.clientHeight ? 0.5 : (frame.scrollTop + frame.clientHeight / 2) / oldHeight,
  }
  const nextZoom = Math.min(maxZoom, Math.max(minZoom, value))
  if (nextZoom === zoom.value && !pendingCenter) {
    scrollToCenter(frame, oldWidth, oldHeight, anchor)
    return
  }
  pendingCenter = anchor
  zoom.value = nextZoom
}

function centerCampus() {
  const frame = viewport.value
  if (!frame?.clientWidth || !frame.clientHeight) return
  const aspect = frame.clientWidth / frame.clientHeight
  const fill = Math.max(aspect / mapAspect, mapAspect / aspect)
  followCenter = true
  return setZoom(Math.max(175, Math.ceil(fill * 115 / zoomStep) * zoomStep), true)
}

function zoomBy(step: number) {
  followCenter = false
  setZoom(zoom.value + step * zoomStep)
}

function fitCampus() {
  followCenter = false
  setZoom(minZoom, true)
}

function startPan(event: PointerEvent) {
  suppressClick = false
  followCenter = false
  pendingCenter = undefined
  if (event.pointerType !== 'mouse' || event.button !== 0 || pointer || !viewport.value) return
  const { scrollLeft, scrollTop } = viewport.value
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, left: scrollLeft, top: scrollTop }
}

function movePan(event: PointerEvent) {
  const frame = viewport.value
  if (!frame || !pointer || event.pointerId !== pointer.id) return
  if (!event.buttons) { endPan(event); return }
  const dx = event.clientX - pointer.x
  const dy = event.clientY - pointer.y
  if (!dragging.value) {
    if (Math.hypot(dx, dy) < 5 || (frame.scrollWidth <= frame.clientWidth && frame.scrollHeight <= frame.clientHeight)) return
    dragging.value = true
    frame.setPointerCapture(event.pointerId)
  }
  frame.scrollTo(pointer.left - dx, pointer.top - dy)
}

function endPan(event: PointerEvent) {
  if (!pointer || pointer.id !== event.pointerId) return
  if (event.type === 'pointerleave' && dragging.value) return
  suppressClick = dragging.value
  dragging.value = false
  pointer = undefined
  if (viewport.value?.hasPointerCapture(event.pointerId)) viewport.value.releasePointerCapture(event.pointerId)
}

function preventDragClick(event: MouseEvent) {
  if (suppressClick && event.detail > 0) {
    event.stopPropagation()
    suppressClick = false
  }
}

const panKeys: Record<string, [x: number, y: number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
function onMapKey(event: KeyboardEvent) {
  if (event.target !== event.currentTarget || !viewport.value) return
  const direction = panKeys[event.key]
  if (direction) {
    event.preventDefault()
    followCenter = false
    pendingCenter = undefined
    viewport.value.scrollBy(direction[0] * 56, direction[1] * 56)
  } else if (event.key === '+' || event.key === '-' || event.key === 'Home') {
    event.preventDefault()
    if (event.key === 'Home') centerCampus()
    else zoomBy(event.key === '+' ? 1 : -1)
  }
}

function retryMap() {
  mapError.value = false
  mapRevision.value++
}

function closeLegend() {
  legendOpen.value = false
  legendTrigger.value?.focus()
}

function setTimeline(minutes: number) {
  timelineTarget.value = Math.min(30, Math.max(-30, minutes))
  timelinePlaying.value = false

  frameAt.value = Date.now()
}

function onTimelineInput(event: Event) {
  setTimeline(Number((event.currentTarget as HTMLInputElement).value))
}

function toggleTimeline() {
  if (!isScenario.value) return

  timelinePlaying.value = !timelinePlaying.value
}
</script>

<template>
  <div class="campus-map">
    <header class="map-toolbar">
      <h2><MapPin aria-hidden="true" />校园态势地图</h2>
      <div class="map-actions">
        <el-select v-model="searchedPoint" class="monitor-picker" aria-label="查找监控点" placeholder="查找监控点" filterable placement="bottom-start" :disabled="!mapped.length" @change="openPoint">
          <el-option v-for="{ region } in mapped" :key="region.id" :label="region.name" :value="region.id" />
        </el-select>
        <slot name="tools" />
      </div>
    </header>
    <div ref="workspace" class="map-workspace">
      <div v-if="mapError" class="map-unavailable" role="status"><ImageOff aria-hidden="true" /><strong>校园底图暂时无法加载</strong><button type="button" class="btn" @click="retryMap">重新加载底图</button></div>
      <div v-else ref="viewport" class="map-stage" :class="{ 'is-dragging': dragging }" role="region" tabindex="0"
        aria-label="校园底图，可拖动或用方向键平移，使用加号和减号缩放"
        @pointerdown="startPan" @pointermove="movePan" @pointerup="endPan" @pointercancel="endPan"
        @pointerleave="endPan" @lostpointercapture="endPan" @click.capture="preventDragClick" @keydown="onMapKey">
        <div ref="art" class="map-art" :style="{ '--zoom': zoom / 100 }">
          <img class="map-base" :src="mapUrl" alt="校园地图，标有校门、校园建筑及学生宿舍" width="3840" height="2160" draggable="false" @error="mapError = true" />
          <div class="heat-layer" aria-hidden="true">
            <img v-if="heat" :src="heat" alt="" draggable="false" />
          </div>
          <button v-for="{ region, point } in mapped" :key="region.id" type="button" class="monitor-point"
            :class="{ selected: selectedRegionId === region.id, 'regional-video': region.video_kind === 'regional' }"
            :style="{ left: point.x + '%', top: point.y + '%', width: point.width + '%', height: point.height + '%' }"
            :aria-label="'查看' + region.name + '监控录像'" aria-haspopup="dialog" :title="region.name + ' · 查看录像'" @click="openPoint(region.id)">
            <span class="sr-only">{{ region.name }}</span>
          </button>
        </div>
      </div>
      <template v-if="!mapError">
        <div class="map-hud" aria-hidden="true"><span /></div>
        <span class="map-pan-label">拖动浏览 · 点击标签看录像</span>
        <div class="map-zoom" role="group" aria-label="地图缩放">
          <button type="button" :disabled="zoom <= minZoom" aria-label="缩小地图" title="缩小地图" @click="zoomBy(-1)"><Minus aria-hidden="true" /></button>
          <button type="button" class="zoom-value" aria-label="显示全图" title="显示全图" @click="fitCampus">{{ zoom }}%</button>
          <button type="button" :disabled="zoom >= maxZoom" aria-label="放大地图" title="放大地图" @click="zoomBy(1)"><Plus aria-hidden="true" /></button>
          <button type="button" aria-label="回到校园中心" title="回到校园中心" @click="centerCampus"><Crosshair aria-hidden="true" /></button>
        </div>
        <details v-if="showHeatmap && isScenario && featured.length" class="map-hotspots">
          <summary>重点热区</summary>
          <div class="hotspot-summary">
            <button v-for="spot in featured" :key="spot.name" type="button" class="hotspot-row" :aria-label="`查看${spot.name}附近录像`" @click="openPoint(spot.monitorId!)">
              <span>{{ spot.name }}</span><span class="hotspot-meter" aria-hidden="true"><i :style="{ transform: `scaleX(${spot.value / 66})` }" /></span><ChevronRight aria-hidden="true" />
            </button>
          </div>
        </details>
      </template>
    </div>
    <div class="map-footer" aria-label="地图图层">
      <slot name="controls" />
      <div class="footer-actions">
        <button ref="legendTrigger" type="button" class="legend-toggle" title="图例" aria-label="图例" aria-controls="campus-map-legend" :aria-expanded="legendOpen" @click="legendOpen = !legendOpen"><Layers2 aria-hidden="true" /></button>
        <slot name="actions" />
      </div>
      <section v-show="legendOpen" id="campus-map-legend" class="map-legend" aria-label="图层信息" @keydown.esc.stop="closeLegend">
        <div class="legend-description"><div><strong>{{ layerLabel }}</strong><p>{{ showHeatmap ? layerSummary : '热力已关闭，可继续打开录像。' }}</p></div></div>
        <div v-if="showHeatmap && samples.length" class="heat-key">
          <span class="heat-scale" :style="{ background: heatGradient(scale) }" aria-hidden="true" />
          <div class="heat-ticks"><span v-for="tick in ticks" :key="tick">{{ tick }}</span></div>
        </div>
        <label v-if="!isScenario" class="legend-source">按数据来源
          <select v-model="sourceFilter">
            <option value="ALL">全部来源</option>
            <option v-for="(name, id) in sourceNames" :key="id" :value="id">{{ name }}</option>
          </select>
        </label>
      </section>
    </div>
    <section class="heat-timeline" aria-label="热力时间轴">
      <div class="timeline-heading">
        <div><span>热力时间轴</span><strong>{{ timelineKind }}</strong></div>
        <div class="timeline-now"><strong>{{ timelineValue }}</strong><span>{{ isScenario ? `${timelineTime} · 北京时间` : '不生成虚构历史帧' }}</span></div>
      </div>
      <div v-if="isScenario" class="timeline-controls">
        <button type="button" class="timeline-play" @click="toggleTimeline">{{ timelinePlaying ? '暂停' : '播放' }}</button>
        <div class="timeline-range">
          <input :value="timelineTarget" type="range" min="-30" max="30" step="0.1" aria-label="选择历史、当前或未来演示时间" @input="onTimelineInput" @change="onTimelineInput" />
          <div class="timeline-ticks">
            <button type="button" :class="{ active: timelineTarget === -30 }" @click="setTimeline(-30)">−30 分钟</button>
            <button type="button" :class="{ active: timelineTarget === -15 }" @click="setTimeline(-15)">−15 分钟</button>
            <button type="button" :class="{ active: timelineTarget === 0 }" @click="setTimeline(0)">现在</button>
            <button type="button" :class="{ active: timelineTarget === 15 }" @click="setTimeline(15)">+15 分钟</button>
            <button type="button" :class="{ active: timelineTarget === 30 }" @click="setTimeline(30)">+30 分钟</button>
          </div>
        </div>
      </div>
      <p v-else class="timeline-real-note">历史与未来时间轴仅在“分布示意”中提供；当前图层只展示已返回的业务数据。</p>
    </section>
  </div>
</template>

<style scoped>
.campus-map { display: grid; height: 100%; min-width: 0; grid-template-rows: auto minmax(0, 1fr) auto auto; }
.map-toolbar, .map-footer { display: flex; min-width: 0; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; padding: 8px 12px; background: var(--scan-texture), var(--instrument-header); }
.map-toolbar h2 { display: flex; align-items: center; gap: 7px; font-size: 14px; font-weight: 650; }
.map-toolbar h2 svg { width: 16px; height: 16px; color: var(--cyan); }
.map-actions { display: flex; align-items: center; gap: 6px; width: min(218px, 100%); }
.map-workspace { position: relative; min-width: 0; overflow: clip; background-color: #0c1a27; background-image: var(--workspace-grid); background-size: var(--workspace-grid-size); border-block: 1px solid var(--instrument-line); }
.map-hud {
  position: absolute;
  z-index: 3;
  inset: 7px;
  pointer-events: none;
  --map-ruler-h: repeating-linear-gradient(90deg, #a2efff90 0 1px, transparent 1px 9px);
  --map-ruler-v: repeating-linear-gradient(#a2efff80 0 1px, transparent 1px 9px);
  background:
    var(--map-ruler-h) top center / calc(100% - 46px) 4px no-repeat,
    var(--map-ruler-h) bottom center / calc(100% - 46px) 4px no-repeat,
    var(--map-ruler-v) center left / 4px calc(100% - 46px) no-repeat,
    var(--map-ruler-v) center right / 4px calc(100% - 46px) no-repeat;
}
.map-hud::before, .map-hud::after { position: absolute; width: 21px; height: 21px; content: ''; border: solid #a2efff; }
.map-hud::before { inset: 0 auto auto 0; border-width: 2px 0 0 2px; }
.map-hud::after { inset: auto 0 0 auto; border-width: 0 2px 2px 0; }
.map-hud span {
  position: absolute;
  top: 50%;
  left: 50%;
  width: 43px;
  height: 43px;
  border: 1px dashed #a2efffa8;
  border-radius: 50%;
  background: linear-gradient(#a2efff, #a2efff) center / 12px 1px no-repeat, linear-gradient(#a2efff, #a2efff) center / 1px 12px no-repeat;
  transform: translate(-50%, -50%);
}
.map-stage { position: absolute; inset: 0; display: flex; container-type: size; overflow: auto; overflow-anchor: none; overscroll-behavior-inline: contain; scrollbar-width: none; user-select: none; cursor: grab; }
.map-stage.is-dragging, .map-stage.is-dragging .monitor-point { cursor: grabbing; }
.map-stage:focus-visible { outline: 2px solid var(--accent); outline-offset: -3px; }
.map-art { position: relative; isolation: isolate; flex: none; width: calc(min(100cqw, 177.7778cqh) * var(--zoom)); aspect-ratio: 16 / 9; margin: auto; overflow: clip; }
.map-base, .heat-layer, .heat-layer img { position: absolute; inset: 0; display: block; width: 100%; height: 100%; }
.map-base { object-fit: fill; }
.heat-layer { z-index: 1; pointer-events: none; }
.monitor-point { position: absolute; z-index: 2; min-width: 0; padding: 0; transform: translate(-50%, -50%); border: 1px solid rgba(165, 217, 223, .23); border-radius: 4px; background: rgba(18, 39, 51, .035); cursor: pointer; transition: background var(--motion-fast) var(--ease-out), border-color var(--motion-fast) var(--ease-out); }
.monitor-point.regional-video { border-color: rgba(124, 243, 202, .55); }
.monitor-point:hover, .monitor-point.selected, .monitor-point:focus-visible { z-index: 3; border-color: var(--accent); background: rgba(71, 221, 176, .18); }
.monitor-point:focus-visible { outline-offset: 1px; }
.map-unavailable { height: 100%; display: grid; place-content: center; justify-items: center; gap: 10px; color: var(--text-soft); }
.map-pan-label, .map-zoom, .map-hotspots { position: absolute; z-index: 4; color: var(--text-soft); background: #071824e8; border: 1px solid #426479; border-radius: var(--radius-xs); }
.map-pan-label { bottom: 13px; left: 13px; padding: 6px 8px; font-size: 11px; pointer-events: none; }
.map-zoom { right: 13px; bottom: 13px; display: flex; }
.map-zoom button { display: grid; place-items: center; min-width: 34px; min-height: 34px; color: var(--text); background: transparent; border: 0; cursor: pointer; }
.map-zoom button + button { border-left: 1px solid #426479; }
.map-zoom button:disabled { opacity: .42; cursor: default; }
.map-zoom button:hover:not(:disabled) { color: var(--cyan); background: #153244; }
.map-zoom svg { width: 15px; height: 15px; }
.map-zoom .zoom-value { min-width: 46px; padding-inline: 6px; font: 11px var(--mono); font-variant-numeric: tabular-nums; }
.map-hotspots { top: 13px; left: 13px; max-width: calc(100% - 26px); }
.map-hotspots summary { padding: 7px 9px; cursor: pointer; font-size: 11px; }
.hotspot-summary { width: 190px; max-height: 180px; overflow: auto; overscroll-behavior: contain; padding: 3px 8px; border-top: 1px solid var(--line); }
.hotspot-row { display: grid; width: 100%; min-height: 30px; grid-template-columns: minmax(0, 1fr) 34px 12px; align-items: center; gap: 6px; padding: 0; color: var(--text-soft); text-align: left; cursor: pointer; background: none; border: 0; font-size: 11px; }
.hotspot-row:hover { color: var(--text); }
.hotspot-row svg { width: 12px; height: 12px; }
.hotspot-meter { overflow: hidden; height: 3px; background: var(--line-strong); border-radius: var(--radius-pill); }
.hotspot-meter i { display: block; height: 100%; background: var(--red); transform-origin: left; transition: transform 600ms var(--ease-out); }
.map-footer { position: relative; }
.footer-actions { display: flex; margin-left: auto; align-items: center; gap: 6px; }
.legend-toggle { display: grid; width: 34px; height: 34px; padding: 0; place-items: center; color: var(--text-soft); background: transparent; border: 1px solid var(--line); border-radius: var(--radius-xs); cursor: pointer; }
.legend-toggle:hover, .legend-toggle[aria-expanded=true] { color: var(--accent); background: var(--accent-dim); border-color: var(--accent-line); }
.legend-toggle svg { width: 15px; height: 15px; }
.map-legend { position: absolute; z-index: 6; right: 12px; bottom: calc(100% + 6px); display: grid; width: min(292px, calc(100% - 24px)); gap: 8px; padding: 11px; background: #0c1d2b; border: 1px solid #426479; border-radius: var(--radius-sm); font-size: 12px; }
.legend-description strong { color: var(--text); font-size: 12px; }
.legend-description p { margin-top: 4px; color: var(--text-soft); font-size: 11px; }
.heat-scale { display: block; height: 5px; border-radius: var(--radius-pill); }
.heat-ticks { display: flex; justify-content: space-between; gap: 3px; margin-top: 3px; color: var(--text-soft); font-size: 10px; }
.monitor-picker { width: 100%; min-width: 0; }
.monitor-picker :deep(.el-select__wrapper) { min-height: 34px; background: #0a1825; box-shadow: 0 0 0 1px var(--line) inset; }
.monitor-picker :deep(.el-select__wrapper.is-focused) { box-shadow: 0 0 0 1px var(--accent) inset; }
.legend-source { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.legend-source select { min-width: 0; color: var(--text); background: var(--surface); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); padding: 4px; }
.heat-timeline { display: grid; gap: 4px; min-width: 0; min-height: 76px; padding: 7px 12px 9px; background: var(--scan-texture), #091724; border-top: 1px solid var(--line); }
.timeline-heading, .timeline-heading > div, .timeline-now { display: flex; align-items: center; }
.timeline-heading { justify-content: space-between; gap: 14px; }
.timeline-heading > div:first-child { gap: 9px; }
.timeline-heading span { color: var(--muted); font-size: 10px; }
.timeline-heading > div:first-child > span { color: var(--text); font-size: 12px; font-weight: 600; }
.timeline-heading strong { color: var(--accent); font-size: 11px; font-weight: 550; }
.timeline-now { gap: 8px; text-align: right; }
.timeline-now strong { font-family: var(--mono); }
.timeline-controls { display: grid; grid-template-columns: 64px minmax(0, 1fr); align-items: center; gap: 12px; }
.timeline-play { min-height: 30px; padding: 0 6px; color: var(--accent); font-size: 11px; white-space: nowrap; cursor: pointer; background: var(--accent-dim); border: 1px solid var(--accent-line); border-radius: var(--radius-sm); }
.timeline-play:disabled { color: var(--muted); cursor: default; opacity: .65; }
.timeline-range { min-width: 0; }
.timeline-range input { position: relative; z-index: 2; width: 100%; height: 24px; margin: 0 0 2px; appearance: none; touch-action: pan-x; cursor: grab; pointer-events: auto; background: transparent; }
.timeline-range input:active { cursor: grabbing; }
.timeline-range input::-webkit-slider-runnable-track { height: 4px; background: linear-gradient(90deg, #426b83, #62bde6 46%, #47ddb0 50%, #eeb75d); border-radius: var(--radius-pill); }
.timeline-range input::-webkit-slider-thumb { width: 15px; height: 15px; margin-top: -5.5px; appearance: none; background: #e6fff6; border: 3px solid var(--accent); border-radius: 50%; box-shadow: 0 0 12px rgba(71,221,176,.45); }
.timeline-range input::-moz-range-track { height: 4px; background: linear-gradient(90deg, #426b83, #62bde6 46%, #47ddb0 50%, #eeb75d); border-radius: var(--radius-pill); }
.timeline-range input::-moz-range-thumb { width: 11px; height: 11px; background: #e6fff6; border: 3px solid var(--accent); border-radius: 50%; }
.timeline-ticks { display: flex; justify-content: space-between; gap: 4px; }
.timeline-ticks button { padding: 0; color: var(--muted); font-family: var(--mono); font-size: 9px; cursor: pointer; background: none; border: 0; }
.timeline-ticks button:hover, .timeline-ticks button.active { color: var(--text); }
.timeline-real-note { color: var(--muted); font-size: 11px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

@media (max-width: 1060px) {
  .campus-map { height: auto; grid-template-rows: auto auto auto auto; }
  .map-workspace { height: clamp(330px, 57dvh, 520px); }
}
@media (max-width: 620px) {
  .map-toolbar, .map-footer { padding-inline: 9px; }
  .map-actions { width: min(170px, 54%); }
  .map-workspace { height: clamp(310px, 49dvh, 410px); }
  .map-pan-label { max-width: calc(100% - 165px); font-size: 10px; }
  .map-hud span { width: 33px; height: 33px; }
  .timeline-heading { flex-wrap: wrap; gap: 3px 10px; }
  .timeline-controls { grid-template-columns: 65px minmax(0, 1fr); gap: 6px; }
  .timeline-play { padding-inline: 3px; }
  .timeline-ticks button { font-size: 9px; }
  .map-zoom button { min-width: 29px; }
}
</style>
