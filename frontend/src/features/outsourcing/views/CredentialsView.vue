<script setup>
import { onMounted, reactive, ref } from 'vue'

import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'


const { notify } = useUi()
const loading = ref(false)
const saving = ref(false)
const models = ref([])
const deepseek = reactive({
  models_error: '',
  configured: false,
  api_key: '',
  api_key_mask: '',
  api_key_set: false,
  model: '',
  base_url: '',
})

function apply(data) {
  deepseek.configured = Boolean(data.deepseek?.configured)
  deepseek.api_key = ''
  deepseek.api_key_mask = data.deepseek?.api_key || ''
  deepseek.api_key_set = Boolean(data.deepseek?.api_key_set)
  deepseek.model = data.deepseek.model
  deepseek.base_url = data.deepseek?.base_url || ''
  models.value = data.deepseek.models
  deepseek.models_error = data.deepseek.models_error || ''
}

async function load() {
  loading.value = true
  try {
    const response = await api.get('/credentials/')
    apply(response.data)
  } catch (error) {
    notify(apiErrorMessage(error, '凭据读取失败。'), 'error')
  } finally {
    loading.value = false
  }
}

async function switchModel(value) {
  try {
    const response = await api.post('/ai/model/', { model: value })
    deepseek.model = response.data.model
    models.value = response.data.models
    deepseek.models_error = response.data.models_error || ''
    notify(`已切换到 ${response.data.model}，并写入环境变量 DEEPSEEK_MODEL。`, 'success')
  } catch (error) {
    notify(apiErrorMessage(error, '模型切换失败。'), 'error')
    await load()
  }
}

async function save() {
  saving.value = true
  try {
    const response = await api.post('/credentials/', {
      deepseek: {
        api_key: deepseek.api_key,
        model: deepseek.model,
        base_url: deepseek.base_url,
      },
    })
    apply(response.data)
    notify('凭据已保存。', 'success')
  } catch (error) {
    notify(apiErrorMessage(error, '凭据保存失败。'), 'error')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading">
    <div class="page-head">
      <div>
        <h2>凭据配置</h2>
      </div>
      <el-space>
        <el-tag v-if="deepseek.configured" type="success">DeepSeek 已配置</el-tag>
        <el-tag v-else type="warning">DeepSeek 未配置</el-tag>
      </el-space>
    </div>

    <el-form label-width="140px" @submit.prevent="save">
      <el-card class="page-card" shadow="never">
        <h3 class="section-title">DeepSeek</h3>
        <el-alert v-if="deepseek.models_error" :title="deepseek.models_error" type="error" :closable="false" />
        <el-form-item label="API 地址">
          <el-input v-model="deepseek.base_url" placeholder="https://api.deepseek.com" />
        </el-form-item>
        <el-form-item label="API Key">
          <el-input v-model="deepseek.api_key" type="password" show-password :placeholder="deepseek.api_key_set ? `已保存：${deepseek.api_key_mask}` : 'sk-...'" />
        </el-form-item>
        <el-form-item label="模型">
          <el-select v-model="deepseek.model" style="width: 320px" @change="switchModel">
            <el-option v-for="item in models" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
        </el-form-item>
      </el-card>

      <div class="form-actions">
        <el-button @click="load">重新读取</el-button>
        <el-button type="primary" native-type="submit" :loading="saving">保存凭据</el-button>
      </div>
    </el-form>
  </div>
</template>
