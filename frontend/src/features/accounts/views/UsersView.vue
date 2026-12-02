<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs'
import api, { apiErrorMessage } from '../../../api/client'
import { useAuth } from '../../../composables/useAuth'
import { useUi } from '../../../composables/useUi'

const { state } = useAuth()
const { notify } = useUi()
const users = ref([])
const moduleOptions = ref({})
const search = ref('')
const loading = ref(false)
const saving = ref(false)
const deletingId = ref(null)
const dialog = ref(false)
const passwordTarget = ref(null)
const reset = reactive({ password: '', confirmation: '' })
const form = reactive({ id: null, username: '', role: 'viewer', modules: [], is_active: true, password: '', is_superuser: false })
const roles = { admin: '管理员', operator: '业务人员', viewer: '只读用户' }
const visibleUsers = computed(() => users.value.filter(user => user.username.toLowerCase().includes(search.value.trim().toLowerCase())))

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/auth/users/')
    users.value = data.results
    moduleOptions.value = data.modules
  }
  catch (error) { notify(apiErrorMessage(error, '读取用户失败。'), 'error') }
  finally { loading.value = false }
}
function edit(user = null) {
  Object.assign(form, { id: null, username: '', role: 'viewer', is_active: true, password: '', is_superuser: false }, user || {})
  form.modules = [...(user?.modules || [])]
  dialog.value = true
}
async function save() {
  saving.value = true
  try {
    const data = { username: form.username, role: form.role, modules: form.modules, is_active: form.is_active }
    if (form.id) await api.patch(`/auth/users/${form.id}/`, data)
    else await api.post('/auth/users/', { ...data, password: form.password })
    dialog.value = false
    form.password = ''
    notify('用户已保存。', 'success')
    await load()
  } catch (error) { notify(apiErrorMessage(error, '保存用户失败。'), 'error') }
  finally { saving.value = false }
}
function showReset(user) {
  reset.password = reset.confirmation = ''
  passwordTarget.value = user
}
async function removeUser(user) {
  if (deletingId.value) return
  try {
    await ElMessageBox.confirm(
      `确定删除用户“${user.username}”吗？删除后该账号无法登录，现有登录会话将失效。合同、用印申请和委外业务记录会保留。此操作不可撤销。`,
      '删除用户',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消', closeOnClickModal: false },
    )
  } catch { return }
  deletingId.value = user.id
  try {
    const { data } = await api.delete(`/auth/users/${user.id}/`, { data: { confirm: true } })
    notify(data.detail, 'success')
    await load()
  } catch (error) { notify(apiErrorMessage(error, '删除用户失败。'), 'error') }
  finally { deletingId.value = null }
}
async function resetPassword() {
  if (reset.password !== reset.confirmation) return notify('两次密码不一致。', 'warning')
  saving.value = true
  try {
    const { data } = await api.post(`/auth/users/${passwordTarget.value.id}/password/`, { password: reset.password })
    passwordTarget.value = null
    reset.password = reset.confirmation = ''
    notify(data.detail, 'success')
    await load()
  } catch (error) { notify(apiErrorMessage(error, '重置密码失败。'), 'error') }
  finally { saving.value = false }
}
onMounted(load)
</script>

<template>
  <div>
    <div class="page-head"><div><h2>用户管理</h2><p>管理账号、角色、模块权限和启用状态</p></div><el-button type="primary" :icon="'Plus'" @click="edit()">新增用户</el-button></div>
    <div class="role-summary"><span><b>管理员</b> 用户、凭据及全部业务</span><span><b>业务人员</b> 业务录入与处理</span><span><b>只读用户</b> 查看与下载</span></div>
    <el-card shadow="never" class="page-card">
      <el-input v-model="search" aria-label="搜索用户" placeholder="搜索用户名" clearable class="user-search" />
      <el-table :data="visibleUsers" v-loading="loading" class="table-mini" size="small" stripe>
        <el-table-column prop="username" label="用户名" min-width="130" />
        <el-table-column prop="role_label" label="角色" width="110" />
        <el-table-column label="授权模块" min-width="190"><template #default="{ row }">{{ row.module_labels?.join('、') || '未分配' }}</template></el-table-column>
        <el-table-column label="状态" width="110"><template #default="{ row }"><el-tag :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '启用' : '停用' }}</el-tag></template></el-table-column>
        <el-table-column label="最近登录" min-width="160"><template #default="{ row }">{{ row.last_login ? new Date(row.last_login).toLocaleString('zh-CN', { hour12: false }) : '尚未登录' }}</template></el-table-column>
        <el-table-column label="操作" width="260" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button @click="edit(row)">编辑</el-button>
              <template v-if="row.id !== state.user?.id">
                <el-button @click="showReset(row)">重置密码</el-button>
                <el-button type="danger" :loading="deletingId === row.id" :disabled="!!deletingId" @click="removeUser(row)">删除</el-button>
              </template>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
    <el-dialog v-model="dialog" :title="form.id ? '编辑用户' : '新增用户'" width="min(480px, 94vw)" :close-on-click-modal="false">
      <el-form label-position="top" :disabled="saving" @submit.prevent="save">
        <el-form-item label="用户名" required><el-input v-model="form.username" aria-label="用户管理用户名" maxlength="150" /></el-form-item>
        <el-form-item label="角色"><el-select v-model="form.role" aria-label="用户角色" :disabled="form.id === state.user?.id || form.is_superuser"><el-option v-for="(label, value) in roles" :key="value" :value="value" :label="label" /></el-select></el-form-item>
        <el-form-item label="授权模块">
          <span v-if="form.role === 'admin'" class="login-hint">管理员可访问全部模块。</span>
          <el-checkbox-group v-else v-model="form.modules" aria-label="授权模块">
            <el-checkbox v-for="(label, value) in moduleOptions" :key="value" :value="value">{{ label }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <p v-if="form.role !== 'admin'" class="login-hint">仅可访问勾选的模块，操作范围由角色决定；不勾选时只能管理个人账号。</p>
        <el-form-item label="启用账号"><el-switch v-model="form.is_active" aria-label="启用账号" :disabled="form.id === state.user?.id" /></el-form-item>
        <el-form-item v-if="!form.id" label="初始密码" required><el-input v-model="form.password" aria-label="初始密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
        <p v-if="!form.id" class="login-hint">至少10个字符。用户首次登录必须修改初始密码。</p>
      </el-form>
      <template #footer><div class="table-actions"><el-button :disabled="saving" @click="dialog = false">取消</el-button><el-button type="primary" :loading="saving" @click="save">保存</el-button></div></template>
    </el-dialog>
    <el-dialog :model-value="!!passwordTarget" title="重置用户密码" width="min(480px, 94vw)" :close-on-click-modal="false" @close="passwordTarget = null">
      <p>为 {{ passwordTarget?.username }} 设置新密码，原登录会话将失效。该用户下次登录后，需先修改密码才能使用业务功能。</p>
      <el-form label-position="top" :disabled="saving">
        <el-form-item label="新密码"><el-input v-model="reset.password" aria-label="新密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
        <el-form-item label="确认新密码"><el-input v-model="reset.confirmation" aria-label="确认新密码" type="password" show-password autocomplete="new-password" maxlength="128" /></el-form-item>
      </el-form>
      <template #footer><div class="table-actions"><el-button :disabled="saving" @click="passwordTarget = null">取消</el-button><el-button type="primary" :loading="saving" @click="resetPassword">确认重置</el-button></div></template>
    </el-dialog>
  </div>
</template>
