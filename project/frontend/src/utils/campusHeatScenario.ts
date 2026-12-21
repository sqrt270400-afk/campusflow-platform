import type { HeatSample } from './campusHeatmap'

type Hotspot = readonly [name: string, x: number, y: number, width: number, height: number, intensity: number, monitorId?: string]
type ScenarioHotspot = HeatSample & { name: string; monitorId?: string; spreadX: number; spreadY: number }

const hotspots: readonly Hotspot[] = [
  ['东门通道', 13.15, 30.08, 9.09, 5.49, 59, 'map-dongmen'],
  ['三期宿舍', 34.71, 15.59, 18.95, 6.37, 60, 'map-sanqi_sushe'],
  ['29–30 栋宿舍', 52.55, 11.80, 11.52, 3.62, 58],
  ['29–30 栋宿舍出入口', 51.72, 16.58, 1.33, 7.03, 56],
  ['J4 教学楼东侧', 58.45, 19.98, 2.49, 7.46, 56],
  ['S4 实验楼与图书馆之间', 52.49, 28.59, 3.66, 8.23, 57],
  ['图书馆入口', 55.65, 38.47, 5.76, 6.04, 59, 'region-library'],
  ['第六饭堂入口', 69.45, 41.88, 4.43, 3.62, 56],
  ['26–28 栋宿舍通道', 85.63, 24.42, 4.21, 12.40, 58],
  ['一期宿舍 5–7 栋之间', 23.68, 42.21, 3.66, 6.48, 58],
  ['一期宿舍 4 栋入口', 20.25, 45.88, 1.88, 6.15, 56],
  ['一期宿舍 1–4 栋之间', 17.45, 49.78, 1.83, 5.16, 56],
  ['一、二饭堂南侧通道', 18.20, 63.83, 3.21, 4.06, 56],
  ['J3 教学楼入口', 37.84, 55.49, 3.60, 6.04, 58],
  ['J2 教学楼入口', 33.74, 61.53, 2.83, 6.04, 57],
  ['J1 教学楼入口', 30.25, 66.36, 3.05, 7.79, 57],
  ['二期宿舍南侧通道', 61.28, 63.67, 15.57, 8.34, 59],
  ['五期宿舍南侧通道', 80.11, 57.63, 13.91, 4.61, 60, 'map-wuqi_sushe'],
  ['S5–S10 实训楼通道', 80.17, 66.90, 15.79, 2.52, 58],
]

export const SCENARIO_UPDATE_MS = 1000
export const SCENARIO_STEPS = 12
export const SCENARIO_HOTSPOT_COUNT = hotspots.length

function seeded(seed: number) {
  const value = Math.sin(seed * 12.9898 + 78.233) * 43758.5453
  return value - Math.floor(value)
}

function forcedValue(name: string, slot: number) {
  if (name.includes('宿舍')) return slot < 6 ? 60 : slot === 6 ? 39 : 10
  if (name.includes('教学')) return slot < 6 ? 10 : slot === 6 ? 39 : 60
  return null
}

const stableWarmSpots = new Set(hotspots.map((_, index) => index)
  .filter((index) => !hotspots[index]![0].includes('宿舍') && !hotspots[index]![0].includes('教学'))
  .sort((left, right) => seeded(left * 17) - seeded(right * 17))
  .slice(0, 3))

function stateAt(slot: number): ScenarioHotspot[] {
  return hotspots.map(([name, x, y, width, height, intensity, monitorId], index) => {
    const forced = forcedValue(name, slot)
    const warmth = stableWarmSpots.has(index)
      ? 46 + seeded(index * 31) * 7 + Math.sin(slot * .45 + index) * 3
      : 13 + seeded(index * 37) * 6 + Math.sin(slot * .38 + index) * 2
    return {
      name, monitorId, x, y,
      value: forced ?? Math.min(intensity + 2, warmth),
      spreadX: Math.max(1.2, width * .72),
      spreadY: Math.max(2.1, height * .76),
    }
  })
}

const states = Array.from({ length: 13 }, (_, slot) => stateAt(slot))

export function scenarioHotspots(frame: number, offsetMinutes = 0): ScenarioHotspot[] {
  const position = Math.min(12, Math.max(0, (offsetMinutes + 30) / 5))
  const left = Math.floor(position)
  const right = Math.min(12, left + 1)
  const progress = position - left
  const blend = progress * progress * (3 - 2 * progress)
  const cycle = frame * Math.PI * 2 / SCENARIO_STEPS
  return hotspots.map((_, index) => {
    const from = states[left]![index]!
    const to = states[right]![index]!
    const phase = cycle + index * 1.37
    const groupPhase = from.name.includes('宿舍') ? 0 : from.name.includes('教学') ? 1.1 : index * .4
    const mix = (a: number, b: number) => a + (b - a) * blend
    return {
      name: from.name,
      monitorId: from.monitorId,
      x: mix(from.x, to.x) + Math.sin(phase) * 1.15,
      y: mix(from.y, to.y) + Math.cos(phase) * .8,
      value: mix(from.value, to.value) + Math.sin(cycle + groupPhase) * 7.2,
      spreadX: mix(from.spreadX, to.spreadX) * (1 + Math.sin(phase + .4) * .12),
      spreadY: mix(from.spreadY, to.spreadY) * (1 + Math.cos(phase + .4) * .12),
    }
  })
}
