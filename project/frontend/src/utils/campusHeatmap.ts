export type HeatMode = 'scenario' | 'quantity' | 'risk'
export type HeatSample = { x: number; y: number; value: number; spreadX?: number; spreadY?: number }
type HeatStop = { value: number; color: string; label: string }

const WIDTH = 320
const HEIGHT = 180

const HEAT_SCALES = {
  scenario: [
    { value: 0, color: '#123d35', label: '稀疏' },
    { value: 18, color: '#2b9b68', label: '舒适' },
    { value: 32, color: '#a9bd55', label: '流动' },
    { value: 43, color: '#f0c55c', label: '较多' },
    { value: 54, color: '#ef7e4d', label: '聚集' },
    { value: 62, color: '#f04456', label: '密集' },
  ],
  quantity: [
    { value: 0, color: '#6684a6', label: '0' },
    { value: 15, color: '#82a3ad', label: '15' },
    { value: 30, color: '#e8b16d', label: '30' },
    { value: 42, color: '#f89157', label: '42' },
    { value: 60, color: '#f34761', label: '≥60 辆' },
  ],
  risk: [
    { value: 0, color: '#54a983', label: '低' },
    { value: 0.5, color: '#f3b95c', label: '预警' },
    { value: 1, color: '#fa6279', label: '高' },
  ],
} as const

export function heatScale(mode: HeatMode, peakQuantity = 0): readonly HeatStop[] {
  if (mode !== 'quantity' || peakQuantity <= 60) return HEAT_SCALES[mode]
  const step = peakQuantity >= 1000 ? 50 : peakQuantity >= 200 ? 20 : 10
  const maximum = Math.ceil(peakQuantity / step) * step
  return HEAT_SCALES.quantity.map((stop, index, stops) => {
    const value = Math.round(stop.value * maximum / 60)
    return { ...stop, value, label: index === stops.length - 1 ? `≥${value} 辆` : String(value) }
  })
}

export function heatGradient(scale: readonly HeatStop[]) {
  const max = scale.at(-1)!.value
  const stops = scale.map(({ color, value }) => color + ' ' + (value / max * 100) + '%')
  return 'linear-gradient(90deg, ' + stops.join(', ') + ')'
}

function scenarioField(samples: HeatSample[]) {
  const field = new Float32Array(WIDTH * HEIGHT)
  field.fill(6)
  for (const { x, y, value, spreadX = 2.8, spreadY = 4.5 } of samples) {
    const centerX = x * WIDTH / 100
    const centerY = y * HEIGHT / 100
    const radiusX = spreadX * WIDTH / 100
    const radiusY = spreadY * HEIGHT / 100
    for (let row = Math.max(0, Math.floor(centerY - 3 * radiusY)); row < Math.min(HEIGHT, Math.ceil(centerY + 3 * radiusY)); row++) {
      const distanceY = ((row - centerY) / radiusY) ** 2
      for (let col = Math.max(0, Math.floor(centerX - 3 * radiusX)); col < Math.min(WIDTH, Math.ceil(centerX + 3 * radiusX)); col++) {
        const distance = ((col - centerX) / radiusX) ** 2 + distanceY
        const intensity = value * Math.exp(-.72 * Math.max(0, distance - .32))
        const pixel = row * WIDTH + col
        field[pixel] = Math.max(field[pixel], intensity)
      }
    }
  }
  return field
}

export function drawHeatmap(samples: HeatSample[], mode: HeatMode, stops: readonly HeatStop[]) {
  const canvas = document.createElement('canvas')
  canvas.width = WIDTH
  canvas.height = HEIGHT
  const context = canvas.getContext('2d')
  if (!context) return ''
  const image = context.createImageData(WIDTH, HEIGHT)
  const scale = stops.map(({ value, color }) => (
    { value, rgb: [1, 3, 5].map((index) => Number.parseInt(color.slice(index, index + 2), 16)) }
  ))
  const max = scale.at(-1)!.value
  const field = mode === 'scenario' ? scenarioField(samples) : null
  const variance = 15 ** 2
  const points = samples.map(({ x, y, value }) => ({ x: x * WIDTH / 100, y: y * HEIGHT / 100, value }))
  for (let row = 0; row < HEIGHT; row++) {
    for (let col = 0; col < WIDTH; col++) {
      const pixel = row * WIDTH + col
      let peak = 0
      let weighted = 0
      if (field) {
        weighted = field[pixel]

      } else {
        let total = 0
        for (const point of points) {
          const distance = (col - point.x) ** 2 + (row - point.y) ** 2
          if (distance > 9 * variance) continue
          const influence = Math.exp(-distance / (2 * variance))
          peak = Math.max(peak, influence)
          total += influence
          weighted += point.value * influence
        }
        if (peak < 0.04) continue
        weighted /= total
      }
      const value = Math.min(max, Math.max(0, weighted))
      const band = Math.max(1, scale.findIndex((stop) => stop.value >= value))
      const lower = scale[band - 1]
      const upper = scale[band]
      const fraction = (value - lower.value) / (upper.value - lower.value)
      const offset = pixel * 4
      for (let channel = 0; channel < 3; channel++) {
        image.data[offset + channel] = lower.rgb[channel] + (upper.rgb[channel] - lower.rgb[channel]) * fraction
      }
      const intensity = value / max
      const opacity = field ? .14 + .56 * intensity ** 1.25
        : (mode === 'risk' ? 0.35 + 0.45 * intensity : 0.13 + 0.58 * intensity) * peak ** 1.6
      image.data[offset + 3] = opacity * 255
    }
  }
  context.putImageData(image, 0, 0)
  return canvas.toDataURL()
}
