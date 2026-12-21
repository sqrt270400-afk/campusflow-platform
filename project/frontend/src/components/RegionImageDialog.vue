<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, AlertTriangle, Bike, Gauge, Play, ScanLine, Send, ShieldCheck, Timer, VideoOff, Zap } from 'lucide-vue-next'
import { api, ApiError } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { RegionAsset, RegionRecognition } from '@/types/demo'
import { asRecord, errorText, optionalNumber } from '@/utils/domain'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'

const props = defineProps<{ modelValue: boolean; region: RegionAsset | null }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  'create-workorder': [payload: { region: RegionAsset; result: RegionRecognition }]
  closed: []
}>()
const auth = useAuthStore()
const busy = ref(false)
const error = ref('')
const imageError = ref('')
const result = ref<RegionRecognition | null>(null)
const selectedAsset = ref('default')
const uploadFile = ref<File>()
const uploadPreview = ref('')
const useUpload = ref(false)
const uploadAuthorized = ref(false)
const readingUpload = ref(false)
const uploadError = ref('')
const showOriginal = ref(false)
const videoElement = ref<HTMLVideoElement>()
const videoReady = ref(false)
const videoFailed = ref(false)
const videoTime = ref(0)
const videoDuration = ref(0)
const capturedPreview = ref('')
const frozenAt = ref<number | null>(null)
let uploadReadId = 0
const browserMs = ref<number | null>(null)
const annotatedMs = ref<number | null>(null)
let startedAt = 0
let request: AbortController | undefined
const canRecognize = computed(() => ['DISP', 'AI'].includes(auth.role))
const library = computed(() => props.region?.images ?? (props.region?.image_url
  ? [{ id: 'default', name: '默认图片', image_url: props.region.image_url }] : []))
const hasMonitor = computed(() => Boolean(props.region?.video_name || props.region?.video_url))
const isMonitor = computed(() => selectedAsset.value === 'video' && !useUpload.value)
const isSample = computed(() => isMonitor.value && props.region?.video_kind === 'sample')
const playable = computed(() => Boolean(props.region?.video_url) && !videoFailed.value)
const originalUrl = computed(() => useUpload.value ? uploadPreview.value : library.value.find((item) => item.id === selectedAsset.value)?.image_url || '')
const imageUrl = computed(() => (!showOriginal.value && result.value?.annotated_image_url) || originalUrl.value)
const frameOverlay = computed(() => !showOriginal.value && result.value?.annotated_image_url || capturedPreview.value)
const uploadLimit = computed(() => props.region?.upload_max_bytes ?? 20 * 1024 * 1024)
const canSubmit = computed(() => canRecognize.value && (isMonitor.value ? playable.value && videoReady.value : Boolean(originalUrl.value)) && !readingUpload.value && (!useUpload.value || uploadAuthorized.value))
const alerts = computed(() => Array.isArray(result.value?.alerts) ? result.value.alerts : [])
const suggestion = computed(() => result.value?.suggestion || null)
const canDispatch = computed(() => auth.role === 'DISP' && suggestion.value?.type === 'BIKE_TRANSFER' && Boolean(suggestion.value.site_id))
const modelLabel = computed(() => result.value?.model_version?.split(':')[1] || '—')

function cancelPending() {
  request?.abort()
  request = undefined
  busy.value = false
}

function clearCapturedFrame() {
  capturedPreview.value = ''
  frozenAt.value = null
}

function resetResult() {
  cancelPending()
  browserMs.value = null
  annotatedMs.value = null
  result.value = null
  error.value = ''
  imageError.value = ''
  showOriginal.value = false
  clearCapturedFrame()
}

function resetUpload() {
  uploadReadId++
  uploadFile.value = undefined
  uploadPreview.value = ''
  readingUpload.value = false
  uploadError.value = ''
  uploadAuthorized.value = false
}

watch([() => props.modelValue, () => props.region?.id, () => props.region?.video_kind], () => {
  resetResult()
  resetUpload()
  useUpload.value = false
  videoReady.value = false
  videoFailed.value = false
  videoTime.value = 0
  videoDuration.value = 0
  selectedAsset.value = hasMonitor.value ? 'video' : library.value[0]?.id || 'default'
}, { flush: 'sync', immediate: true })

watch(library, (images) => {
  if (selectedAsset.value !== 'video' && !images.some((item) => item.id === selectedAsset.value)) selectedAsset.value = images[0]?.id || 'default'
})

function chooseAsset() {
  useUpload.value = false
  resetUpload()
  resetResult()
}

function selectUpload(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  resetUpload()
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || !file.size || file.size > uploadLimit.value) {
    uploadError.value = `请选择非空 JPG、PNG 或 WebP 图片，文件上限为 ${(uploadLimit.value / 1024 ** 2).toFixed(1)} MiB。`
    if (useUpload.value) resetResult()
    return
  }
  resetResult()
  useUpload.value = true
  readingUpload.value = true
  const serial = uploadReadId
  const reader = new FileReader()
  reader.onload = () => {
    if (serial !== uploadReadId) return
    uploadPreview.value = String(reader.result || '')
    uploadFile.value = file
    readingUpload.value = false
  }
  reader.onerror = () => {
    if (serial !== uploadReadId) return
    uploadError.value = '无法读取所选图片'
    readingUpload.value = false
  }
  reader.readAsDataURL(file)
}

onBeforeUnmount(() => {
  cancelPending()
  clearCapturedFrame()
})

function percent(value: unknown) {
  const number = optionalNumber(value)
  return number === null ? '未测量' : `${(number * 100).toFixed(1)}%`
}

function milliseconds(value: unknown) {
  const number = optionalNumber(value)
  return number === null ? '未测量' : `${Math.round(number)} 毫秒`
}

function videoMetadata(event: Event) {
  const video = event.currentTarget as HTMLVideoElement
  videoDuration.value = Number.isFinite(video.duration) ? video.duration : 0
}

function videoFrameReady(event: Event) {
  const video = event.currentTarget as HTMLVideoElement
  videoReady.value = video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA && !video.seeking
  videoTime.value = video.currentTime
}

function updateVideoTime(event: Event) {
  videoTime.value = (event.currentTarget as HTMLVideoElement).currentTime
}

function videoUnavailable() {
  videoReady.value = false
  videoFailed.value = true
}

function monitorTime(value: number, precise = false) {
  const seconds = Math.max(0, Math.floor(value))
  const time = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
  return precise ? time + '.' + String(Math.floor((value - seconds) * 1000)).padStart(3, '0') : time
}

async function captureCurrentFrame(signal: AbortSignal) {
  const video = videoElement.value
  if (!video || video.seeking || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth || !video.videoHeight) throw new Error('监控画面尚未就绪，请稍后重试')
  video.pause()
  clearCapturedFrame()
  frozenAt.value = video.currentTime
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  const context = canvas.getContext('2d')
  if (!context) throw new Error('当前浏览器无法截取监控画面')
  context.drawImage(video, 0, 0, canvas.width, canvas.height)
  const blob = await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((value) => value ? resolve(value) : reject(new Error('监控截帧失败，请重新播放后再试')), 'image/jpeg', 0.9)
  })
  if (signal.aborted) return undefined
  if (!blob.size || blob.size > uploadLimit.value) throw new Error(`截帧图片为空或超过 ${(uploadLimit.value / 1024 ** 2).toFixed(1)} MiB 上限`)
  const preview = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(new Error('无法加载截帧预览'))
    reader.readAsDataURL(blob)
  })
  if (signal.aborted) return undefined
  capturedPreview.value = preview
  const extension = blob.type === 'image/png' ? 'png' : 'jpg'
  return new File([blob], `monitor-${Date.now()}.${extension}`, { type: blob.type || 'image/jpeg' })
}

function resumeVideo() {
  resetResult()
  void videoElement.value?.play().catch(() => { error.value = '请使用录像播放器的播放按钮继续。' })
}

async function recognize(force = false) {
  if (!props.modelValue || !props.region || busy.value || !canSubmit.value) return
  const regionId = props.region.id
  const controller = new AbortController()
  request = controller
  const started = performance.now()
  startedAt = started
  annotatedMs.value = null
  busy.value = true
  error.value = ''
  imageError.value = ''
  showOriginal.value = false
  let file = useUpload.value ? uploadFile.value : undefined
  const monitor = isMonitor.value
  const origin = monitor ? isSample.value ? 'sample-video' : 'video' : undefined
  try {
    if (monitor) {
      result.value = null
      file = await captureCurrentFrame(controller.signal)
    }
    if (controller.signal.aborted || (monitor && !file)) return
    const response = file
      ? await api.recognizeRegionUpload(regionId, file, controller.signal, origin)
      : await api.recognizeRegion(regionId, force, controller.signal, selectedAsset.value)
    if (request === controller) {
      browserMs.value = performance.now() - started
      result.value = response
    }
  } catch (reason) {
    if (request === controller) {
      const missingRoute = file && reason instanceof ApiError && reason.status === 404
        && asRecord(reason.payload).code !== 'REGION_NOT_FOUND'
      error.value = missingRoute ? '当前后端缺少图片上传识别接口。启动新版后端后，可再次识别这张图片。' : errorText(reason)
    }
  } finally {
    if (request === controller) {
      request = undefined
      busy.value = false
    }
  }
}

function imageReady(event: Event) {
  const loaded = event.currentTarget as HTMLImageElement
  const src = loaded.getAttribute('src')
  if (src !== (isMonitor.value ? frameOverlay.value : imageUrl.value)) return
  imageError.value = ''
  if (result.value && src === result.value.annotated_image_url) annotatedMs.value = performance.now() - startedAt
}

function imageUnavailable(event: Event) {
  const src = (event.currentTarget as HTMLImageElement).getAttribute('src')
  if (!src || src !== (isMonitor.value ? frameOverlay.value : imageUrl.value)) return
  imageError.value = isMonitor.value ? '无法加载识别画面，可切换查看原帧或继续播放。' : '无法加载区域图片，请检查原图或标注结果是否可用。'
}

function createWorkorder() {
  if (!props.region || !result.value || !canDispatch.value) return
  emit('create-workorder', { region: props.region, result: result.value })
}
</script>

<template>
  <el-dialog :model-value="modelValue" :title="region ? `${region.name} · ${hasMonitor ? '监控录像' : '区域识别'}` : '区域识别'" :width="hasMonitor || result ? 'min(1100px, 96vw)' : 'min(800px, 96vw)'" top="5vh" destroy-on-close class="region-recognition-dialog" @update:model-value="emit('update:modelValue', $event)" @closed="emit('closed')">
    <div v-if="region" class="region-viewer" :aria-busy="busy">
      <div class="region-source-controls">
        <label for="region-library-image">区域画面</label>
        <select v-if="hasMonitor || library.length" id="region-library-image" v-model="selectedAsset" @change="chooseAsset">
          <option v-if="hasMonitor" value="video">监控录像</option>
          <option v-for="item in library" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
        <span v-else>此区域暂无目录图片</span>
        <button v-if="useUpload && (hasMonitor || library.length)" type="button" class="btn btn-sm" @click="chooseAsset">返回区域画面</button>
        <p v-if="isMonitor && region.video_name" class="monitor-source" :class="{ sample: isSample }">
          <strong>{{ isSample ? '共用示例 · 该点位录像待接入' : playable ? '点位录像' : '录像待接入' }}</strong>
          <code>video/{{ region.video_name }}</code>
        </p>
        <details v-if="canRecognize" class="region-upload">
          <summary>上传图片识别</summary>
          <label for="region-upload-image">选取当前区域的现场照片</label>
          <input id="region-upload-image" type="file" accept="image/jpeg,image/png,image/webp" :aria-describedby="uploadError ? 'region-upload-error' : undefined" :aria-invalid="Boolean(uploadError)" @change="selectUpload" />
          <p v-if="useUpload && uploadFile" class="region-upload-filename">已选择 {{ uploadFile.name }} · 本地图像特征检测器</p>
          <p v-if="uploadError" id="region-upload-error" role="alert">{{ uploadError }}</p>
          <p v-if="readingUpload" role="status">正在读取本地图片…</p>
          <label v-if="useUpload && uploadFile" class="upload-confirm"><input v-model="uploadAuthorized" type="checkbox" />已确认图片归属当前区域，并获得使用授权</label>
        </details>
      </div>
      <div v-if="result" class="region-meta"><strong class="region-result-flag"><em v-if="result.cache_hit" class="cache-badge"><Zap />缓存命中 · 未重新推理</em>{{ result.count }} 辆单车 · 分析完成</strong></div>
      <div class="recognition-layout" :class="{ 'has-result': result }">
        <div class="visual-column">
          <div class="region-image-wrap">
            <div v-if="isMonitor && playable" class="monitor-frame" :class="{ 'frame-frozen': frozenAt !== null }">
              <video :key="region.id + ':' + region.video_kind" ref="videoElement" :src="region.video_url!" :controls="frozenAt === null" autoplay muted loop playsinline preload="auto"
                :aria-label="`${region.name}监控录像`" @loadedmetadata="videoMetadata" @loadeddata="videoFrameReady" @seeked="videoFrameReady" @seeking="videoReady = false" @timeupdate="updateVideoTime" @error="videoUnavailable"></video>
              <img v-if="frameOverlay" :key="frameOverlay" class="monitor-overlay" :src="frameOverlay" :alt="result && !showOriginal ? '本次截帧识别标注图' : '本次截帧原图'"
                @load="imageReady" @error="imageUnavailable" />
              <div class="monitor-status"><span>{{ isSample ? '共用示例录像' : '区域录像回放' }}</span><span v-if="frozenAt === null">{{ monitorTime(videoTime) }} / {{ monitorTime(videoDuration) }}</span><span v-else>已停在 {{ monitorTime(frozenAt, true) }}</span></div>
            </div>
            <div v-else-if="isMonitor" class="monitor-empty" role="status">
              <VideoOff aria-hidden="true" /><strong>{{ videoFailed ? '录像无法播放' : '该点位暂无录像' }}</strong>
              <p>{{ videoFailed ? '请检查录像是否为浏览器可播放的 MP4。' : '在 video 目录放入上方同名 MP4 后，重新打开该点位。' }}</p>
            </div>
            <img v-else-if="imageUrl" :key="imageUrl" :src="imageUrl" :alt="`${region.name}${result && !showOriginal ? '标注图' : '原图'}`" @load="imageReady" @error="imageUnavailable" />
            <p v-else>请选择对应区域图片，或上传现场照片。</p>
            <Transition name="surface-in"><div v-if="busy" class="recognizing-mask" role="status"><ScanLine aria-hidden="true" /><span>{{ isMonitor ? '本帧已暂停，正在识别…' : '正在识别区域单车…' }}</span></div></Transition>
          </div>
          <button v-if="result" type="button" class="btn btn-sm region-compare" :aria-pressed="showOriginal" @click="showOriginal = !showOriginal">{{ showOriginal ? '查看标注图' : isMonitor ? '查看本次截帧' : '查看原图' }}</button>
          <div v-if="result" class="recognition-summary">
            <span><Bike />检测数量<strong>{{ result.count }} 辆</strong></span>
            <span><Timer />识别含解码<strong>{{ result.cache_hit ? '未运行' : milliseconds(result.inference_ms) }}</strong></span>
            <span><Gauge />浏览器请求<strong>{{ milliseconds(browserMs) }}</strong></span>
          </div>
        </div>
        <Transition name="surface-in">
        <aside v-if="result" class="analysis-panel">
          <div class="analysis-heading"><h3>识别分析</h3><ShieldCheck /></div>
          <AiAdvicePanel v-if="result.result_id && !isSample" scope="region" :item-id="result.result_id" :key="result.result_id" title="AI 调度建议" />
          <div class="alert-list">
            <div v-for="alert in alerts" :key="alert.code" class="analysis-alert" :class="alert.severity.toLowerCase()"><AlertTriangle v-if="alert.severity !== 'INFO'" /><ShieldCheck v-else /><span><strong>{{ alert.message }}</strong><small>{{ alert.code }}</small></span></div>
          </div>
          <div class="analysis-metrics">
            <div><span>容量使用率</span><strong :class="{ danger: (result.metrics.usage_ratio || 0) >= 0.85 }">{{ percent(result.metrics.usage_ratio) }}</strong><small>估算容量 {{ result.metrics.capacity ?? '—' }} 辆</small></div>
            <div><span>平均置信度</span><strong>{{ percent(result.metrics.average_confidence) }}</strong><small>最高 {{ percent(result.metrics.max_confidence) }}</small></div>
            <div><span>低置信目标</span><strong>{{ result.metrics.low_confidence_count }} 个</strong><small>占比 {{ percent(result.metrics.low_confidence_ratio) }}</small></div>
            <div><span>检测框覆盖率</span><strong>{{ percent(result.metrics.coverage_ratio) }}</strong><small>面积求和，未去除重叠</small></div>
          </div>
          <div class="performance-line"><span>设备 {{ result.device }} · 输入 {{ result.imgsz }}</span><span>服务端 {{ milliseconds(result.timings_ms?.service_ms) }} · 标注图就绪 {{ milliseconds(annotatedMs) }}</span></div>
          <details v-if="!result.cache_hit && result.timings_ms"><summary>识别耗时明细</summary><div v-for="[label, key] in [['请求准备与合并等待', 'request_before_worker_ms'], ['Worker 排队', 'queue_ms'], ['进程启动', 'worker_start_ms'], ['依赖导入', 'dependency_import_ms'], ['权重加载', 'weight_load_ms'], ['权重哈希', 'weight_hash_ms'], ['合成预热', 'warmup_ms'], ['解码与批次交接', 'decode_batch_ms'], ['模型推理', 'inference_ms'], ['标注', 'annotation_ms']]" :key="key">{{ label }}：{{ milliseconds(result.timings_ms[key]) }}</div></details>
          <div v-if="suggestion && !isSample && result.site_id" class="workorder-suggestion" :class="suggestion.severity.toLowerCase()">
            <span>规则调度建议</span>
            <h4>{{ suggestion.type === 'BIKE_TRANSFER' ? `建议${suggestion.direction === 'OUT' ? '调出' : '调入'} ${suggestion.recommended_quantity} 辆` : '当前无需调拨' }}</h4>
            <p>{{ suggestion.reason }}</p>
            <button v-if="canDispatch" class="btn btn-primary" @click="createWorkorder"><Send />按建议下达工单</button>
          </div>
          <div class="model-footnote" :title="result.model_version">{{ modelLabel }} · {{ result.image_width }}×{{ result.image_height }} · {{ result.rule_version }}</div>
        </aside>
        </Transition>
      </div>
      <p v-if="imageError" class="region-error">{{ imageError }}</p>
      <div v-if="error" role="alert" class="error-banner region-error"><AlertCircle /><span>{{ error }}</span></div>
    </div>
    <template #footer>
      <div v-if="region" class="region-actions">
        <button v-if="isMonitor && frozenAt !== null" type="button" class="btn" :disabled="busy" @click="resumeVideo"><Play aria-hidden="true" />继续播放</button>
        <button v-if="canRecognize" type="button" class="btn btn-primary" :disabled="busy || !canSubmit" @click="recognize(Boolean(result))"><ScanLine aria-hidden="true" />{{ busy ? (isMonitor ? '截帧识别中…' : '识别中…') : result ? (isMonitor ? '重新识别本帧' : '重新识别') : isMonitor ? '截取当前帧并识别' : '开始识别' }}</button>
        <span v-else class="readonly-note">当前角色可查看画面</span>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.region-viewer { display: grid; gap: 14px; }
:global(.region-recognition-dialog) { display: flex; flex-direction: column; max-height: 90dvh; }
:global(.region-recognition-dialog .el-dialog__body) { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding-block: 8px; }
:global(.region-recognition-dialog .el-dialog__footer) { flex-shrink: 0; }
.region-source-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; color: var(--text-soft); font-size: 13px; }
.region-source-controls select { min-height: 36px; max-width: 100%; padding: 4px 8px; background: var(--surface); color: var(--text); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); }
.region-upload { flex-basis: 100%; border-top: 1px solid var(--line); }
.region-upload summary { padding: 8px 0; cursor: pointer; }
.region-upload input[type=file] { display: block; max-width: 100%; min-height: 36px; margin-top: 6px; }
.region-upload [role=alert] { color: var(--red); }
.region-upload-filename { overflow-wrap: anywhere; }
.upload-confirm { display: inline-flex; gap: 8px; align-items: center; min-height: 36px; }
.region-compare { align-self: flex-start; }
.region-meta { display: flex; align-items: center; justify-content: space-between; gap: 12px; color: var(--muted); font-family: var(--mono); font-size: 9px; }
.region-meta > span { display: flex; align-items: center; gap: 7px; }
.region-meta i { width: 5px; height: 5px; background: var(--accent); border-radius: 50%; box-shadow: 0 0 10px var(--accent); }
.region-meta strong { color: var(--accent); font-size: 12px; }
.region-result-flag { display: inline-flex; align-items: center; gap: 9px; }
.cache-badge { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; color: var(--cyan); font-family: var(--mono); font-size: 8px; font-style: normal; background: rgba(98,189,230,.08); border: 1px solid rgba(98,189,230,.24); border-radius: var(--radius-pill); }
.cache-badge svg { width: 10px; height: 10px; }
.recognition-layout { display: grid; gap: 14px; align-items: start; }
.recognition-layout.has-result { grid-template-columns: minmax(0, 1.65fr) minmax(280px, 1fr); }
.visual-column { display: flex; min-width: 0; flex-direction: column; gap: 10px; }
.region-image-wrap { position: relative; display: grid; overflow: hidden; min-height: 80px; place-items: center; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-md); }
.region-image-wrap img { display: block; width: 100%; max-height: 56dvh; object-fit: contain; }
.monitor-frame { position: relative; width: 100%; overflow: hidden; background: #050a0d; }
.monitor-frame video { display: block; width: 100%; max-height: 56dvh; aspect-ratio: 16 / 9; object-fit: contain; }
.monitor-frame .monitor-overlay { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; pointer-events: none; }
.monitor-frame.frame-frozen { pointer-events: none; }
.monitor-status { position: absolute; z-index: 1; inset: 8px 8px auto; display: flex; justify-content: space-between; gap: 8px; color: #eaf3f6; font-size: 11px; pointer-events: none; }
.monitor-status span { background: rgba(2,8,12,.78); padding: 4px 7px; border-radius: var(--radius-xs); }
.monitor-source { display: flex; flex-wrap: wrap; gap: 2px 8px; color: var(--muted); font-size: 12px; }
.monitor-source.sample strong { color: var(--amber); }
.monitor-source code { overflow-wrap: anywhere; }
.monitor-empty { display: grid; min-height: 200px; width: 100%; place-content: center; justify-items: center; gap: 8px; padding: 24px; color: var(--text-soft); text-align: center; }
.monitor-empty svg { width: 26px; color: var(--muted); }
.monitor-empty p { font-size: 12px; }
.recognizing-mask { position: absolute; inset: auto 8px 8px; display: flex; align-items: center; gap: 10px; padding: 10px; color: var(--accent); font-size: 13px; background: var(--surface-raised); border-radius: var(--radius-sm); }
.recognizing-mask svg { width: 18px; }
.recognizing-mask small { color: var(--muted); font-size: 9px; }
.recognition-summary { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.recognition-summary > span { display: flex; align-items: center; gap: 6px; padding: 11px 12px; color: var(--muted); font-size: 9px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-md); }
.recognition-summary svg { width: 14px; color: var(--accent); }
.recognition-summary strong { margin-left: auto; color: var(--text); font-family: var(--mono); font-size: 10px; }
.analysis-panel { display: flex; min-width: 0; padding: 16px; flex-direction: column; gap: 12px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: var(--radius-lg); }
.analysis-heading { display: flex; align-items: center; justify-content: space-between; }
.analysis-heading span, .workorder-suggestion > span { color: var(--cyan); font-family: var(--mono); font-size: 7px; letter-spacing: .13em; }
.analysis-heading h3 { margin-top: 4px; font-size: 16px; font-weight: 560; }
.analysis-heading > svg { width: 19px; color: var(--accent); }
.alert-list { display: grid; gap: 7px; }
.analysis-alert { display: flex; align-items: center; gap: 9px; padding: 10px 11px; color: var(--accent); background: rgba(71,221,176,.055); border: 1px solid rgba(71,221,176,.16); border-radius: var(--radius-md); }
.analysis-alert.warning { color: var(--amber); background: rgba(238,183,93,.065); border-color: rgba(238,183,93,.22); }
.analysis-alert.critical { color: var(--red); background: rgba(255,101,119,.075); border-color: rgba(255,101,119,.32); box-shadow: 0 0 20px rgba(255,101,119,.06); }
.analysis-alert svg { flex-shrink: 0; width: 16px; }
.analysis-alert strong, .analysis-alert small { display: block; }
.analysis-alert strong { font-size: 10px; font-weight: 550; }
.analysis-alert small { margin-top: 3px; font-family: var(--mono); font-size: 7px; opacity: .65; }
.analysis-metrics { display: grid; grid-template-columns: repeat(2, 1fr); gap: 7px; }
.analysis-metrics > div { padding: 10px; background: rgba(255,255,255,.018); border: 1px solid var(--line); border-radius: var(--radius-md); }
.analysis-metrics span, .analysis-metrics small { display: block; color: var(--muted); font-size: 12px; }
.analysis-metrics strong { display: block; margin: 6px 0 4px; color: var(--text); font-family: var(--mono); font-size: 16px; font-weight: 500; }
.analysis-metrics strong.danger { color: var(--red); }
.performance-line { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 11px; }
.workorder-suggestion { margin-top: auto; padding: 12px; background: rgba(71,221,176,.045); border: 1px solid rgba(71,221,176,.15); border-radius: var(--radius-md); }
.workorder-suggestion.warning { background: rgba(238,183,93,.05); border-color: rgba(238,183,93,.22); }
.workorder-suggestion.critical { background: rgba(255,101,119,.055); border-color: rgba(255,101,119,.28); }
.workorder-suggestion h4 { margin-top: 6px; font-size: 14px; font-weight: 550; }
.workorder-suggestion p { margin: 7px 0 11px; color: var(--muted); font-size: 9px; line-height: 1.6; }
.workorder-suggestion .btn { width: 100%; }
.model-footnote { overflow: hidden; color: var(--muted); font-family: var(--mono); font-size: 7px; text-overflow: ellipsis; white-space: nowrap; }
.analysis-placeholder { display: flex; align-items: center; justify-content: center; padding: 30px; flex-direction: column; text-align: center; background: rgba(255,255,255,.012); border: 1px dashed var(--line); border-radius: var(--radius-lg); }
.analysis-placeholder svg { width: 30px; color: var(--accent); opacity: .65; }
.analysis-placeholder h3 { margin-top: 15px; font-size: 15px; }
.analysis-placeholder p { max-width: 240px; margin-top: 8px; color: var(--muted); font-size: 10px; line-height: 1.7; }
.region-actions { display: flex; align-items: center; justify-content: flex-end; gap: 16px; }
.region-actions > span:first-child { max-width: 650px; color: var(--muted); font-size: 9px; line-height: 1.6; }
.region-error { margin: 0; color: var(--red); font-size: 10px; }
.readonly-note { color: var(--amber); }
@media (max-width: 900px) { .recognition-layout.has-result { grid-template-columns: 1fr; } }
@media (max-width: 600px) { .recognition-summary, .analysis-metrics { grid-template-columns: 1fr; } .region-actions, .performance-line { align-items: stretch; flex-direction: column; } .region-actions, .region-actions .btn { width: 100%; } }
</style>
