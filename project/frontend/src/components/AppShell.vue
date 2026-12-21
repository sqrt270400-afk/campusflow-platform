<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Activity,
  BarChart3,
  BrainCircuit,
  ClipboardCheck,
  FlaskConical,
  Gauge,
  GitPullRequestArrow,
  LayoutDashboard,
  LogOut,
  Menu,
  ScanLine,
  ShieldCheck,
  Wifi,
  WifiOff,
  X,
} from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'
import { useDemoStore } from '@/stores/demo'
import { displayLabel, roleNames } from '@/utils/domain'
import type { Role } from '@/types'

const auth = useAuthStore()
const demo = useDemoStore()
const hoverMedia = window.matchMedia('(hover: hover) and (pointer: fine)')
const canHover = ref(hoverMedia.matches)
const menuTrigger = ref<HTMLButtonElement>()
const closeTrigger = ref<HTMLButtonElement>()
const route = useRoute()
const router = useRouter()
const isDashboard = computed(() => route.name === 'dashboard')
const hoverOpen = ref(false)
const manualOpen = ref(false)
const navigationOpen = computed(() => hoverOpen.value || manualOpen.value)
const modalNavigation = computed(() => manualOpen.value && !canHover.value)
const now = ref(new Date())
const online = ref(navigator.onLine)
let clock: number | undefined
let closeTimer: number | undefined

const navigation: Array<{ path: string; label: string; caption: string; icon: typeof LayoutDashboard; roles: Role[] }> = [
  { path: '/dashboard', label: '全校调度大屏', caption: 'CAMPUS OVERVIEW', icon: LayoutDashboard, roles: ['ADM', 'DISP', 'AI', 'OPS', 'ACC', 'RO'] },
  { path: '/dispatch', label: '调度建议与工单', caption: 'DISPATCH CONTROL', icon: GitPullRequestArrow, roles: ['DISP', 'ACC', 'RO'] },
  { path: '/ai-hub', label: '智能决策中枢', caption: 'DECISION ENGINE', icon: BrainCircuit, roles: ['ADM', 'DISP', 'AI', 'ACC', 'OPS'] },
  { path: '/forecasts', label: '潮汐预测', caption: 'TIDAL FORECAST', icon: BarChart3, roles: ['AI', 'DISP', 'RO'] },
  { path: '/vision', label: '视觉复核', caption: 'VISION REVIEW', icon: ScanLine, roles: ['AI', 'DISP', 'ACC'] },
  { path: '/inventory-settings', label: '库存与参数', caption: 'INVENTORY SETTINGS', icon: Gauge, roles: ['ADM', 'DISP'] },
  { path: '/simulation', label: '仿真与回放', caption: 'SIMULATION LAB', icon: FlaskConical, roles: ['AI', 'DISP', 'ADM', 'RO'] },
  { path: '/operations', label: '报表与运行', caption: 'SYSTEM OPERATIONS', icon: Gauge, roles: ['DISP', 'AI', 'OPS', 'ADM', 'ACC'] },
  { path: '/my-workorders', label: '我的工单', caption: 'FIELD OPERATIONS', icon: ClipboardCheck, roles: ['OPS'] },
]

const navigationGroups = computed(() => [
  { label: '运营工作台', paths: ['/dashboard', '/dispatch', '/my-workorders', '/inventory-settings'] },
  { label: '分析与复核', paths: ['/ai-hub', '/forecasts', '/vision', '/simulation', '/operations'] },
].map((group) => ({
  label: group.label,
  items: group.paths.flatMap((path) => navigation.filter((item) => item.path === path && auth.hasRole(item.roles))),
})).filter((group) => group.items.length))
const timeText = computed(() => new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
}).format(now.value))
const dateText = computed(() => new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  month: '2-digit',
  day: '2-digit',
  weekday: 'short',
}).format(now.value))

async function logout() {
  await auth.logout(true)
  await router.replace('/login')
}

async function handleUnauthorized() {
  if (route.path !== '/login') {
    await auth.logout(false)
    await router.replace('/login')
  }
}

function updateNetwork() {
  online.value = navigator.onLine
}

function updateHover() {
  canHover.value = hoverMedia.matches
  hoverOpen.value = false
}

function revealMenu(event: PointerEvent) {
  if (!canHover.value || event.pointerType !== 'mouse') return
  window.clearTimeout(closeTimer)
  hoverOpen.value = true
}

function leaveMenu(event: PointerEvent) {
  if (!canHover.value || event.pointerType !== 'mouse') return
  window.clearTimeout(closeTimer)
  closeTimer = window.setTimeout(() => { hoverOpen.value = false }, 120)
}

function openMenu(event: MouseEvent) {
  if (canHover.value && event.detail > 0 && hoverOpen.value) return
  manualOpen.value = true
  void nextTick(() => closeTrigger.value?.focus())
}

function closeMenu() {
  const restoreFocus = manualOpen.value || !!closeTrigger.value?.closest('aside')?.contains(document.activeElement)
  window.clearTimeout(closeTimer)
  hoverOpen.value = false
  manualOpen.value = false
  if (restoreFocus) void nextTick(() => menuTrigger.value?.focus({ preventScroll: true }))
}

function handleSidebarFocusOut(event: FocusEvent) {
  if (modalNavigation.value || !manualOpen.value) return
  const sidebar = event.currentTarget as HTMLElement
  if (!sidebar.contains(event.relatedTarget as Node | null)) {
    manualOpen.value = false
    hoverOpen.value = false
  }
}

function navigateMenu(path: string) {
  closeMenu()
  if (isDashboard.value && path === route.path) window.scrollTo(0, 0)
}

function syncClock() {
  if (clock) window.clearInterval(clock)
  clock = undefined
  if (document.hidden) return
  now.value = new Date()
  clock = window.setInterval(() => { now.value = new Date() }, 1000)
}

watch(() => auth.user?.id, () => demo.clear(), { flush: 'sync' })

onMounted(() => {
  syncClock()
  hoverMedia.addEventListener('change', updateHover)
  document.addEventListener('visibilitychange', syncClock)
  window.addEventListener('online', updateNetwork)
  window.addEventListener('offline', updateNetwork)
  window.addEventListener('campusflow:unauthorized', handleUnauthorized)
})

onBeforeUnmount(() => {
  if (clock) window.clearInterval(clock)
  window.clearTimeout(closeTimer)
  hoverMedia.removeEventListener('change', updateHover)
  document.removeEventListener('visibilitychange', syncClock)
  window.removeEventListener('online', updateNetwork)
  window.removeEventListener('offline', updateNetwork)
  window.removeEventListener('campusflow:unauthorized', handleUnauthorized)
})
</script>

<template>
  <div class="app-shell" :class="{ 'dashboard-shell': isDashboard }" @keydown.esc="closeMenu">
    <div class="nav-edge" aria-hidden="true" @pointermove="revealMenu" @pointerleave="leaveMenu" />
    <button ref="menuTrigger" class="menu-trigger" type="button" title="打开导航" aria-label="打开导航" aria-controls="campus-navigation" :aria-expanded="navigationOpen" :inert="modalNavigation" @pointermove="revealMenu" @pointerleave="leaveMenu" @click="openMenu"><Menu aria-hidden="true" /></button>
    <Transition name="scrim"><div v-if="modalNavigation" class="sidebar-scrim" aria-hidden="true" @click="closeMenu" /></Transition>
    <aside id="campus-navigation" class="sidebar" :class="{ open: navigationOpen }" :inert="!navigationOpen" @pointerenter="revealMenu" @pointerleave="leaveMenu" @focusout="handleSidebarFocusOut">
      <div class="brand">
        <div class="brand-symbol" aria-hidden="true">
          <svg viewBox="0 0 36 36"><path d="M7 24V12l11-6 11 6v12l-11 6z" /><path d="M12 15h12M12 20h8" /></svg>
        </div>
        <div>
          <strong>CampusFlow V1.0</strong>
          <span>校园潮汐预测与智能调度平台</span>
        </div>
        <button ref="closeTrigger" class="mobile-close" type="button" aria-label="关闭导航" @click="closeMenu"><X aria-hidden="true" /></button>
      </div>

      <div class="environment-block">
        <div class="environment-orbit"><Activity /></div>
        <div>
          <span>{{ displayLabel(auth.environment) }}</span>
          <strong>本地安全运行域</strong>
        </div>
        <i />
      </div>

      <nav class="navigation" aria-label="主导航">
        <div v-for="group in navigationGroups" :key="group.label" class="nav-group">
        <div class="nav-section-label">{{ group.label }}</div>
        <router-link
          v-for="item in group.items"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :class="{ active: route.path === item.path }"
          @click="navigateMenu(item.path)"
        >
          <component :is="item.icon" aria-hidden="true" />
          <span><strong>{{ item.label }}</strong></span>
          <i />
        </router-link>
        </div>
      </nav>

      <div class="sidebar-bottom">
        <div class="isolation-note"><ShieldCheck /><span>校园智能调度工作台<br /><small>闭环工单 · 分权协同管控</small></span></div>
      </div>
    </aside>

    <div class="shell-main" :inert="modalNavigation">
      <header class="topbar">
        <div class="topbar-left">
          <div class="breadcrumb"><span>CampusFlow V1.0</span><i>/</i><strong>{{ isDashboard ? '校园潮汐预测与智能调度平台' : route.meta.title }}</strong></div>
        </div>
        <div class="topbar-right">
          <span class="runtime-label">{{ displayLabel(auth.environment) }}</span>
          <div class="network-state" :class="{ offline: !online }">
            <WifiOff v-if="!online" /><Wifi v-else />
            <span>{{ online ? '浏览器链路在线' : '浏览器网络离线' }}</span>
          </div>
          <div class="topbar-clock"><strong>{{ timeText }}</strong><span>{{ dateText }} · 北京时间</span></div>
          <div class="role-chip">
            <div class="role-avatar">{{ (roleNames[auth.role] || '用户').slice(0, 1) }}</div>
            <div><strong>{{ auth.displayName }}</strong><span>{{ roleNames[auth.role] || '未知角色' }}</span></div>
          </div>
          <button class="logout-btn" title="退出登录" aria-label="退出登录" @click="logout"><LogOut /></button>
        </div>
      </header>
      <main class="shell-content">
        <router-view v-slot="{ Component }">
          <transition name="page" appear>
            <component :is="Component" :key="route.path" />
          </transition>
        </router-view>
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell { min-height: 100vh; --shell-bar-height: 64px; --nav-inset: 12px; --nav-button-size: 40px; }
.sidebar { position: fixed; z-index: 40; inset: 0 auto 0 0; display: flex; flex-direction: column; width: min(254px, 85vw); background: #0a1927f5; border-right: 1px solid var(--instrument-line); transform: translateX(-100%); transition: transform var(--motion-base) var(--ease-out); }
.sidebar.open { transform: translateX(0); box-shadow: 12px 0 35px rgba(2, 7, 14, .27); }
.brand { display: flex; flex-shrink: 0; align-items: center; gap: 11px; height: 72px; padding: 0 16px; border-bottom: 1px solid var(--line); background: var(--scan-texture), var(--instrument-header); }
.brand-symbol { display: grid; flex-shrink: 0; width: 34px; height: 34px; place-items: center; background: var(--accent-dim); border: 1px solid rgba(71, 221, 176, 0.22); border-radius: var(--radius-md); box-shadow: inset 0 1px rgba(255, 255, 255, 0.025); }
.brand-symbol svg { width: 27px; fill: none; stroke: var(--accent); stroke-width: 1.5; }
.brand strong { display: block; font-size: 16px; font-weight: 630; letter-spacing: -0.04em; }
.brand span { display: block; margin-top: 3px; color: var(--muted); font-size: 10px; }
.mobile-close { display: grid; flex: none; width: 40px; height: 40px; margin-left: auto; padding: 0; place-items: center; color: var(--text-soft); background: transparent; border: 0; border-radius: var(--radius-sm); cursor: pointer; }
.mobile-close:hover { color: var(--text); background: var(--surface-raised); }
.mobile-close svg { width: 16px; height: 16px; }
.environment-block { display: flex; align-items: center; gap: 9px; margin: 18px 14px 10px; padding: 11px; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-sm); }
.environment-orbit { display: grid; width: 28px; height: 28px; place-items: center; color: var(--accent); border: 1px solid rgba(71, 221, 176, 0.2); border-radius: 50%; }
.environment-orbit svg { width: 13px; }
.environment-block span { display: block; color: var(--text-soft); font-size: 10px; }
.environment-block strong { display: block; margin-top: 3px; font-size: 11px; font-weight: 500; }
.environment-block > i { width: 5px; height: 5px; margin-left: auto; background: var(--accent); border-radius: 50%; }
.navigation { flex: 1; padding: 16px 10px; overflow-y: auto; }
.nav-group + .nav-group { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); }
.nav-section-label { padding: 0 10px 7px; color: var(--muted); font-size: 11px; }
.nav-item { position: relative; display: flex; align-items: center; gap: 11px; min-height: 43px; margin-bottom: 3px; padding: 8px 11px; color: var(--text-soft); border: 1px solid transparent; border-radius: var(--radius-sm); transition: transform var(--motion-fast) var(--ease-out); }
.nav-item > svg { flex-shrink: 0; width: 16px; }
.nav-item strong { display: block; font-size: 13px; font-weight: 500; }
.nav-item small { display: block; margin-top: 3px; font-family: var(--mono); font-size: 7px; letter-spacing: 0.09em; opacity: 0.6; }
.nav-item > i { position: absolute; right: 8px; width: 3px; height: 3px; background: currentColor; border-radius: 50%; opacity: 0; }
.nav-item:hover { color: var(--text-soft); background: rgba(98, 189, 230, 0.035); border-color: rgba(157, 177, 195, 0.08); transform: translateX(2px); }
.nav-item.active { color: var(--accent); background: var(--accent-dim); border-color: var(--accent-line); }
.nav-item::before { position: absolute; left: -7px; width: 3px; height: 20px; content: ""; background: var(--accent); border-radius: var(--radius-pill); opacity: 0; transform: scaleY(.35); transition: transform var(--motion-base) var(--ease-out), opacity var(--motion-base) var(--ease-out); }
.nav-item.active::before { opacity: 1; transform: scaleY(1); }
.nav-item.active > i { opacity: 1; }
.sidebar-bottom { padding: 14px; border-top: 1px solid var(--line); }
.isolation-note { display: flex; align-items: center; gap: 9px; padding: 9px; color: var(--text-soft); font-size: 10px; line-height: 1.5; }
.isolation-note svg { width: 15px; color: var(--muted); }
.isolation-note small { color: var(--muted); font-size: 8px; }
.build-label { display: flex; justify-content: space-between; margin-top: 10px; padding: 0 9px; color: #3e4b58; font-family: var(--mono); font-size: 8px; }
.shell-main { min-height: 100dvh; }
.topbar { position: sticky; z-index: 30; top: 0; display: flex; align-items: center; justify-content: space-between; height: var(--shell-bar-height); padding: 0 26px 0 calc(var(--nav-inset) + var(--nav-button-size) + 14px); background: var(--scan-texture), var(--instrument-header); border-bottom: 1px solid var(--instrument-line); }
.topbar-left, .topbar-right, .breadcrumb, .network-state, .role-chip { display: flex; align-items: center; }
.breadcrumb { gap: 9px; font-size: 12px; }
.breadcrumb span { color: var(--muted); font-family: var(--mono); }
.breadcrumb i { color: #3e4b58; font-style: normal; }
.breadcrumb strong { color: var(--cyan); font-weight: 600; }
.topbar-right { gap: 18px; }
.network-state { gap: 6px; color: var(--accent); font-size: 10px; }
.network-state svg { width: 13px; }
.network-state.offline { color: var(--red); }
.topbar-clock { padding-left: 18px; text-align: right; border-left: 1px solid var(--line); }
.topbar-clock strong { display: block; font-family: var(--mono); font-size: 13px; font-weight: 500; letter-spacing: 0.06em; }
.topbar-clock span { display: block; margin-top: 2px; color: var(--muted); font-size: 8px; }
.role-chip { gap: 9px; padding-left: 18px; border-left: 1px solid var(--line); }
.role-avatar { display: grid; width: 29px; height: 29px; place-items: center; color: var(--accent); font-family: var(--mono); font-size: 12px; background: var(--accent-dim); border: 1px solid rgba(71, 221, 176, 0.18); border-radius: var(--radius-sm); }
.role-chip strong { display: block; max-width: 100px; overflow: hidden; font-size: 11px; font-weight: 500; text-overflow: ellipsis; white-space: nowrap; }
.role-chip span { display: block; margin-top: 2px; color: var(--muted); font-size: 8px; }
.logout-btn, .menu-trigger { display: grid; width: 30px; height: 30px; padding: 0; place-items: center; color: var(--muted); cursor: pointer; background: transparent; border: 0; border-radius: var(--radius-sm); transition: color var(--motion-fast) var(--ease-out), background var(--motion-fast) var(--ease-out), transform var(--motion-fast) var(--ease-out); }
.logout-btn:hover, .menu-trigger:hover { color: var(--text); background: var(--surface-raised); transform: translateY(-1px); }
.logout-btn svg, .menu-trigger svg { width: 15px; }
.menu-trigger { position: fixed; z-index: 34; top: var(--nav-inset); left: var(--nav-inset); width: var(--nav-button-size); height: var(--nav-button-size); color: var(--text); background: rgba(11, 25, 38, .74); border: 1px solid var(--line-strong); }
.dashboard-shell { --shell-bar-height: 0px; }
.dashboard-shell .topbar { display: none; }
.dashboard-shell .shell-content { min-height: 100dvh; }
.menu-trigger svg { width: 17px; height: 17px; }
.nav-edge { display: none; }
.shell-content { position: relative; min-height: calc(100svh - var(--shell-bar-height)); overflow-x: clip; background-color: var(--bg); background-image: var(--workspace-grid); background-size: var(--workspace-grid-size); }
.sidebar-scrim { position: fixed; z-index: 35; inset: 0; background: rgba(3, 7, 12, .64); }
.scrim-enter-active, .scrim-leave-active { transition: opacity var(--motion-base) var(--ease-out); }
.scrim-enter-from, .scrim-leave-to { opacity: 0; }
.runtime-label { padding: 3px 7px; color: var(--text-soft); border: 1px solid var(--line-strong); border-radius: var(--radius-xs); font: 11px var(--mono); }
.nav-section-label { color: var(--text-soft); }
.nav-item strong { font-size: 13px; }
@media (max-width: 1200px) { .topbar-right { gap: 12px; } .network-state span { display: none; } }
@media (hover: hover) and (pointer: fine) {
  .nav-edge { position: fixed; z-index: 33; inset: 0 auto 0 0; display: block; width: 8px; }
}
@media (max-width: 900px) {
  .topbar { padding-right: 16px; }
  .topbar-clock { display: none; }
}
@media (max-width: 600px) {
  .app-shell { --shell-bar-height: 58px; --nav-inset: 9px; }
  .topbar { padding-right: 10px; }
  .breadcrumb span, .breadcrumb i, .topbar-right > .source-tag, .role-chip > div:not(.role-avatar) { display: none; }
  .breadcrumb strong { font-size: 12px; }
  .topbar-right { gap: 8px; }
  .role-chip { padding-left: 8px; }
}

</style>
