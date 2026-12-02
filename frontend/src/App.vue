<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from './composables/useAuth'
import { uiTaskState, useUi } from './composables/useUi'
import { apiErrorMessage } from './api/client'

import brandIcon from './assets/logo.png'
import PageLoadingBar from './components/common/PageLoadingBar.vue'
import './features/outsourcing/styles.css'
import './features/accounts/styles.css'

const route = useRoute()
const router = useRouter()
const { state: auth, isAdmin, signOut, homeRoute } = useAuth()
const { notify } = useUi()
async function accountAction(action) {
  if (action !== 'logout') return router.push(action)
  try { await signOut(); await router.replace('/login') }
  catch (error) { notify(apiErrorMessage(error, '退出失败。'), 'error') }
}
const isStandalone = computed(() => route.meta.standalone === true)
const taskCard = computed(() => ({ ...uiTaskState, running: uiTaskState.active }))
const mainContent = ref(null)
const moduleHome = computed(() => homeRoute.value)

const currentBreadcrumbText = computed(() => {
  if (route.path.endsWith('/edit')) return '合同列表 / 编辑合同'
  const map = {
    '/outsourcing': '委外管理 / 委外进度',
    '/outsourcing/ingots': '委外管理 / 加工跟踪',
    '/dashboard': '首页概览',
    '/contracts': '合同列表',
    '/seal-applications': '公章用印申请单',
    '/reimbursements': '费用报销单',
    '/ai': 'DeepSeek 助手',
    '/credentials': '凭据配置',
    '/users': '用户管理',
    '/account': '我的账号',
  }
  return map[route.path] || '工作台'
})


</script>

<template>
  <PageLoadingBar />
  <main v-if="isStandalone" class="standalone-main">
    <RouterView />
  </main>
  <div v-else class="console-layout" >
    <a class="skip-link" href="#app-content" @click.prevent="mainContent?.focus()">跳转到页面内容</a>

    <!-- 顶部控制台导航栏 (1:1 fworks-console NavigationHeader 风格) -->
    <header class="console-topbar">
      <div class="console-topbar-left">
        <RouterLink class="console-brand" :to="moduleHome">
          <img class="console-logo" :src="brandIcon" alt="国芯超高纯" />
          <div class="console-brand-text">
            <span>国芯超高纯 · 委外管理</span>
          </div>
        </RouterLink>

      </div>

      <div class="console-topbar-actions">
        <div class="console-topbar-tools">
          <el-dropdown v-if="auth.user" trigger="click" @command="accountAction">
            <el-button text class="console-account-button"><el-icon><User /></el-icon><span>{{ auth.user.username }}</span><el-icon><ArrowDown /></el-icon></el-button>
            <template #dropdown><el-dropdown-menu>
              <el-dropdown-item disabled>{{ auth.user.role_label }}</el-dropdown-item>
              <el-dropdown-item command="/account">我的账号 / 修改密码</el-dropdown-item>
              <el-dropdown-item v-if="isAdmin" command="/credentials">凭据配置</el-dropdown-item>
              <el-dropdown-item v-if="isAdmin" command="/users">用户管理</el-dropdown-item>
              <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
            </el-dropdown-menu></template>
          </el-dropdown>
          <el-tooltip
            :content="`当前位置：${currentBreadcrumbText} · 国芯超高纯（江苏）材料有限公司`"
            placement="bottom"
            effect="light"
          >
            <div class="console-company-badge">
              <el-icon><OfficeBuilding /></el-icon>
              <span>国芯超高纯（江苏）材料有限公司</span>
            </div>
          </el-tooltip>
        </div>
      </div>
    </header>

    <div class="console-body">

      <!-- 主内容区 -->
      <main id="app-content" ref="mainContent" class="console-main" tabindex="-1">
        <RouterView />
      </main>
    </div>
  </div>

  <Transition name="task-toast">
    <aside v-if="taskCard.active" class="floating-task-card" :aria-label="taskCard.title || '后台处理中'">
      <div class="floating-task-head">
        <span v-if="taskCard.running" class="floating-task-spinner" aria-hidden="true" />
        <span class="floating-task-title">{{ taskCard.title || '后台处理中' }}</span>
        <span v-if="taskCard.scope" class="floating-task-scope">{{ taskCard.scope }}</span>
      </div>
      <div class="floating-task-body" role="status">{{ taskCard.text }}</div>
      <div v-if="taskCard.running || taskCard.percent !== null" class="floating-task-track" aria-hidden="true">
        <div
          class="floating-task-bar"
          :class="{ 'is-indeterminate': taskCard.percent === null }"
          :style="taskCard.percent !== null ? { width: `${taskCard.percent}%` } : undefined"
        />
      </div>
    </aside>
  </Transition>
</template>

<style scoped>
.floating-task-card {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 1900;
  width: 368px;
  max-width: calc(100vw - 32px);
  padding: 12px 14px 10px;
  background: #ffffff;
  border: 1px solid #e5e6eb;
  border-radius: 6px;
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.1);
  pointer-events: auto;
}
.floating-task-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.floating-task-spinner {
  flex: none;
  width: 13px;
  height: 13px;
  border: 2px solid #dbeafe;
  border-top-color: #165dff;
  border-radius: 50%;
  animation: task-spin 0.75s linear infinite;
}
.floating-task-title {
  font-size: 13px;
  font-weight: 600;
  color: #1f2329;
}
.floating-task-scope {
  margin-left: auto;
  padding: 1px 6px;
  font-size: 11.5px;
  color: #4e5969;
  background: #f2f3f5;
  border-radius: 4px;
  white-space: nowrap;
}
.floating-task-body {
  margin-top: 6px;
  font-size: 12.5px;
  line-height: 1.45;
  color: #4e5969;
  word-break: break-word;
}
.floating-task-track {
  margin-top: 9px;
  height: 3px;
  background: #f2f3f5;
  border-radius: 2px;
  overflow: hidden;
}
.floating-task-bar {
  height: 100%;
  background: #165dff;
  border-radius: 2px;
  transition: width 0.25s ease;
}
.floating-task-bar.is-indeterminate {
  width: 38%;
  animation: task-slide 1.3s ease-in-out infinite;
}
.floating-task-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
  font-size: 12px;
  color: #4e5969;
}
.floating-task-actions { margin-left: auto; }
@keyframes task-spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes task-slide {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(280%);
  }
}
.task-toast-enter-active,
.task-toast-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}
.task-toast-enter-from,
.task-toast-leave-to {
  opacity: 0;
  transform: translateY(8px);
}
</style>
