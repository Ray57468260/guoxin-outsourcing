<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../../../composables/useAuth'
import { useUi } from '../../../composables/useUi'
import api, { apiErrorMessage } from '../../../api/client'
import logo from '../../../assets/logo-full.png'

const { state, signIn, homeRoute } = useAuth()
const { notify } = useUi()
const route = useRoute()
const router = useRouter()
const form = reactive({ username: '', password: '', confirmation: '', captchaAnswer: '' })
const captcha = reactive({ id: '', image: '', loading: false })
const saving = ref(false)
const errorText = ref('')
const initializing = computed(() => state.setupRequired && state.setupAllowed)

async function refreshCaptcha() {
  if (captcha.loading) return
  captcha.loading = true
  captcha.id = captcha.image = form.captchaAnswer = ''
  try {
    const { data } = await api.get('/auth/captcha/')
    captcha.id = data.captcha_id
    captcha.image = data.image
  } catch (error) {
    const message = apiErrorMessage(error, '验证码加载失败，请点击换一张重试。')
    errorText.value = errorText.value ? `${errorText.value} ${message}` : message
  } finally { captcha.loading = false }
}
onMounted(() => { if (!state.setupRequired) refreshCaptcha() })

async function submit() {
  if (!form.username || !form.password) return notify('请填写用户名和密码。', 'warning')
  if (!initializing.value && (!captcha.id || !form.captchaAnswer.trim())) return notify('请填写图形验证码。', 'warning')
  if (initializing.value && form.password !== form.confirmation) return notify('两次密码不一致。', 'warning')
  saving.value = true
  errorText.value = ''
  try {
    await signIn({ username: form.username, password: form.password,
      captcha_id: captcha.id, captcha_answer: form.captchaAnswer.trim() }, initializing.value)
    form.password = form.confirmation = ''
    const destination = typeof route.query.redirect === 'string' && route.query.redirect.startsWith('/') && !route.query.redirect.startsWith('//')
      ? route.query.redirect : homeRoute.value
    await router.replace(state.user.must_change_password ? '/account' : destination)
  } catch (error) {
    errorText.value = apiErrorMessage(error, '登录失败。')
    notify(errorText.value, 'error')
    if (!initializing.value) await refreshCaptcha()
  } finally { saving.value = false }
}
</script>

<template>
  <div class="login-page">
    <section class="login-card">
      <img :src="logo" alt="国芯超高纯（江苏）材料有限公司" class="login-logo" />
      <h1>{{ initializing ? '初始化管理员' : '登录工作台' }}</h1>
      <el-alert v-if="state.setupRequired" :closable="false" :type="initializing ? 'info' : 'warning'"
        :title="initializing ? '首次使用，请设置管理员账号。初始化后此入口自动关闭。' : '系统尚未初始化，请在服务器本机打开页面设置管理员。'" />
      <el-form v-if="!state.setupRequired || initializing" label-position="top" :disabled="saving" @submit.prevent="submit">
        <el-form-item label="用户名"><el-input v-model="form.username" aria-label="用户名" autocomplete="username" maxlength="150" /></el-form-item>
        <el-form-item :label="initializing ? '设置密码' : '密码'"><el-input v-model="form.password" aria-label="密码" type="password" show-password :autocomplete="initializing ? 'new-password' : 'current-password'" maxlength="128" /></el-form-item>
        <el-form-item v-if="initializing" label="确认密码"><el-input v-model="form.confirmation" aria-label="确认密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
        <el-form-item v-if="!initializing" label="图形验证码">
          <div class="login-captcha">
            <el-input v-model="form.captchaAnswer" aria-label="图形验证码" placeholder="输入图中字符" autocomplete="off" maxlength="5" :disabled="captcha.loading" />
            <el-button class="login-captcha-image" native-type="button" :disabled="saving || captcha.loading" aria-label="更换验证码" @click="refreshCaptcha">
              <img v-if="captcha.image" :src="captcha.image" alt="登录图形验证码" />
              <span v-else>{{ captcha.loading ? '加载中…' : '点击加载' }}</span>
            </el-button>
          </div>
          <div class="login-captcha-hint">不区分大小写 · 点击图片换一张</div>
        </el-form-item>
        <p v-if="initializing" class="login-hint">密码至少10个字符，不能使用常见密码或纯数字。</p>
        <el-alert v-if="errorText" :title="errorText" type="error" :closable="false" show-icon />
        <el-button type="primary" native-type="submit" :loading="saving" :disabled="!initializing && (captcha.loading || !captcha.id)" class="login-submit">{{ initializing ? '创建管理员并进入' : '登录' }}</el-button>
      </el-form>
    </section>
  </div>
</template>
