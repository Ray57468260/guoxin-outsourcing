<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import api, { apiErrorMessage } from '../../../api/client'
import { useAuth } from '../../../composables/useAuth'
import { useUi } from '../../../composables/useUi'

const { state, homeRoute } = useAuth()
const { notify } = useUi()
const router = useRouter()
const form = reactive({ old_password: '', password: '', confirmation: '' })
const saving = ref(false)
async function save() {
  if (form.password !== form.confirmation) return notify('两次新密码不一致。', 'warning')
  saving.value = true
  try {
    const { data } = await api.post('/auth/password/', { old_password: form.old_password, password: form.password })
    state.user = data.user
    form.old_password = form.password = form.confirmation = ''
    notify(data.detail, 'success')
    await router.replace(homeRoute.value)
  } catch (error) { notify(apiErrorMessage(error, '修改密码失败。'), 'error') }
  finally { saving.value = false }
}
</script>

<template>
  <div class="account-page">
    <div class="page-head"><div><h2>我的账号</h2><p>{{ state.user?.username }} · {{ state.user?.role_label }}</p></div></div>
    <p class="login-hint">已授权模块：{{ state.user?.module_labels?.join('、') || '暂无，请联系管理员分配' }}</p>
    <el-alert v-if="state.user?.must_change_password" title="请先修改初始密码，再使用业务功能。" type="warning" :closable="false" show-icon />
    <el-card shadow="never" class="password-card">
      <h3>修改密码</h3>
      <el-form label-position="top" :disabled="saving" @submit.prevent="save">
        <el-form-item label="当前密码"><el-input v-model="form.old_password" aria-label="当前密码" type="password" show-password autocomplete="current-password" maxlength="128" /></el-form-item>
        <el-form-item label="新密码"><el-input v-model="form.password" aria-label="新密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
        <el-form-item label="确认新密码"><el-input v-model="form.confirmation" aria-label="确认新密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
        <p class="login-hint">至少10个字符。修改后，其他设备上的登录会话将失效。</p>
        <el-button type="primary" native-type="submit" :loading="saving">保存新密码</el-button>
      </el-form>
    </el-card>
  </div>
</template>
