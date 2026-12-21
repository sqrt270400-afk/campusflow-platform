<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Activity, ArrowRight, Network, RotateCcw } from 'lucide-vue-next'

import type { Site, UnknownRecord } from '@/types'
import { capacityOf, displayLabel, formatDate, inventoryOf, optionalNumber, siteId, siteName } from '@/utils/domain'
import { campusBuildingNodes } from '@/utils/campusBuildings'

type Point = { x: number; y: number }
type Bounds = { left: number; right: number; top: number; bottom: number }
type GraphNode = Point & { id: string; title: string; kind: 'site' | 'building'; inventory?: number | null; group?: string }
type OpenRoute = { id: string; from: GraphNode; to: GraphNode; directions: Map<string, number | null> }
type Detail = { kind: 'node' | 'route'; id: string }

const props = defineProps<{ sites: Site[]; routes: UnknownRecord[]; selectedId: string; disabled: boolean }>()
const emit = defineEmits<{ select: [id: string] }>()
const surface = ref<HTMLElement>()
const viewport = ref<HTMLElement>()
const surfaceSize = ref({ width: 790, height: 370 })
const graphVisible = ref(false)
const pageVisible = ref(false)
const motionChoice = ref<boolean | null>(null)
const swayEnabled = computed(() => motionChoice.value ?? true)
const positions = ref<Partial<Record<string, Point>>>({})
const dragging = ref('')
const hoveredNode = ref('')
const focusedNode = ref('')
const hoveredRoute = ref('')
const detail = ref<Detail>()
const dialogOpen = ref(false)
const idleMotion = computed(() => swayEnabled.value && graphVisible.value && pageVisible.value && !dragging.value && !dialogOpen.value && !props.disabled)
const motionElapsed = ref(0)

const swayRhythms = [
  { period: 4000, phase: 350 }, { period: 4500, phase: 1350 },
  { period: 3800, phase: 2100 }, { period: 4200, phase: 2800 },
]
const swayDistance = { site: 9, building: 6 }

const siteAnchors: Record<string, Point> = {
  'SITE-01': { x: 36, y: 18 }, 'SITE-02': { x: 31, y: 74 },
  'SITE-03': { x: 62, y: 38 }, 'SITE-04': { x: 20, y: 32 },
  'SITE-05': { x: 79, y: 58 }, 'SITE-06': { x: 68, y: 82 },
  'SITE-07': { x: 49, y: 48 }, 'SITE-08': { x: 46, y: 85 },
}

// Buildings are spaced around their campus area. These links are visual context for the prototype.
const landmarks: Record<string, [x: number, y: number, station: string]> = {
  'gate-east': [9, 30, 'SITE-04'],
  'dorm-phase-3': [23, 13, 'SITE-04'],
  'dorm-5-7': [11, 48, 'SITE-04'],
  'dorm-phase-2': [82, 34, 'SITE-05'],
  'dorm-phase-5': [91, 56, 'SITE-05'],
  'teaching-j1': [22, 84, 'SITE-02'],
  'teaching-j2': [15, 70, 'SITE-02'],
  'teaching-j3': [27, 57, 'SITE-02'],
  'teaching-j4': [66, 14, 'SITE-01'],
  'lab-s4': [53, 24, 'SITE-07'],
  'training-s5': [79, 77, 'SITE-05'],
  'training-s10': [91, 79, 'SITE-05'],
  'canteen-3': [20, 49, 'SITE-04'],
  'canteen-6': [73, 22, 'SITE-03'],
}

const groups: Record<string, string> = {
  dorm: '宿舍区', teaching: '教学楼', training: '实训楼', lab: '实验楼',
  life: '生活配套', sport: '运动空间', library: '图书馆', service: '服务设施', gate: '校园出入口',
}

function within(value: number, low: number, high: number) {
  return Math.max(low, Math.min(high, value))
}

const stations = computed<GraphNode[]>(() => props.sites.map((site, index) => {
  const id = String(siteId(site))
  const x = optionalNumber(site.x)
  const y = optionalNumber(site.y)
  const anchor = siteAnchors[id] ?? {
    x: x === null ? 16 + index % 6 * 13 : within(x > 100 ? x / 8 : x, 9, 91),
    y: y === null ? 24 + index % 4 * 16 : within(y > 100 ? y / 5 : y, 12, 86),
  }
  return { ...(positions.value[id] ?? anchor), id, title: siteName(site), kind: 'site', inventory: inventoryOf(site) }
}))
const stationById = computed(() => new Map(stations.value.map((node) => [node.id, node])))
const buildings = computed<GraphNode[]>(() => campusBuildingNodes.flatMap(({ id, title, group }) => {
  const anchor = landmarks[id]
  if (!anchor) return []
  const [x, y] = anchor
  const nodeId = `BUILD:${id}`
  return [{ ...(positions.value[nodeId] ?? { x, y }), id: nodeId, title, group, kind: 'building' }]
}))
const nodes = computed(() => [...stations.value, ...buildings.value])
const contextLinks = computed(() => buildings.value.flatMap((building) => {
  const station = stationById.value.get(landmarks[building.id.slice(6)]![2])
  return station ? [{ building, station }] : []
}))

const routes = computed(() => {
  const unique = new Map<string, OpenRoute>()
  for (const record of props.routes) {
    if (record.is_open === false || record.is_open === 0 || record.is_open === '0' || record.is_open === 'false') continue
    const start = stationById.value.get(String(record.source_site_id))
    const end = stationById.value.get(String(record.target_site_id))
    if (!start || !end || start.id === end.id) continue
    const [from, to] = start.id < end.id ? [start, end] : [end, start]
    const id = `LINK:${from.id}:${to.id}`
    let route = unique.get(id)
    if (!route) {
      route = { id, from, to, directions: new Map() }
      unique.set(id, route)
    }
    route.directions.set(start.id, optionalNumber(record.travel_minutes))
  }

  return [...unique.values()].map((route) => {
    const { from, to } = route
    const dx = (to.x - from.x) * 10
    const dy = (to.y - from.y) * 4.6
    const length = Math.hypot(dx, dy) || 1
    const curve = routeBends[route.id] ?? 17
    const middle = { x: (from.x + to.x) / 2 - dy * curve / length / 20, y: (from.y + to.y) / 2 + dx * curve / length / 9.2 }
    const marker = positions.value[route.id] ?? middle
    const control = { x: marker.x * 2 - (from.x + to.x) / 2, y: marker.y * 2 - (from.y + to.y) / 2 }
    const touchesSelection = from.id === props.selectedId || to.id === props.selectedId
    return { ...route, marker, control, touchesSelection }
  })
})

// The main paths bend gently around the station labels in the default layout.
const routeBends: Record<string, number> = {
  'LINK:SITE-01:SITE-02': 23, 'LINK:SITE-01:SITE-08': -80,
  'LINK:SITE-02:SITE-03': 32, 'LINK:SITE-02:SITE-07': -17,
  'LINK:SITE-03:SITE-04': 41, 'LINK:SITE-03:SITE-06': -43,
  'LINK:SITE-04:SITE-05': -65, 'LINK:SITE-05:SITE-06': -26,
  'LINK:SITE-06:SITE-07': 24, 'LINK:SITE-07:SITE-08': -35,
}

function svgPoint({ x, y }: Point, offset = 0) {
  return `${(x * 10 + offset * 1000 / Math.max(1, surfaceSize.value.width)).toFixed(3)} ${(y * 4.6).toFixed(3)}`
}
function at(point: Point) { return { left: point.x + '%', top: point.y + '%' } }

// One clock keeps the node centers, curve endpoints, and route markers aligned.
watch(idleMotion, (active, _, onCleanup) => {
  if (!active) return
  const start = performance.now()
  function update(now: number) {
    motionElapsed.value = Math.max(0, now - start)
    frame = requestAnimationFrame(update)
  }
  let frame = requestAnimationFrame(update)
  onCleanup(() => {
    cancelAnimationFrame(frame)
    motionElapsed.value = 0
  })
})

const nodeOffsets = computed(() => {
  const offsets = new Map<string, number>()
  if (!idleMotion.value) return offsets
  const elapsed = motionElapsed.value
  const ramp = Math.min(elapsed / 250, 1)
  for (const [index, node] of nodes.value.entries()) {
    if (node.id === props.selectedId || node.id === hoveredNode.value || node.id === focusedNode.value) continue
    const { period, phase } = swayRhythms[index % swayRhythms.length]
    offsets.set(node.id, -Math.cos(2 * Math.PI * (elapsed + phase) / period) * swayDistance[node.kind] * ramp)
  }
  return offsets
})

function offsetOf(id: string) { return nodeOffsets.value.get(id) ?? 0 }
function contextPath(building: GraphNode, station: GraphNode) {
  return `M ${svgPoint(building, offsetOf(building.id))} L ${svgPoint(station, offsetOf(station.id))}`
}

const adjacent = computed(() => new Set(routes.value.flatMap(({ from, to, touchesSelection }) => {
  return touchesSelection ? [from.id === props.selectedId ? to.id : from.id] : []
})))
const linksByNode = computed(() => {
  const links = new Map<string, Set<string>>()
  function connect(left: string, right: string) {
    if (!links.has(left)) links.set(left, new Set())
    if (!links.has(right)) links.set(right, new Set())
    links.get(left)?.add(right)
    links.get(right)?.add(left)
  }
  for (const { from, to } of routes.value) connect(from.id, to.id)
  for (const { building, station } of contextLinks.value) connect(building.id, station.id)
  return links
})
const previewNode = computed(() => hoveredNode.value || focusedNode.value)
const spotlight = computed(() => previewNode.value || props.selectedId)
const spotlightNeighbors = computed(() => linksByNode.value.get(spotlight.value))
function touchesSpotlight(left: string, right: string) {
  return left === spotlight.value || right === spotlight.value
}
function highlightRoute(route: OpenRoute) {
  return touchesSpotlight(route.from.id, route.to.id) || hoveredRoute.value === route.id
}
function nodeDiameter(node: GraphNode) {
  const degree = linksByNode.value.get(node.id)?.size ?? 0
  return node.kind === 'site' ? Math.min(34, 22 + degree * 1.6) : 14
}
function nodeStyle(node: GraphNode) {
  return { ...at(node), '--node-diameter': `${nodeDiameter(node)}px`, '--sway-distance': `${swayDistance[node.kind]}px` }
}
function focusNode(id: string, event: FocusEvent) {
  if ((event.currentTarget as HTMLElement).matches(':focus-visible')) focusedNode.value = id
}

const selected = computed(() => stationById.value.get(props.selectedId))
const shownRoutes = computed(() => [...routes.value].sort((a, b) => Number(a.touchesSelection) - Number(b.touchesSelection)))
const drawnRoutes = computed(() => shownRoutes.value.map((route) => {
  const from = offsetOf(route.from.id)
  const to = offsetOf(route.to.id)
  const markerOffset = (from + to) / 2
  const path = `M ${svgPoint(route.from, from)} Q ${svgPoint(route.control, markerOffset)} ${svgPoint(route.to, to)}`
  return { ...route, path, markerOffset }
}))
const routeLabelOffsets = computed(() => {
  const { width, height } = surfaceSize.value
  const occupied: Bounds[] = nodes.value.map((node) => {
    const x = node.x * width / 100
    const y = node.y * height / 100
    const radius = nodeDiameter(node) / 2
    const halfWidth = Math.max(radius + swayDistance[node.kind], Math.min(62, node.title.length * 6 + 6))
    return { left: x - halfWidth, right: x + halfWidth, top: y - radius - 4, bottom: y + radius + 25 }
  })
  const offsets: Record<string, Point> = {}
  for (const route of [...shownRoutes.value].reverse()) {
    const time = routeTime(route)
    if (!time) continue
    const x = route.marker.x * width / 100
    const y = route.marker.y * height / 100
    const halfWidth = time.length * 4 + 6
    const candidates = [{ x: 0, y: -21 }, { x: 0, y: 21 }, { x: -halfWidth - 10, y: 0 }, { x: halfWidth + 10, y: 0 }]
    for (const offset of candidates) {
      const rect = { left: x + offset.x - halfWidth, right: x + offset.x + halfWidth, top: y + offset.y - 10, bottom: y + offset.y + 10 }
      if (rect.left < 3 || rect.right > width - 3 || rect.top < 3 || rect.bottom > height - 3) continue
      if (occupied.some((other) => rect.left < other.right && rect.right > other.left && rect.top < other.bottom && rect.bottom > other.top)) continue
      offsets[route.id] = offset
      if (highlightRoute(route)) occupied.push(rect)
      break
    }
  }
  return offsets
})
const activeNode = computed(() => detail.value?.kind === 'node' ? nodes.value.find((node) => node.id === detail.value?.id) : undefined)
const activeRoute = computed(() => detail.value?.kind === 'route' ? routes.value.find((route) => route.id === detail.value?.id) : undefined)
const activeSite = computed(() => activeNode.value?.kind === 'site' ? props.sites.find((site) => String(siteId(site)) === activeNode.value?.id) : undefined)
const activeSiteLinks = computed(() => activeSite.value ? routes.value.filter(({ from, to }) => from.id === activeNode.value?.id || to.id === activeNode.value?.id).length : 0)
const activeBuildingStation = computed(() => contextLinks.value.find(({ building }) => building.id === activeNode.value?.id)?.station)
const dialogTitle = computed(() => activeRoute.value ? routeName(activeRoute.value) : activeNode.value?.title || '节点详情')

function routeName(route: OpenRoute) {
  return route.directions.size === 2 ? `${route.from.title} ↔ ${route.to.title}`
    : route.directions.has(route.from.id) ? `${route.from.title} → ${route.to.title}` : `${route.to.title} → ${route.from.title}`
}

function routeTime(route: OpenRoute) {
  const times = [...route.directions.values()].filter((time): time is number => time !== null)
  if (!times.length) return ''
  const min = Math.min(...times)
  const max = Math.max(...times)
  return min === max ? `${min} 分钟` : `${min}–${max} 分钟`
}

function nodeLabel(node: GraphNode) {
  return node.kind === 'site' ? `${node.title}，运营库存 ${node.inventory === null ? '未记录' : node.inventory + ' 辆'}` : `${node.title}，${groups[node.group || ''] || '校园建筑'}`
}

function openNode(node: GraphNode, event?: MouseEvent | KeyboardEvent) {
  if (props.disabled || (event?.type === 'dblclick' && suppressClick === node.id)) return
  if (node.kind === 'site') emit('select', node.id)
  detail.value = { kind: 'node', id: node.id }
  dialogOpen.value = true
}

function chooseNode(node: GraphNode, event: MouseEvent) {
  if (props.disabled || (event.detail > 0 && suppressClick === node.id)) return
  if (node.kind === 'site') emit('select', node.id)
  else openNode(node)
}

function openRoute(route: OpenRoute, event: MouseEvent) {
  if (props.disabled || (event.detail > 0 && suppressClick === route.id)) return
  detail.value = { kind: 'route', id: route.id }
  dialogOpen.value = true
}

let suppressClick = ''
let pointer: { id: number; nodeId: string; startX: number; startY: number; point: Point; width: number; height: number } | undefined

function startDrag(event: PointerEvent, id: string, point: Point) {
  if (props.disabled || event.button !== 0 || pointer || !surface.value) return
  const { width, height } = surface.value.getBoundingClientRect()
  if (!width || !height) return
  suppressClick = ''
  pointer = { id: event.pointerId, nodeId: id, startX: event.clientX, startY: event.clientY, point: { x: point.x, y: point.y }, width, height }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}

function moveDrag(event: PointerEvent) {
  if (props.disabled || !pointer || pointer.id !== event.pointerId) return
  const { nodeId, startX, startY, point, width, height } = pointer
  const dx = event.clientX - startX
  const dy = event.clientY - startY
  if (!dragging.value && Math.hypot(dx, dy) < 5) return
  dragging.value = nodeId
  positions.value[nodeId] = { x: within(point.x + dx / width * 100, 8, 92), y: within(point.y + dy / height * 100, 9, 87) }
}

function endDrag(event: PointerEvent) {
  if (!pointer || pointer.id !== event.pointerId) return
  if (dragging.value) suppressClick = dragging.value
  pointer = undefined
  dragging.value = ''
  const target = event.currentTarget as HTMLElement
  if (target.hasPointerCapture(event.pointerId)) target.releasePointerCapture(event.pointerId)
}

const directions: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
function nudge(event: KeyboardEvent, id: string, point: Point) {
  const offset = directions[event.key]
  if (!offset || props.disabled) return
  event.preventDefault()
  positions.value[id] = { x: within(point.x + offset[0], 8, 92), y: within(point.y + offset[1], 9, 87) }
}

async function showSelected() {
  await nextTick()
  if (!viewport.value || !surface.value || !selected.value) return
  const frame = viewport.value
  const x = selected.value.x / 100 * surface.value.clientWidth
  if (x < frame.scrollLeft + 70 || x > frame.scrollLeft + frame.clientWidth - 70) {
    frame.scrollLeft = x - frame.clientWidth / 2
  }
}

function resetLayout() {
  positions.value = {}
  suppressClick = ''
  void showSelected()
}

watch(() => props.selectedId, showSelected, { immediate: true })
watch(viewport, (element, _, onCleanup) => {
  if (!element) return
  function updatePageVisibility() {
    pageVisible.value = !document.hidden
  }
  const observer = new IntersectionObserver(([entry]) => {
    graphVisible.value = entry.isIntersecting
  })
  observer.observe(element)
  updatePageVisibility()
  document.addEventListener('visibilitychange', updatePageVisibility)
  onCleanup(() => {
    observer.disconnect()
    graphVisible.value = false
    document.removeEventListener('visibilitychange', updatePageVisibility)
  })
}, { flush: 'post' })
watch(surface, (element, _, onCleanup) => {
  if (!element) return
  const observer = new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect
    surfaceSize.value = { width, height }
  })
  observer.observe(element)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })
</script>

<template>
  <section class="panel network-panel" aria-label="校园时空图神经网络原型">
    <header class="panel-header network-header">
      <div>
        <h1 class="panel-title"><Network aria-hidden="true" />校园时空图神经网络</h1>
        <p>悬停查看关联，拖动调整布局。点击站点切换预测，双击查看详情。</p>
      </div>
      <div class="network-tools">
        <button type="button" class="btn btn-sm motion-toggle" aria-label="节点动效" :aria-pressed="swayEnabled" :disabled="!sites.length" @click="motionChoice = !swayEnabled">
          <Activity aria-hidden="true" />节点动效 <span>{{ swayEnabled ? '开' : '关' }}</span>
        </button>
        <button type="button" class="layout-reset btn btn-sm" :disabled="disabled || !sites.length" @click="resetLayout"><RotateCcw aria-hidden="true" />复位布局</button>
      </div>
    </header>

    <template v-if="sites.length">
      <div class="network-key">
        <ul class="network-legend" aria-label="网络图例">
          <li><i class="key-site" aria-hidden="true" />库存站点</li>
          <li><i class="key-building" aria-hidden="true" />校园建筑</li>
          <li><i class="key-route" aria-hidden="true" />开放路线</li>
          <li><i class="key-context" aria-hidden="true" />空间关联示意</li>
        </ul>
        <span class="pan-hint">可左右滑动</span>
      </div>

      <div ref="viewport" class="network-scroll" role="region" aria-label="校园空间网络图，窄屏可横向滚动" tabindex="0">
        <div ref="surface" class="network-surface" :class="{ 'idle-motion': idleMotion, 'has-preview': previewNode }">
          <svg class="network-edges" viewBox="0 0 1000 460" preserveAspectRatio="none" aria-hidden="true">
            <path v-for="{ building, station } in contextLinks" :key="building.id"
              :d="contextPath(building, station)" class="edge-context" :data-from="building.id" :data-to="station.id"
              :class="{ 'edge-context-active': touchesSpotlight(building.id, station.id) }" vector-effect="non-scaling-stroke" />
            <g v-for="route in drawnRoutes" :key="route.id" :class="{ 'route-active': highlightRoute(route) }">
              <path :d="route.path" class="edge-route" :data-from="route.from.id" :data-to="route.to.id" vector-effect="non-scaling-stroke" />
              <path :d="route.path" class="edge-hit" vector-effect="non-scaling-stroke"
                @pointerenter="hoveredRoute = route.id" @pointerleave="hoveredRoute = ''" @click="openRoute(route, $event)" />
            </g>
          </svg>

          <button v-for="node in nodes" :key="node.id" type="button" class="graph-node"
            :class="[node.kind + '-node', { 'is-spotlight': node.id === spotlight, 'is-neighbor': spotlightNeighbors?.has(node.id), dragging: dragging === node.id }]"
            :data-node-id="node.id" :style="nodeStyle(node)" :aria-label="nodeLabel(node)"
            :aria-pressed="node.kind === 'site' ? selectedId === node.id : undefined"
            :aria-haspopup="node.kind === 'building' ? 'dialog' : undefined"
            :disabled="disabled" @click="chooseNode(node, $event)" @dblclick="openNode(node, $event)" @keydown.enter.prevent="openNode(node, $event)"
            @pointerenter="$event.pointerType === 'mouse' && (hoveredNode = node.id)" @pointerleave="hoveredNode = ''"
            @focus="focusNode(node.id, $event)" @blur="focusedNode = ''"
            @keydown="nudge($event, node.id, node)" @pointerdown="startDrag($event, node.id, node)" @pointermove="moveDrag"
            @pointerup="endDrag" @pointercancel="endDrag" @lostpointercapture="endDrag">
            <span class="node-mark" :style="{ translate: `${offsetOf(node.id)}px` }" aria-hidden="true" />
            <span class="node-caption" aria-hidden="true">{{ node.title }}</span>
          </button>

          <button v-for="route in drawnRoutes" :key="route.id" type="button" class="route-pin"
            :class="{ 'route-pin-active': highlightRoute(route), dragging: dragging === route.id }"
            :data-route-id="route.id" :style="{ ...at(route.marker), translate: `${route.markerOffset}px` }"
            :aria-label="`查看路线 ${routeName(route)}${routeTime(route) ? '，' + routeTime(route) : ''}`"
            :disabled="disabled" aria-haspopup="dialog"
            @pointerenter="hoveredRoute = route.id" @pointerleave="hoveredRoute = ''"
            @pointerdown="startDrag($event, route.id, route.marker)" @pointermove="moveDrag" @pointerup="endDrag"
            @pointercancel="endDrag" @lostpointercapture="endDrag" @keydown="nudge($event, route.id, route.marker)"
            @click="openRoute(route, $event)">
            <span class="route-dot" aria-hidden="true" />
            <span v-if="routeLabelOffsets[route.id]" class="route-time" aria-hidden="true"
              :style="{ '--time-x': routeLabelOffsets[route.id].x + 'px', '--time-y': routeLabelOffsets[route.id].y + 'px' }">{{ routeTime(route) }}</span>
          </button>
        </div>
      </div>

      <div class="network-footer">
        <div class="network-readout" aria-live="polite">
          <template v-if="selected">
            <strong>{{ selected.title }}</strong>
            <span>{{ selected.inventory === null ? '库存未记录' : `库存 ${selected.inventory} 辆` }} · {{ adjacent.size }} 个相邻站点</span>
          </template>
          <span v-else>选择库存站点查看关联</span>
        </div>
        <span class="network-count">{{ stations.length }} 个站点 · {{ routes.length }} 条开放路线</span>
      </div>
      <ol class="network-steps" aria-label="模型设计流程">
        <li>库存与课表 <ArrowRight aria-hidden="true" /></li>
        <li>空间关联 <ArrowRight aria-hidden="true" /></li>
        <li>5 / 15 / 30 分钟预测</li>
      </ol>
    </template>
    <div v-else class="network-empty"><slot name="empty" /></div>

    <el-dialog v-model="dialogOpen" :title="dialogTitle" width="min(530px, calc(100vw - 28px))" append-to-body>
      <dl v-if="activeSite && activeNode" class="network-detail">
        <div><dt>运营库存</dt><dd>{{ activeNode.inventory === null ? '未记录' : `${activeNode.inventory} 辆` }}</dd></div>
        <div><dt>站点容量</dt><dd>{{ capacityOf(activeSite) ?? '未记录' }}</dd></div>
        <div><dt>目标库存</dt><dd>{{ optionalNumber(activeSite.target_quantity) ?? '未记录' }}</dd></div>
        <div><dt>开放路线</dt><dd>{{ activeSiteLinks }} 条</dd></div>
        <div><dt>数据来源</dt><dd>{{ displayLabel(activeSite.source_label) }}</dd></div>
        <div><dt>台账时间</dt><dd>{{ formatDate(activeSite.last_valid_at) }}</dd></div>
      </dl>
      <dl v-else-if="activeNode" class="network-detail">
        <div><dt>建筑分类</dt><dd>{{ groups[activeNode.group || ''] || '校园建筑' }}</dd></div>
        <div><dt>空间关联示意</dt><dd>{{ activeBuildingStation?.title || '未关联站点' }}</dd></div>
      </dl>
      <dl v-else-if="activeRoute" class="network-detail">
        <div><dt>开放方向</dt><dd>{{ activeRoute.directions.size === 2 ? '双向' : '单向' }}</dd></div>
        <div><dt>参考通行时间</dt><dd>{{ routeTime(activeRoute) || '未记录' }}</dd></div>
      </dl>
      <template #footer><button type="button" class="btn btn-primary" @click="dialogOpen = false">完成</button></template>
    </el-dialog>
  </section>
</template>

<style scoped>
.network-panel { overflow: hidden; }
.network-header { gap: 10px 14px; align-items: flex-start; flex-wrap: wrap; }
.network-header h1 { font-size: clamp(17px, 1.65vw, 22px); }
.network-header p { margin-top: 5px; color: var(--muted); font-size: 12px; text-wrap: pretty; }
.network-tools { display: flex; flex-wrap: wrap; gap: 7px; }
.network-tools .btn { gap: 5px; background: #0a1927; }
.network-tools svg { width: 14px; height: 14px; }
.motion-toggle[aria-pressed='true'] { background: #143c42; border-color: #458f93; color: #b2ffe8; }
.motion-toggle span { padding: 1px 5px; border: 1px solid currentColor; border-radius: 3px; font-size: 10px; }

.network-key, .network-footer { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; padding: 10px 16px; }
.network-legend { display: flex; align-items: center; flex-wrap: wrap; gap: 7px 18px; margin: 0; padding: 0; list-style: none; color: var(--text-soft); font-size: 12px; }
.network-legend li { display: inline-flex; align-items: center; gap: 7px; }
.network-legend i { flex: none; width: 11px; height: 11px; }
.key-site { border-radius: 50%; background: #6ed6c2; }
.network-legend .key-building { width: 8px; height: 8px; margin-inline: 1.5px; border-radius: 50%; background: #98b0c6; }
.network-legend .key-route, .network-legend .key-context { width: 19px; height: 0; border-top: 1px solid #8097ab; }
.network-legend .key-context { border-top-style: dashed; border-color: #65808e; }
.pan-hint { display: none; color: var(--muted); font-size: 11px; }

.network-empty { padding: 12px; }
.network-scroll { overflow: auto hidden; overscroll-behavior-inline: contain; background: #0d1722; scrollbar-color: #426070 #0d1722; scrollbar-width: thin; border-block: 1px solid var(--instrument-line); }
.network-scroll:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.network-surface {
  position: relative;
  isolation: isolate;
  width: 100%;
  min-width: 790px;
  height: clamp(370px, 34vw, 486px);
  background-image: radial-gradient(circle, #89a9bf25 1px, transparent 1px);
  background-size: 32px 32px;
}
.network-edges { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.network-edges path { fill: none; }
.edge-route { stroke: #7790a6; stroke-width: 1.1; opacity: .55; }
.edge-context { stroke: #678298; stroke-width: 1; stroke-dasharray: 2 4; opacity: .52; }
.edge-route, .edge-context { transition: opacity var(--motion-fast) var(--ease-out), stroke var(--motion-fast) var(--ease-out); }
.route-active .edge-route { stroke: #85e8d2; stroke-width: 1.45; opacity: 1; }
.edge-context-active { stroke: #a3d8ef; opacity: .95; }
.has-preview .edge-context:not(.edge-context-active), .has-preview g:not(.route-active) .edge-route { opacity: .19; }
.edge-hit { stroke: transparent; stroke-width: 15; pointer-events: stroke; cursor: pointer; }
.network-panel:has(.layout-reset:disabled) .edge-hit { pointer-events: none; }

.graph-node, .route-pin { position: absolute; display: grid; place-items: center; padding: 0; color: var(--text-soft); cursor: pointer; background: none; border: 0; border-radius: var(--radius-sm); touch-action: none; user-select: none; transform: translate(-50%, -50%); }
.graph-node { --node-ink: #6ed6c2; z-index: 2; width: max(44px, calc(var(--node-diameter) + var(--sway-distance) * 2)); height: 44px; }
.route-pin { z-index: 1; width: 34px; height: 30px; }
.graph-node:hover, .graph-node:focus-visible, .graph-node[aria-pressed="true"], .route-pin:hover, .route-pin:focus-visible { z-index: 3; }
.graph-node.dragging, .route-pin.dragging { z-index: 4; cursor: grabbing; }
.graph-node:disabled, .route-pin:disabled { cursor: wait; }
.building-node { --node-ink: #98b0c6; }
.node-mark { position: relative; width: var(--node-diameter); height: var(--node-diameter); border: 1px solid #0d1722; border-radius: 50%; background: var(--node-ink); pointer-events: none; transition: transform var(--motion-fast) var(--ease-out), opacity var(--motion-fast) var(--ease-out); }
.graph-node.is-spotlight .node-mark, .graph-node[aria-pressed="true"] .node-mark { outline: 1px solid var(--node-ink); outline-offset: 3px; }
.graph-node:hover .node-mark, .graph-node.dragging .node-mark { transform: scale(1.14); }
.node-caption { position: absolute; top: calc(50% + var(--node-diameter) / 2 + 6px); left: 50%; max-width: 124px; padding: 2px 4px; overflow: hidden; color: #aebdcd; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; text-shadow: 0 1px 3px #050a10; transform: translateX(-50%); transition: opacity var(--motion-fast) var(--ease-out); }
.site-node .node-caption { color: var(--text); font-size: 12px; font-weight: 550; }
.graph-node.is-spotlight .node-caption, .graph-node[aria-pressed="true"] .node-caption { color: var(--node-ink); }
.has-preview .graph-node:not(.is-spotlight, .is-neighbor, [aria-pressed="true"]) :is(.node-mark, .node-caption) { opacity: .45; }
.route-dot { width: 5px; height: 5px; border: 1px solid #7894a8; border-radius: 50%; background: #0d1722; }
.route-pin-active .route-dot, .route-pin:focus-visible .route-dot { border-color: #a3ffeb; background: #85e8d2; }
.route-time { position: absolute; top: calc(50% + var(--time-y)); left: calc(50% + var(--time-x)); padding: 2px 4px; color: var(--accent-bright); background: #0b1720; border-radius: 3px; font: 10px var(--font-ui); white-space: nowrap; opacity: 0; pointer-events: none; transform: translate(-50%, -50%); transition: opacity var(--motion-fast) var(--ease-out); }
.route-pin-active .route-time, .route-pin:focus-visible .route-time { opacity: 1; }

.network-readout { display: flex; align-items: baseline; flex-wrap: wrap; gap: 5px 12px; color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.network-readout strong { color: var(--text); font-weight: 600; }
.network-count { color: var(--muted); font-size: 11px; }
.network-steps { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; margin: 0; padding: 10px 16px; border-top: 1px solid var(--line); color: var(--text-soft); background: var(--scan-texture), var(--instrument-header); font-size: 12px; list-style: none; }
.network-steps li { display: inline-flex; align-items: center; gap: 12px; }
.network-steps svg { width: 13px; height: 13px; color: var(--muted); }
.network-detail { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 0; }
.network-detail > div { padding: 11px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.network-detail dt { margin-bottom: 5px; color: var(--muted); font-size: 12px; }
.network-detail dd { margin: 0; color: var(--text); font-size: 13px; overflow-wrap: anywhere; }

@media (max-width: 840px) {
  .pan-hint { display: inline; }
  .network-key, .network-footer, .network-steps { padding-inline: 12px; }
}

</style>
