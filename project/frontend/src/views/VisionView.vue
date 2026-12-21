<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { AlertCircle, Check, Eye, FilePenLine, Plus, RefreshCw, ScanLine, ShieldAlert, SlidersHorizontal, Wrench } from 'lucide-vue-next'
import { ElMessage } from 'element-plus'
import { api } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import type { Observation, Site } from '@/types'
import { displayLabel, shortReference, aiCountOf, asRecord, asText, errorText, firstValue, formatDate, inventoryOf, optionalNumber, qualityOf, siteId, siteName, sourceOf } from '@/utils/domain'
import PageHeader from '@/components/PageHeader.vue'
import PageMetrics from '@/components/PageMetrics.vue'
import SourceTag from '@/components/SourceTag.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import DataState from '@/components/DataState.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import AiAdvicePanel from '@/components/AiAdvicePanel.vue'
import { useResponsiveDrawerSize } from '@/utils/useResponsiveDrawerSize'

const auth = useAuthStore()
const route = useRoute()
const observations = ref<Observation[]>([])
const sites = ref<Site[]>([])
const loading = ref(false)
const error = ref('')
const siteLoadError = ref('')
const uploadLimit = ref<number | null>(null)
const showDetectionBoxes = ref(true)
const mediaError = ref(false)
const methodFilter = ref('ALL')
const sourceFilter = ref('ALL')
const selected = ref<Observation | null>(null)
const detailOpen = ref(false)
const drawerSize = useResponsiveDrawerSize(470)
let queuedCalibration: Observation | null = null
let queuedReview: Observation | null = null
const dialog = ref<'create' | 'calibrate' | null>(null)
const dialogError = ref('')
const busy = ref(false)
const createForm = reactive({ site_id: '', processing_method: 'SIMULATED', source_label: 'SIMULATED', input_kind: 'SIMULATED_CAMERA', count: 0, quality: 'VALID', confidence: 0.9, note: '', authorization_confirmed: false })
const uploadFile = ref<File | null>(null)
const calibrateForm = reactive({ corrected_count: 0, reason: '' })

const filtered = computed(() => observations.value.filter((observation) => {
  const method = observationMethod(observation)
  return (methodFilter.value === 'ALL' || method === methodFilter.value) && (sourceFilter.value === 'ALL' || sourceOf(observation) === sourceFilter.value)
}))
const methodCounts = computed(() => ['MODEL', 'MANUAL', 'SIMULATED', 'REPLAY'].map((method) => ({ method, count: observations.value.filter((item) => observationMethod(item) === method).length })))
const observationMetrics = computed(() => {
  const observedSites = new Set(observations.value.flatMap(({ site_id }) => site_id == null ? [] : [String(site_id)]))
  return [
    { label: '观测记录', value: observations.value.length, unit: '条', icon: ScanLine },
    { label: '本次筛选命中', value: filtered.value.length, unit: '条', icon: Eye },
    { label: '已有 AI 校准值', value: observations.value.filter((item) => correctedCount(item) !== null).length, unit: '条', icon: FilePenLine, tone: 'good' },
    { label: '观测覆盖站点', value: observedSites.size, unit: '站' },
  ]
})
const selectedSite = computed(() => sites.value.find((site) => String(siteId(site)) === String(selected.value?.site_id)) || { id: '' })
const selectedMedia = computed(() => {
  const metadata = asRecord(selected.value?.metadata)
  const execution = asRecord(metadata.model_execution)
  const boxes = Array.isArray(execution.detections) ? execution.detections.map((item) => asRecord(item).bbox_xyxy)
    .filter((value): value is number[] => Array.isArray(value) && value.length === 4 && value.every(Number.isFinite)) : []
  return { available: selected.value?.input_kind === 'IMAGE' && Boolean(asRecord(metadata.upload).upload_id),
    width: Number(execution.image_width) || 0, height: Number(execution.image_height) || 0, boxes }
})
watch(() => selected.value?.id, () => { showDetectionBoxes.value = true; mediaError.value = false })

function observationMethod(observation: Observation) {
  return asText(firstValue(observation, ['processing_method', 'method', 'count_method']), 'NOT_MEASURED').toUpperCase()
}

function rawCount(observation: Observation) {
  return optionalNumber(firstValue(observation, ['raw_count', 'original_count', 'observed_count', 'count', 'value']))
    ?? (observationMethod(observation) === 'MODEL' ? optionalNumber(asRecord(observation.metadata).raw_model_count) : null)
}

function correctedCount(observation: Observation) {
  return optionalNumber(firstValue(observation, ['corrected_count', 'calibrated_count', 'manual_count', 'adjusted_count']))
}

async function load() {
  if (loading.value) return
  loading.value = true
  const focusId = typeof route.query.observation === 'string' ? route.query.observation : undefined
  const [items, dashboard] = await Promise.allSettled([api.observations(focusId), api.dashboard()] as const)
  if (items.status === 'fulfilled') {
    observations.value = items.value
    const focused = focusId && items.value.find((item) => String(item.id) === focusId)
    if (focused && !selected.value) openDetail(focused)
    if (selected.value) {
      selected.value = items.value.find((item) => item.id === selected.value?.id) || null
      if (!selected.value) detailOpen.value = false
    }
  }
  if (dashboard.status === 'fulfilled') sites.value = dashboard.value.sites
  error.value = items.status === 'rejected' ? errorText(items.reason) : ''
  siteLoadError.value = dashboard.status === 'rejected' ? errorText(dashboard.reason) : ''
  loading.value = false
}

function openCreate() {
  dialogError.value = ''
  uploadFile.value = null
  createForm.processing_method = 'MODEL'
  createForm.source_label = auth.environment === 'PROD' ? 'REAL' : 'SIMULATED'
  createForm.input_kind = 'IMAGE'
  createForm.quality = 'VALID'
  createForm.count = 0
  createForm.note = ''
  createForm.authorization_confirmed = false
  dialog.value = 'create'
  void api.visionUploadOptions().then((options) => { uploadLimit.value = options.max_bytes }).catch(() => { uploadLimit.value = null })
}

function selectUploadFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  createForm.authorization_confirmed = false
  if (file && uploadLimit.value !== null && file.size > uploadLimit.value) {
    dialogError.value = `文件超过服务器 ${Number((uploadLimit.value / 1048576).toFixed(2))} MiB 上传上限。`
    uploadFile.value = null
    input.value = ''
    return
  }
  dialogError.value = ''
  uploadFile.value = file
  createForm.input_kind = file && (file.type.startsWith('video/') || /\.(mp4|mov)$/i.test(file.name)) ? 'RECORDED_VIDEO' : 'IMAGE'
}

function fileAsBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      resolve(result.includes(',') ? result.slice(result.indexOf(',') + 1) : result)
    }
    reader.onerror = () => reject(new Error('本地文件读取失败'))
    reader.readAsDataURL(file)
  })
}

function openCalibrate(observation: Observation) {
  selected.value = observation
  calibrateForm.corrected_count = correctedCount(observation) ?? rawCount(observation) ?? 0
  calibrateForm.reason = ''
  dialogError.value = ''
  dialog.value = 'calibrate'
}

function calibrateAfterDetail(observation: Observation) {
  queuedCalibration = observation
  detailOpen.value = false
}

function onDetailClosed() {
  if (queuedCalibration) openCalibrate(queuedCalibration)
  queuedCalibration = null
}

async function submit() {
  if (busy.value) return
  dialogError.value = ''
  if (dialog.value === 'create') {
    if (!createForm.site_id || (createForm.processing_method !== 'MODEL' && createForm.quality === 'VALID' && (!Number.isInteger(createForm.count) || createForm.count < 0))) {
      dialogError.value = '请选择站点；有效观测必须输入非负整数数量'
      return
    }
    if (createForm.processing_method === 'MODEL' && !uploadFile.value) {
      dialogError.value = '真实模型推理必须选择授权图片或视频抽帧，不能使用预置数量替代'
      return
    }
    if (createForm.processing_method === 'MODEL' && createForm.input_kind === 'RECORDED_VIDEO') {
      dialogError.value = '本地图像特征检测需要静态图片，请从视频提取一帧后上传'
      return
    }
    if (uploadFile.value && !createForm.authorization_confirmed) {
      dialogError.value = '请确认上传素材已获授权并符合最小化、脱敏要求'
      return
    }
    if (uploadFile.value && uploadLimit.value !== null && uploadFile.value.size > uploadLimit.value) {
      dialogError.value = `文件超过服务器 ${Number((uploadLimit.value / 1048576).toFixed(2))} MiB 上传上限。`
      return
    }
  }
  if (dialog.value === 'calibrate' && (!Number.isInteger(calibrateForm.corrected_count) || calibrateForm.corrected_count < 0 || !calibrateForm.reason.trim())) {
    dialogError.value = '请输入非负整数修正值和校准原因'
    return
  }
  busy.value = true
  try {
    if (dialog.value === 'create') {
      const file = uploadFile.value
      if (file) {
        const saved = await api.uploadObservation({
          site_id: createForm.site_id,
          processing_method: createForm.processing_method,
          source_label: createForm.source_label,
          input_kind: createForm.input_kind === 'RECORDED_VIDEO' ? 'RECORDED_VIDEO' : 'IMAGE',
          filename: file.name,
          content_type: file.type || (createForm.input_kind === 'RECORDED_VIDEO' ? 'video/mp4' : 'image/jpeg'),
          content_base64: await fileAsBase64(file),
          count: createForm.quality === 'VALID' ? createForm.count : null,
          quality_status: createForm.quality,
          authorization_confirmed: createForm.authorization_confirmed,
          metadata: { note: createForm.note.trim() },
        })
        if (saved.observation) queuedReview = saved.observation
      } else {
        await api.createObservation({
          site_id: createForm.site_id,
          count: createForm.quality === 'VALID' ? createForm.count : null,
          processing_method: createForm.processing_method,
          source_label: createForm.source_label,
          input_kind: createForm.input_kind,
          quality_status: createForm.quality,
          confidence: createForm.confidence,
          metadata: { note: createForm.note.trim() },
        })
      }
    }
    if (dialog.value === 'calibrate' && selected.value) await api.calibrateObservation(selected.value.id, { calibrated_count: calibrateForm.corrected_count, reason: calibrateForm.reason.trim() })
    dialog.value = null
    await load()
    ElMessage.success('后端已保存；已重新读取运行数据')
  } catch (reason) {
    dialogError.value = errorText(reason)
  } finally {
    busy.value = false
  }
}

function openDetail(observation: Observation) {
  selected.value = observation
  detailOpen.value = true
}

function onObservationDialogClosed() {
  if (queuedReview) openDetail(observations.value.find((item) => item.id === queuedReview?.id) || queuedReview)
  queuedReview = null
}

watch(sites, (items) => {
  if (!createForm.site_id && items.length) createForm.site_id = String(siteId(items[0]))
}, { immediate: true })

onMounted(load)
</script>

<template>
  <div class="page vision-page">
    <PageHeader eyebrow="站点观测" title="视觉复核" description="原始观测只追加、不覆盖；AI 计数校准与业务库存校准分入口、分原因码，任何单次观测都不直接改写运营库存。">
      <template #actions><button class="btn" :disabled="loading" @click="load"><RefreshCw />刷新观测</button><RouterLink v-if="auth.role === 'DISP'" class="btn" to="/inventory-settings"><SlidersHorizontal />业务库存校准</RouterLink><button v-if="['DISP', 'AI'].includes(auth.role)" class="btn btn-primary" @click="openCreate"><Plus />上传或创建观测</button></template>
    </PageHeader>
    <PageMetrics v-if="!loading && !error" label="视觉复核概况" :items="observationMetrics" />
    <div class="method-strip"><button type="button" v-for="item in methodCounts" :aria-pressed="methodFilter === item.method" :key="item.method" :class="{ active: methodFilter === item.method }" @click="methodFilter = methodFilter === item.method ? 'ALL' : item.method"><span>{{ displayLabel(item.method) }}</span><strong>{{ item.count.toString().padStart(2, '0') }}</strong><small>{{ item.method === 'MODEL' ? '当次真实模型推理' : '非当次 AI 推理' }}</small></button><div class="method-boundary"><ShieldAlert /><p><strong>来源与处理方式</strong><br />分别记录数据来自哪里，以及使用了何种计数方式。</p></div></div>
    <p v-if="siteLoadError" role="status" class="warning-banner">站点详情暂不可用。{{ siteLoadError }}</p>
    <section class="panel observations-panel">
      <div class="panel-header observation-controls"><div class="panel-title"><ScanLine />观测记录 <span class="panel-subtitle">{{ filtered.length }} / {{ observations.length }}</span></div><div class="observation-filters"><el-select v-model="methodFilter"><el-option label="全部处理方式" value="ALL" /><el-option v-for="method in ['MODEL', 'MANUAL', 'SIMULATED', 'REPLAY']" :key="method" :label="displayLabel(method)" :value="method" /></el-select><el-select v-model="sourceFilter"><el-option label="全部来源" value="ALL" /><el-option label="REAL" value="REAL" /><el-option label="仿真" value="SIMULATED" /><el-option label="回放" value="REPLAY" /></el-select></div></div>
      <DataState :loading="loading" :error="error" :empty="!filtered.length" empty-title="没有匹配的观测" empty-text="请调整筛选条件，或由 AI 角色创建人工 / 模拟观测。" @retry="load">
        <div class="observation-table-wrap"><table><thead><tr><th>观测 / 站点</th><th>原始值</th><th>修正值</th><th>处理方式</th><th>来源</th><th>质量 / 置信度</th><th>观测时间</th><th>操作</th></tr></thead><tbody><tr v-for="observation in filtered" :key="String(observation.id)"><td><button class="observation-name" @click="openDetail(observation)"><strong>观测编号 {{ shortReference(observation.id) }}</strong><small>{{ siteName(sites.find((site) => String(siteId(site)) === String(observation.site_id)) || { id: observation.site_id || '' }) }}</small></button></td><td class="count-cell">{{ rawCount(observation) ?? '未测量' }}<small>辆</small></td><td class="count-cell corrected">{{ correctedCount(observation) ?? '—' }}<small v-if="correctedCount(observation) !== null">辆</small></td><td><StatusBadge :label="observationMethod(observation)" :tone="observationMethod(observation) === 'MODEL' ? 'green' : observationMethod(observation) === 'REPLAY' ? 'violet' : 'cyan'" /><small v-if="observationMethod(observation) !== 'MODEL'" class="not-ai">非当次 AI</small></td><td><SourceTag :source="sourceOf(observation)" compact /></td><td><span class="quality-text">{{ displayLabel(qualityOf(observation)) }}</span><small class="confidence">{{ observation.confidence == null ? '未测量' : `${Number(observation.confidence) * 100}%` }}</small></td><td class="time-cell">{{ formatDate(observation.observed_at || observation.created_at) }}</td><td><div class="row-actions"><button class="icon-btn" aria-label="查看记录" @click="openDetail(observation)"><Eye /></button><button v-if="auth.role === 'AI'" class="btn btn-sm" @click="openCalibrate(observation)"><FilePenLine />AI 校准</button></div></td></tr></tbody></table></div>
      </DataState>
    </section>
    <div class="vision-bottom-grid"><div class="info-banner"><ScanLine /><span><strong>AI 计数校准</strong> 保存原值、修正值、原因和关联观测，不直接改变运营库存。</span></div><div class="warning-banner"><Wrench /><span><strong>业务库存校准</strong> 依据现场盘点或获授权业务事实独立更正；仅向授权业务角色开放入口。</span></div></div>

    <el-drawer v-model="detailOpen" title="原始观测档案" :size="drawerSize" @closed="onDetailClosed"><template v-if="selected"><div class="observation-detail-head"><div><span class="section-label">观测编号 {{ shortReference(selected.id) }}</span><h2>{{ rawCount(selected) ?? '未测量' }} <small>辆 · 原始值</small></h2></div><SourceTag :source="sourceOf(selected)" /></div><RouterLink v-if="selected.site_id" class="timeline-return-link" :to="{ path: '/dashboard', query: { site: String(selected.site_id) } }">查看站点时间线</RouterLink><div v-if="observationMethod(selected) !== 'MODEL'" class="warning-banner"><AlertCircle /><span>该记录为 {{ displayLabel(observationMethod(selected)) }}，属于非当次 AI 推理，不包含伪造模型版本或推理耗时。</span></div><div class="data-grid observation-detail-grid"><div class="data-cell"><div class="data-label">修正值</div><div class="data-value">{{ correctedCount(selected) ?? '未校准' }}</div></div><div class="data-cell"><div class="data-label">站点运营库存</div><div class="data-value">{{ inventoryOf(selectedSite) ?? '未测量' }}</div></div><div class="data-cell"><div class="data-label">AI 站点观测</div><div class="data-value">{{ aiCountOf(selectedSite) ?? '未测量' }}</div></div><div class="data-cell"><div class="data-label">质量状态</div><div class="data-value">{{ displayLabel(qualityOf(selected)) }}</div></div></div><figure v-if="selectedMedia.available" class="review-media"><div v-if="!mediaError" class="review-image"><img :src="api.observationImageUrl(selected.id)" alt="观测原图" @error="mediaError = true" /><svg v-if="showDetectionBoxes && selectedMedia.width && selectedMedia.height" :viewBox="`0 0 ${selectedMedia.width} ${selectedMedia.height}`" aria-hidden="true"><rect v-for="(box, index) in selectedMedia.boxes" :key="index" :x="box[0]" :y="box[1]" :width="Math.max(0, box[2] - box[0])" :height="Math.max(0, box[3] - box[1])" /></svg></div><p v-else role="status">授权图片暂不可读取。</p><figcaption v-if="!mediaError && selectedMedia.boxes.length"><button class="btn btn-sm" type="button" :aria-pressed="showDetectionBoxes" @click="showDetectionBoxes = !showDetectionBoxes">{{ showDetectionBoxes ? '查看原图' : '显示检测框' }}</button><span>{{ selectedMedia.boxes.length }} 个检测框</span></figcaption></figure><AiAdvicePanel v-if="detailOpen" scope="observation" :item-id="String(selected.id)" title="AI 观测复核" /><div class="detail-blocks"><JsonBlock title="原始标注" :value="selectedMedia.boxes" /><JsonBlock title="校准追加记录" :value="firstValue(selected, ['calibrations', 'calibration_history']) || []" /><JsonBlock title="完整观测快照" :value="selected" /></div><button v-if="auth.role === 'AI'" class="btn btn-primary detail-calibrate" @click="calibrateAfterDetail(selected)"><FilePenLine />追加 AI 计数校准</button></template></el-drawer>

    <el-dialog :model-value="Boolean(dialog)" :title="dialog === 'create' ? '上传或创建观测' : '追加 AI 计数校准'" width="520px" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="dialog = null" @closed="onObservationDialogClosed">
      <div v-if="dialogError" class="error-banner dialog-error"><AlertCircle /><span>{{ dialogError }}</span></div>
      <el-form label-position="top" @submit.prevent="submit">
        <template v-if="dialog === 'create'"><p class="dialog-note">默认使用本地图像特征检测器。选择「人工计数」可录入已核实的数量。</p><el-form-item label="授权图片或录制视频（MODEL 仅接受图片/抽帧）"><input type="file" aria-label="选择观测图片" :accept="createForm.processing_method === 'MODEL' ? '.jpg,.jpeg,.png' : '.jpg,.jpeg,.png,.mp4,.mov'" @change="selectUploadFile" /><small class="upload-file-name">{{ uploadFile ? uploadFile.name : '未选择文件时仅创建元数据观测' }}</small></el-form-item><el-form-item v-if="uploadFile"><label class="review-confirm"><input v-model="createForm.authorization_confirmed" type="checkbox" />确认素材已获授权，且符合最小化、脱敏和隐私禁区要求</label></el-form-item><el-form-item label="站点" required><el-select v-model="createForm.site_id"><el-option v-for="site in sites" :key="String(siteId(site))" :label="siteName(site)" :value="String(siteId(site))" /></el-select></el-form-item><div class="form-two"><el-form-item label="处理方式" required><el-select v-model="createForm.processing_method"><el-option label="仿真生成" value="SIMULATED" /><el-option label="人工计数" value="MANUAL" /><el-option label="本地模型识别" value="MODEL" /></el-select></el-form-item><el-form-item label="来源标签" required><el-select v-model="createForm.source_label"><el-option label="仿真" value="SIMULATED" /><el-option label="授权真实" value="REAL" /></el-select></el-form-item></div><div v-if="createForm.processing_method !== 'MODEL'" class="form-two"><el-form-item label="可见单车数量（辆）" required><el-input-number v-model="createForm.count" :min="0" :step="1" step-strictly /></el-form-item><el-form-item label="置信度（人工可填复核置信度）"><el-input-number v-model="createForm.confidence" :min="0" :max="1" :step="0.05" /></el-form-item></div><el-form-item v-if="createForm.processing_method !== 'MODEL'" label="质量状态"><el-select v-model="createForm.quality"><el-option label="有效" value="VALID" /><el-option label="模糊" value="BLURRY" /><el-option label="遮挡" value="OCCLUDED" /><el-option label="低置信度" value="LOW_CONFIDENCE" /><el-option label="已过时" value="STALE" /></el-select></el-form-item><el-form-item label="复核说明"><el-input v-model="createForm.note" type="textarea" :rows="3" placeholder="记录输入材料、授权范围与复核限制" /></el-form-item></template>
        <template v-if="dialog === 'calibrate' && selected"><div class="calibration-diff"><div><span>原始值（保持不变）</span><strong>{{ rawCount(selected) ?? '未测量' }}</strong></div><span>→</span><div><span>追加修正值</span><strong>{{ calibrateForm.corrected_count }}</strong></div></div><el-form-item label="修正数量（辆）" required><el-input-number v-model="calibrateForm.corrected_count" :min="0" :step="1" step-strictly /></el-form-item><el-form-item label="校准原因" required><el-input v-model="calibrateForm.reason" type="textarea" :rows="3" placeholder="说明遮挡、重复计数、边界目标等复核依据" /></el-form-item><div class="info-banner"><Check /><span>提交只追加 AI 计数校准记录，不自动更新站点运营库存。</span></div></template>
      </el-form>
      <template #footer><button class="btn" :disabled="busy" @click="dialog = null">取消</button><button class="btn btn-primary" :disabled="busy" @click="submit"><Check />{{ busy ? '等待后端响应…' : '提交记录' }}</button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.review-media { margin: 12px 0; padding: 8px; border: 1px solid var(--line); border-radius: var(--radius-sm); }
.review-image { position: relative; }
.review-image img { width: 100%; height: auto; display: block; border-radius: var(--radius-xs); }
.review-image svg { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.review-image rect { fill: none; stroke: #47ddb0; stroke-width: 1.5px; vector-effect: non-scaling-stroke; }
.review-media figcaption { display: flex; align-items: center; gap: 8px; padding-top: 8px; color: var(--text-soft); }
.review-confirm { display: flex; align-items: flex-start; gap: 8px; }
.review-confirm input { flex-shrink: 0; margin-top: 8px; }
.timeline-return-link { display: inline-block; margin-bottom: 8px; color: var(--accent); text-decoration: underline; }
.method-strip { display: grid; grid-template-columns: repeat(4, minmax(110px, .7fr)) minmax(260px, 1.5fr); gap: 9px; margin-bottom: 16px; }
.method-strip > button { padding: 12px 13px; text-align: start; color: var(--cyan); cursor: pointer; background: var(--surface); border: 1px solid var(--instrument-line); border-radius: var(--radius-xs); }
.method-strip > button.active { background: var(--accent-dim); border-color: var(--accent-line); }
.method-strip span { color: var(--text-soft); font-family: var(--mono); font-size: 11px; }
.method-strip strong { float: right; font-family: var(--mono); font-size: 17px; font-weight: 450; }
.method-strip small { display: block; margin-top: 8px; color: var(--muted); font-size: 11px; }
.method-boundary { display: flex; align-items: center; gap: 10px; padding: 12px 15px; background: rgba(238,183,93,.035); border: 1px solid rgba(238,183,93,.13); border-radius: 7px; }
.method-boundary svg { flex-shrink: 0; width: 18px; color: var(--amber); }
.method-boundary p { color: var(--muted); font-size: 9px; line-height: 1.6; }
.method-boundary strong { float: none; color: var(--amber); font-family: inherit; font-size: 10px; }
.observation-controls { flex-wrap: wrap; }
.observation-filters { display: flex; gap: 8px; }
.observation-filters .el-select { width: 145px; }
.observation-table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; white-space: nowrap; }
th { padding: 10px 13px; color: var(--muted); font-size: 8px; font-weight: 500; text-align: left; background: var(--surface-soft); border-bottom: 1px solid var(--line); }
td { padding: 12px 13px; font-size: 10px; border-bottom: 1px solid var(--line); }
.observation-name { padding: 0; text-align: left; cursor: pointer; background: transparent; border: 0; }
.observation-name strong, .observation-name small { display: block; }
.observation-name strong { color: var(--text); font-family: var(--mono); font-size: 10px; font-weight: 500; }
.observation-name small { margin-top: 4px; color: var(--muted); font-size: 9px; }
.count-cell { color: var(--text); font-family: var(--mono); font-size: 17px; }
.count-cell.corrected { color: var(--accent); }
.count-cell small, .not-ai, .confidence { display: block; margin-top: 3px; color: var(--muted); font-family: inherit; font-size: 8px; }
.not-ai { color: var(--amber); }
.quality-text { display: block; font-family: var(--mono); font-size: 9px; }
.time-cell { max-width: 180px; color: var(--muted); font-family: var(--mono); font-size: 8px; white-space: normal; }
.row-actions { display: flex; gap: 6px; }
.vision-bottom-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 14px; }
.observation-detail-head { display: flex; align-items: flex-start; justify-content: space-between; margin-bottom: 16px; }
.observation-detail-head h2 { margin-top: 10px; font-family: var(--mono); font-size: 34px; font-weight: 450; }
.observation-detail-head h2 small { color: var(--muted); font-family: inherit; font-size: 10px; }
.observation-detail-grid { grid-template-columns: repeat(2, 1fr); margin-top: 16px; }
.detail-blocks { display: grid; gap: 9px; margin-top: 18px; }
.detail-calibrate { width: 100%; margin-top: 18px; }
.dialog-error, .dialog-note { margin-bottom: 15px; }
.upload-file-name { display: block; margin-top: 7px; color: var(--muted); font-size: 9px; }
.form-two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.form-two :deep(.el-input-number) { width: 100%; }
.calibration-diff { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 15px; margin-bottom: 18px; padding: 15px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 6px; }
.calibration-diff > div:last-child { text-align: right; }
.calibration-diff span { color: var(--muted); font-size: 9px; }
.calibration-diff strong { display: block; margin-top: 6px; font-family: var(--mono); font-size: 25px; font-weight: 450; }
.inventory-before { margin-bottom: 16px; padding: 12px; background: var(--surface-soft); border-left: 2px solid var(--accent); }
.inventory-before span { color: var(--muted); font-size: 9px; }
.inventory-before strong { float: right; font-family: var(--mono); font-size: 18px; font-weight: 450; }
.inventory-before small { color: var(--muted); font-size: 9px; }
@media (max-width: 1100px) { .method-strip { grid-template-columns: repeat(4, 1fr); } .method-boundary { grid-column: 1 / -1; } }
@media (max-width: 650px) { .method-strip { grid-template-columns: repeat(2, 1fr); } .method-boundary { grid-column: 1 / -1; } .observation-filters { width: 100%; } .observation-filters .el-select { flex: 1; width: auto; } .vision-bottom-grid { grid-template-columns: 1fr; } .form-two { grid-template-columns: 1fr; gap: 0; } :deep(.el-drawer) { width: 100% !important; } }
</style>
