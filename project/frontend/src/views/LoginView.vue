<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Check, Eye, EyeOff, LockKeyhole, Radio, ShieldCheck, UserRound } from 'lucide-vue-next'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { demoAccounts, errorText, roleNames } from '@/utils/domain'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const loading = ref(false)
const error = ref('')
const showPassword = ref(false)
const selectedRole = ref('DISP')
const form = reactive({ username: 'dispatcher', password: '' })
const currentRole = computed(() => demoAccounts.find((item) => item.role === selectedRole.value))

function fillAccount(role: string) {
  const account = demoAccounts.find((item) => item.role === role)
  if (!account) return
  selectedRole.value = role
  form.username = account.username
  form.password = ''
  error.value = ''
}

async function submit() {
  error.value = ''
  if (!form.username.trim() || !form.password) {
    error.value = '请输入账号和密码'
    return
  }
  loading.value = true
  try {
    await auth.login(form.username.trim(), form.password)
    ElMessage.success(`已进入 ${roleNames[auth.role] || auth.role} 工作域`)
    const candidate = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    const redirect = candidate.startsWith('/') && !candidate.startsWith('//') && !candidate.includes('\\') ? candidate : ''
    await router.replace(redirect || (auth.role === 'OPS' ? '/my-workorders' : '/dashboard'))
  } catch (reason) {
    error.value = errorText(reason)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <section class="login-story">
      <div class="login-brand">
        <div class="login-brand-mark"><svg viewBox="0 0 40 40"><path d="M7 26V13l13-7 13 7v13l-13 7z" /><path d="M13 16h14M13 22h9" /></svg></div>
        <div><strong>CampusFlow V1.0</strong><span>校园潮汐预测与智能调度平台</span></div>
      </div>
      <div class="story-content">
        
        <h1>让校园里的每一次流动，<br /><em>都有迹可循。</em></h1>
        <p>感知站点库存，理解潮汐变化，协调调度与验收。<br />在一个清晰、可信的控制面上，完成校园单车调度闭环。</p>
        <div class="system-chain">
          <div><span>01</span><strong>感知</strong></div><i />
          <div><span>02</span><strong>预测</strong></div><i />
          <div><span>03</span><strong>调度</strong></div><i />
          <div><span>04</span><strong>验收</strong></div>
        </div>
      </div>
      <div class="story-map" aria-hidden="true">
        <svg viewBox="0 0 650 350"><path d="M-20 245C130 190 201 257 315 186S481 62 680 120M99-20c48 128 23 238 84 390M385-20c-45 125-21 251 37 390M-20 311c184-63 339-14 452-35s156-56 236-42" /><path class="route" d="M-20 245C130 190 201 257 315 186S481 62 680 120" /><g v-for="point in [[106,218],[244,218],[355,155],[489,96],[585,93],[412,298]]" :key="point.join()"><circle :cx="point[0]" :cy="point[1]" r="12" /><circle :cx="point[0]" :cy="point[1]" r="3" /></g></svg>
      </div>
      <footer class="story-footer"><span><Radio /> 等待身份验证</span><span>标准运行环境 V1.0</span></footer>
    </section>

    <main class="login-workspace">
      <div class="login-box">
        <div class="login-security"><ShieldCheck /> 本地安全运行域 · 角色权限分级管控</div>
        <div class="login-heading"><h2>校园潮汐预测与智能调度平台</h2><p>基于角色的会话身份认证，权限边界与数据口径由服务端统一执行。</p></div>
        <form @submit.prevent="submit">
          <label class="field-label" for="username">登录账号</label>
          <div class="login-input"><UserRound /><input id="username" v-model="form.username" autocomplete="username" placeholder="请输入账号" @input="error = ''" /></div>
          <label class="field-label" for="password">访问密码</label>
          <div class="login-input"><LockKeyhole /><input id="password" v-model="form.password" :type="showPassword ? 'text' : 'password'" autocomplete="current-password" placeholder="请输入密码" @input="error = ''" /><button type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword"><EyeOff v-if="showPassword" /><Eye v-else /></button></div>
          <div v-if="error" class="login-error" role="alert">{{ error }}</div>
          <button class="login-submit" type="submit" :disabled="loading"><span>{{ loading ? '正在验证身份…' : '验证身份并进入' }}</span><ArrowRight :class="{ loading }" /></button>
        </form>
        <div class="demo-heading"><span>快捷切换 · 六类业务角色</span><i /></div>
        <div class="demo-grid">
          <button v-for="account in demoAccounts" :key="account.role" type="button" :class="{ active: selectedRole === account.role }" @click="fillAccount(account.role)">
            <span class="demo-role">{{ account.role }}<Check v-if="selectedRole === account.role" /></span><strong>{{ roleNames[account.role] }}</strong><small>{{ account.scope }}</small>
          </button>
        </div>
        <p class="credential-note">当前账号：{{ currentRole?.username }}。快捷选择仅填充账号，密码须由环境管理员提供并手动输入，不在前端保存。</p>
        <div class="login-boundary"><span>不接入校园 SSO</span><span>不连接真实 OA</span><span>不调用车辆控制</span></div>
      </div>
      <footer class="workspace-footer">校园潮汐预测与智能调度平台 V1.0</footer>
    </main>
  </div>
</template>

<style scoped>
.login-page { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(480px, .8fr); min-height: 100dvh; background-color: var(--bg-deep); background-image: var(--workspace-grid); background-size: var(--workspace-grid-size); }
.login-story { position: relative; display: flex; flex-direction: column; min-height: 100vh; padding: 36px 48px 24px; overflow: hidden; border-right: 1px solid var(--line); }
.login-story::before { position: absolute; inset: 0; content: ""; pointer-events: none; background: radial-gradient(circle at 65% 48%, rgba(71,221,176,.055), transparent 34%); }
.login-brand { position: relative; z-index: 2; display: flex; align-items: center; gap: 13px; }
.login-brand-mark { display: grid; width: 42px; height: 42px; place-items: center; background: var(--accent-dim); border: 1px solid rgba(71,221,176,.2); border-radius: 9px; }
.login-brand-mark svg { width: 32px; fill: none; stroke: var(--accent); stroke-width: 1.4; }
.login-brand strong { display: block; font-size: 21px; font-weight: 630; letter-spacing: -.05em; }
.login-brand span { display: block; margin-top: 4px; color: var(--muted); font-family: var(--mono); font-size: 8px; letter-spacing: .15em; }
.story-content { position: relative; z-index: 2; margin: auto 0; padding: 70px 0 160px; }
.story-index { display: flex; align-items: center; gap: 12px; color: var(--accent); font-family: var(--mono); font-size: 9px; letter-spacing: .14em; }
.story-index span { font-size: 11px; }
.story-index i { width: 32px; height: 1px; background: rgba(71,221,176,.4); }
.story-content h1 { margin-top: 26px; font-size: clamp(38px, 4.2vw, 64px); font-weight: 430; line-height: 1.25; letter-spacing: -.065em; }
.story-content h1 em { color: var(--accent); font-style: normal; }
.story-content > p { margin-top: 25px; color: #8695a3; font-size: 13px; line-height: 2; }
.system-chain { display: flex; align-items: center; width: min(540px, 100%); margin-top: 46px; }
.system-chain > div { position: relative; display: grid; grid-template-columns: auto auto; column-gap: 7px; }
.system-chain span { grid-row: 1 / 3; color: #344653; font-family: var(--mono); font-size: 10px; }
.system-chain strong { font-size: 12px; font-weight: 500; }
.system-chain small { margin-top: 3px; color: #4c5c69; font-family: var(--mono); font-size: 7px; letter-spacing: .08em; }
.system-chain > i { flex: 1; min-width: 15px; height: 1px; margin: 0 14px; background: var(--line-strong); }
.story-map { position: absolute; right: -80px; bottom: 15px; left: -40px; opacity: .6; pointer-events: none; }
.story-map svg { width: 100%; }
.story-map path { fill: none; stroke: #79d6f453; stroke-width: 1; }
.story-map path.route { stroke: #79d6f49e; stroke-dasharray: 5 8; }
.story-map circle { fill: none; stroke: #79d6f468; }
.story-map circle + circle { fill: #79d6f4b0; stroke: none; }
.story-footer { position: relative; z-index: 2; display: flex; justify-content: space-between; color: #465662; font-family: var(--mono); font-size: 8px; letter-spacing: .08em; }
.story-footer span { display: flex; align-items: center; gap: 7px; }
.story-footer svg { width: 11px; color: var(--accent); }
.login-workspace { display: flex; flex-direction: column; justify-content: center; min-height: 100dvh; padding: 36px clamp(32px, 5vw, 80px) 20px; background: #0a1827cc; }
.login-box { position: relative; width: 100%; max-width: 470px; margin: auto; padding: 22px clamp(12px, 2vw, 22px); background: var(--scan-texture), var(--surface-soft); border: 1px solid var(--instrument-line); border-top-color: var(--cyan); border-radius: var(--radius-xs); }
.login-box::after { position: absolute; top: 0; right: 12px; width: 40px; height: 6px; background: var(--trace-stripes); content: ''; pointer-events: none; }
.login-security { display: inline-flex; align-items: center; gap: 7px; margin-bottom: 32px; padding: 7px 10px; color: var(--amber); font-size: 10px; background: rgba(238,183,93,.045); border: 1px solid rgba(238,183,93,.16); border-radius: 4px; }
.login-security svg { width: 13px; }
.login-heading > span { color: var(--accent); font-family: var(--mono); font-size: 9px; letter-spacing: .14em; }
.login-heading h2 { margin-top: 9px; font-size: 29px; font-weight: 560; letter-spacing: -.04em; }
.login-heading p { margin-top: 9px; color: var(--muted); font-size: 11px; line-height: 1.7; }
form { margin-top: 28px; }
.field-label { display: block; margin: 15px 0 7px; color: var(--text-soft); font-size: 11px; }
.login-input { display: flex; align-items: center; height: 43px; padding: 0 12px; background: #090f16; border: 1px solid var(--line-strong); border-radius: 6px; transition: 160ms ease; }
.login-input:focus-within { border-color: rgba(71,221,176,.55); box-shadow: 0 0 0 3px rgba(71,221,176,.04); }
.login-input > svg { flex-shrink: 0; width: 15px; color: #52616f; }
.login-input input { flex: 1; min-width: 0; height: 100%; margin-left: 10px; color: var(--text); font-size: 12px; outline: 0; background: transparent; border: 0; }
.login-input input::placeholder { color: #40505e; }
.login-input button { display: grid; width: 28px; height: 28px; padding: 0; place-items: center; color: var(--muted); cursor: pointer; background: transparent; border: 0; }
.login-input button svg { width: 14px; }
.login-error { margin-top: 12px; padding: 9px 11px; color: #efafb3; font-size: 11px; line-height: 1.5; background: rgba(240,114,120,.06); border-left: 2px solid var(--red); }
.login-submit { display: flex; align-items: center; justify-content: space-between; width: 100%; height: 44px; margin-top: 20px; padding: 0 16px; color: #06130f; font-size: 12px; font-weight: 600; cursor: pointer; background: var(--accent); border: 0; border-radius: 6px; box-shadow: 0 8px 28px rgba(71,221,176,.09); }
.login-submit:hover:not(:disabled) { background: var(--accent-bright); }
.login-submit:disabled { cursor: wait; opacity: .65; }
.login-submit svg { width: 16px; }
.login-submit svg.loading { animation: breathe 1s ease-in-out infinite alternate; }
@keyframes breathe { to { opacity: .25; transform: translateX(3px); } }
.demo-heading { display: flex; align-items: center; gap: 12px; margin: 28px 0 12px; color: var(--muted); font-size: 10px; }
.demo-heading i { flex: 1; height: 1px; background: var(--line); }
.demo-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 7px; }
.demo-grid button { min-width: 0; padding: 10px; text-align: left; cursor: pointer; background: #0b1118; border: 1px solid var(--line); border-radius: 5px; }
.demo-grid button:hover, .demo-grid button.active { background: rgba(71,221,176,.035); border-color: rgba(71,221,176,.24); }
.demo-role { display: flex; align-items: center; justify-content: space-between; color: var(--accent); font-family: var(--mono); font-size: 9px; }
.demo-role svg { width: 11px; }
.demo-grid strong { display: block; margin-top: 7px; overflow: hidden; color: var(--text-soft); font-size: 10px; font-weight: 500; text-overflow: ellipsis; white-space: nowrap; }
.demo-grid small { display: block; margin-top: 4px; overflow: hidden; color: #4c5b68; font-size: 8px; text-overflow: ellipsis; white-space: nowrap; }
.credential-note { margin-top: 10px; color: #52616e; font-size: 9px; line-height: 1.6; }
.login-boundary { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 20px; color: #465560; font-size: 8px; }
.login-boundary span::before { margin-right: 5px; content: "×"; color: #74575c; }
.workspace-footer { display: flex; align-items: center; gap: 8px; width: 100%; max-width: 470px; margin: 30px auto 0; color: #394853; font-family: var(--mono); font-size: 8px; }
.workspace-footer i { width: 3px; height: 3px; background: #465560; border-radius: 50%; }
.workspace-footer span { margin-left: auto; }
@media (max-width: 1000px) { .login-page { grid-template-columns: 1fr 480px; } .login-story { padding: 30px; } .story-content h1 { font-size: 40px; } .system-chain { flex-wrap: wrap; } }
@media (max-width: 820px) { .login-page { display: block; } .login-story { min-height: auto; padding: 24px; border-right: 0; border-bottom: 1px solid var(--line); } .story-content { padding: 70px 0 90px; } .story-content h1 { font-size: clamp(34px, 7vw, 52px); } .story-map { bottom: -70px; } .story-footer { display: none; } .login-workspace { min-height: auto; padding: 40px 24px 20px; } }
@media (max-width: 480px) { .login-story { padding: 20px; } .login-brand strong { font-size: 18px; } .story-content { padding: 56px 0 70px; } .story-content h1 { font-size: 34px; } .story-content > p br { display: none; } .system-chain > i { margin: 0 7px; } .system-chain small { display: none; } .login-workspace { padding: 30px 16px 18px; } .demo-grid { grid-template-columns: repeat(2, 1fr); } .login-security { margin-bottom: 26px; } }
</style>
