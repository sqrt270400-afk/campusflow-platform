<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([BarChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const props = withDefaults(defineProps<{
  labels: string[]
  pointKeys?: string[]
  series: Array<{ name: string; data: Array<number | null>; color?: string; dashed?: boolean; step?: 'end'; kind?: 'bar'; valueLabels?: boolean }>
  height?: number
  unit?: string
  showLegend?: boolean
  transitionKey?: string
  showcase?: boolean
  compact?: boolean
}>(), { height: 250, unit: '辆', showLegend: true, transitionKey: '' })

const container = ref<HTMLDivElement>()
const keyboardPoint = ref(-1)
let chart: ECharts | undefined
let observer: ResizeObserver | undefined
let intersection: IntersectionObserver | undefined
let inView = typeof IntersectionObserver === 'undefined'
let rendered = ''
let previousKey = ''

const chartLabel = computed(() => props.series.map((item) => `${item.name}：${item.data.map((value, index) => `${props.labels[index] ?? ''} ${value == null ? '缺测' : `${value} ${props.unit}`}`).join('；')}`).join('。') || '暂无趋势数据')
const keyboardLabel = computed(() => keyboardPoint.value < 0 ? '' : `${props.labels[keyboardPoint.value] || ''}，${props.series.map((item) => `${item.name} ${item.data[keyboardPoint.value] == null ? '缺测' : `${item.data[keyboardPoint.value]} ${props.unit}`}`).join('；')}`)
const hasBars = computed(() => props.series.some(({ kind }) => kind === 'bar'))
const trendAxis = computed(() => {
  if (hasBars.value) return {}
  const values = props.series.flatMap(({ data }) => data.filter((value): value is number => value !== null && Number.isFinite(value)))
  if (!values.length) return {}
  const floor = Math.min(...values)
  const peak = Math.max(...values)
  const spread = peak - floor
  const padding = spread ? Math.max(1, spread * 0.12) : Math.max(2, Math.ceil(Math.abs(peak) * 0.015))
  const targetStep = (spread + 2 * padding) / (props.compact ? 5 : 6)
  const magnitude = Math.max(1, 10 ** Math.floor(Math.log10(targetStep)))
  const relativeStep = targetStep / magnitude
  const roundedStep = [1, 2, 2.5, 4, 5, 8, 10].reduce((closest, step) =>
    Math.abs(step - relativeStep) < Math.abs(closest - relativeStep) ? step : closest,
  )
  const interval = Math.ceil(magnitude * roundedStep)
  const minimum = Math.floor((floor - padding) / interval) * interval
  return {
    min: floor >= 0 ? Math.max(0, minimum) : minimum,
    max: Math.ceil((peak + padding) / interval) * interval,
    interval,
  }
})

function render() {
  if (!container.value || !inView || document.hidden || !container.value.clientWidth) return
  const signature = JSON.stringify([props.labels, props.pointKeys, props.series, props.unit, props.showLegend, props.transitionKey, props.showcase, props.compact])
  if (signature === rendered) return
  rendered = signature
  if (!chart) chart = init(container.value)
  const freshView = previousKey !== props.transitionKey
  previousKey = props.transitionKey
  if (freshView) keyboardPoint.value = -1
  const palette = ['#47ddb0', '#62bde6', '#eeb75d']
  const singleSeries = props.series.length === 1
  chart.setOption({
    animation: true,
    animationDuration: 185,
    animationDurationUpdate: 200,
    animationEasing: 'cubicOut',
    animationEasingUpdate: 'cubicOut',
    backgroundColor: 'transparent',
    color: props.series.map((item, index) => item.color || palette[index % palette.length]),
    legend: {
      show: props.showLegend && props.series.length > 1,
      top: 0,
      right: 0,
      itemWidth: 14,
      itemHeight: 4,
      itemGap: 18,
      icon: 'roundRect',
      inactiveColor: '#3f4c59',
      textStyle: { color: '#8b98a6', fontSize: 10 },
    },
    grid: {
      top: props.series.length > 1 && props.showLegend ? 38 : props.showcase ? 32 : props.compact ? 18 : 20,
      right: props.showcase ? 32 : props.compact ? 12 : 14,
      bottom: props.showcase ? 36 : props.compact ? 24 : 28,
      left: props.compact ? 35 : 42,
    },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(17, 25, 35, 0.94)',
      borderColor: 'rgba(98, 189, 230, 0.2)',
      borderWidth: 1,
      padding: [10, 12],
      transitionDuration: 0.2,
      extraCssText: 'border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.32);',
      confine: true,
      textStyle: { color: '#e8edf2', fontSize: 11 },
      axisPointer: {
        lineStyle: { color: 'rgba(98,189,230,.45)', width: 1, type: 'dashed' },
        label: { color: '#dce8ef', backgroundColor: '#17222d', borderRadius: 6 },
      },
      valueFormatter: (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? `${value} ${props.unit}` : '缺测',
    },
    xAxis: {
      type: 'category',
      boundaryGap: hasBars.value || props.showcase || props.labels.length === 1,
      data: props.labels,
      axisLine: { lineStyle: { color: 'rgba(157,177,195,.14)' } },
      axisTick: { show: false },
      axisLabel: { color: '#a3b0be', fontSize: props.showcase ? 12 : 10, margin: props.compact ? 7 : 12, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      scale: !hasBars.value,
      minInterval: 1,
      splitNumber: props.compact ? 4 : 5,
      ...trendAxis.value,
      name: props.unit,
      nameTextStyle: { color: '#92a0ae', fontSize: 11, align: 'left' },
      splitLine: { lineStyle: { color: 'rgba(157,177,195,.075)', type: 'dashed' } },
      axisLabel: { color: '#8fa9be', fontSize: 9, fontFamily: 'monospace', margin: props.compact ? 6 : 10 },
    },
    series: props.series.map((item, index) => {
      const color = item.color || palette[index % palette.length]
      const data = item.data.map((value, index) => ({ value, name: props.pointKeys?.[index] ?? props.labels[index] ?? String(index) }))
      if (item.kind === 'bar') return {
        id: `trend-bar-${item.name}`, name: item.name, type: 'bar' as const, data,
        barMaxWidth: 54,
        itemStyle: { color, borderRadius: [5, 5, 0, 0] },
        label: { show: item.valueLabels ?? !props.compact, position: 'top' as const, color: '#e8edf2' },
      }
      return {
        id: `trend-${item.name}`,
        name: item.name,
        type: 'line',
        data,
        color,
        step: item.step,
        smooth: false,
        showSymbol: !item.dashed,
        symbol: 'circle',
        symbolSize: props.showcase ? 10 : props.labels.length < 9 ? 6 : 4,
        connectNulls: false,
        lineStyle: {
          color,
          width: item.dashed ? 1.5 : props.showcase ? 3 : 2.2,
          type: item.dashed ? 'dashed' : 'solid',
          shadowBlur: 3,
          shadowColor: 'rgba(71,221,176,.1)',
          shadowOffsetY: 1,
        },
        itemStyle: { color, borderWidth: props.showcase ? 2 : 1, borderColor: '#0d131b' },
        areaStyle: !item.dashed && (singleSeries || props.showcase) ? { origin: 'start', color, opacity: props.showcase ? 0.14 : 0.09 } : undefined,
        label: item.valueLabels ? { show: true, color: '#e8edf2', position: 'top', distance: 10, fontSize: 13 } : undefined,
        emphasis: { focus: 'series', scale: true },
      }
    }),
  }, { notMerge: freshView, replaceMerge: ['series'] })
}

watch(() => [props.labels, props.pointKeys, props.series, props.unit, props.showLegend, props.transitionKey, props.showcase, props.compact], render, { deep: true, flush: 'post' })

function updateVisibility() {
  if (!inView || document.hidden) chart?.getZr().animation.pause()
  else {
    chart?.getZr().animation.resume()
    if (chart && container.value && chart.getWidth() !== container.value.clientWidth) chart.resize()
    render()
  }
}

function movePoint(direction: number) {
  if (!props.labels.length) return
  const index = keyboardPoint.value < 0 ? (direction > 0 ? 0 : props.labels.length - 1) : keyboardPoint.value + direction
  keyboardPoint.value = Math.max(0, Math.min(props.labels.length - 1, index))
  chart?.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: keyboardPoint.value })
}

function clearPoint() {
  keyboardPoint.value = -1
  chart?.dispatchAction({ type: 'hideTip' })
}

onMounted(() => {
  render()
  document.addEventListener('visibilitychange', updateVisibility)
  observer = new ResizeObserver(() => {
    if (!inView || document.hidden) return
    if (chart && container.value && chart.getWidth() !== container.value.clientWidth) chart.resize()
    else render()
  })
  if (container.value) {
    observer.observe(container.value)
    if (typeof IntersectionObserver !== 'undefined') {
      intersection = new IntersectionObserver(([entry]) => {
        inView = entry.isIntersecting
        updateVisibility()
      })
      intersection.observe(container.value)
    }
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  intersection?.disconnect()
  document.removeEventListener('visibilitychange', updateVisibility)
  chart?.dispose()
})
</script>

<template>
  <div class="trend-chart-frame"><div ref="container" class="trend-chart" :style="{ height: `${height}px` }" role="group" :aria-label="chartLabel" tabindex="0" aria-keyshortcuts="ArrowLeft ArrowRight" @keydown.left.prevent="movePoint(-1)" @keydown.right.prevent="movePoint(1)" @blur="clearPoint" /><span class="trend-announcement" aria-live="polite">{{ keyboardLabel }}</span></div>
</template>

<style scoped>
.trend-chart-frame, .trend-chart { width: 100%; min-width: 0; }
.trend-chart:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--radius-xs); }
.trend-announcement { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
