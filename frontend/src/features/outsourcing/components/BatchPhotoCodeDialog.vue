<script setup>
import { computed, ref, watch } from 'vue'
import { Download, Printer } from '@element-plus/icons-vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'

const props = defineProps({ batch: Object, materials: { type: Array, default: () => [] } })
const emit = defineEmits(['close'])
const { notify } = useUi()
const code = ref(null)
const busy = ref(false)
const errorText = ref('')
const pieces = ref([])
const pieceQuantity = ref(1)
const selectedMaterialId = ref('')
const material = computed(() => props.materials.find(item => item.id === selectedMaterialId.value))
let epoch = 0
const qrSrc = computed(() => code.value?.qr_png || '')

watch(() => [props.batch, props.materials], () => {
  selectedMaterialId.value = props.batch ? props.materials[0]?.id || '' : ''
}, { immediate: true })
watch(material, item => {
  epoch++
  code.value = null
  pieces.value = []
  pieceQuantity.value = Number(item?.operations?.find(operation => operation.sequence === 1)?.requirements?.quantity) || 1
  errorText.value = ''
  busy.value = false
  if (item) load()
}, { immediate: true })
async function load() {
  const id = material.value.id
  const version = epoch
  busy.value = true
  try {
    const [main, labels] = await Promise.all([
      api.get(`/outsourcing/ingots/${id}/photo-code/`),
      api.get(`/outsourcing/ingots/${id}/piece-codes/`).catch(() => ({ data: { pieces: [] } })),
    ])
    if (material.value?.id === id && epoch === version) {
      code.value = main.data
      pieces.value = labels.data?.pieces || []
    }
  } catch (error) {
    if (epoch !== version) return
    errorText.value = apiErrorMessage(error, '材料二维码加载失败。')
    notify(errorText.value, 'error')
  } finally { if (epoch === version) busy.value = false }
}
async function setEnabled() {
  if (!code.value || busy.value) return
  const id = material.value.id
  const version = epoch
  busy.value = true
  try {
    const { data } = await api.patch(`/outsourcing/ingots/${id}/photo-code/`, { enabled: !code.value.enabled })
    if (material.value?.id !== id || epoch !== version) return
    code.value = data
    notify(data.enabled ? '照片提交已恢复，材料二维码保持不变。' : '照片提交已暂停，材料二维码保持不变。', 'success')
  } catch (error) { if (epoch === version) notify(apiErrorMessage(error, '修改照片提交状态失败。'), 'error') }
  finally { if (epoch === version) busy.value = false }
}
function saveQr() {
  const link = document.createElement('a')
  link.href = qrSrc.value
  link.download = `材料二维码-${material.value.code}.png`
  link.click()
}
async function createPieces() {
  busy.value = true
  try {
    const { data } = await api.post(`/outsourcing/ingots/${material.value.id}/piece-codes/`, { quantity: pieceQuantity.value })
    pieces.value = data.pieces
    notify(`已生成${data.pieces.length}个固定单根码。`, 'success')
  } catch (error) { notify(apiErrorMessage(error, '生成单根码失败。'), 'error') }
  finally { busy.value = false }
}
function labelsDocument(rows) {
  const doc = document.implementation.createHTMLDocument('材料二维码标签')
  const charset = doc.createElement('meta')
  charset.setAttribute('charset', 'utf-8')
  doc.head.append(charset)
  const style = doc.createElement('style')
  style.textContent = '@page{size:A4;margin:10mm}body{font:12px sans-serif}.labels{display:grid;grid-template-columns:repeat(3,60mm);gap:3mm}.label{text-align:center;break-inside:avoid;padding:4mm 0}img{width:46mm;height:46mm}p{margin:2mm 0}'
  doc.head.append(style)
  const list = doc.createElement('div')
  list.className = 'labels'
  for (const row of rows) {
    const label = doc.createElement('div')
    label.className = 'label'
    const image = doc.createElement('img')
    image.src = row.qr_png
    const title = doc.createElement('p')
    title.textContent = row.material_code
    label.append(image, title)
    list.append(label)
  }
  doc.body.append(list)
  return doc
}
function saveLabels() {
  const doc = labelsDocument(pieces.value)
  const url = URL.createObjectURL(new Blob(['<!doctype html>', doc.documentElement.outerHTML], { type: 'text/html;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `单根二维码-${material.value.code}-${pieces.value.length}根.html`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
function printQr(rows = [code.value]) {
  const frame = document.createElement('iframe')
  frame.style.position = 'fixed'
  frame.style.width = '0'
  frame.style.height = '0'
  frame.style.border = '0'
  frame.title = '材料二维码打印'
  document.body.appendChild(frame)
  frame.onload = () => { frame.contentWindow.focus(); frame.contentWindow.print() }
  frame.srcdoc = '<!doctype html>' + labelsDocument(rows).documentElement.outerHTML
  // 打印对话框关闭前保留iframe内容，稍后移除。
  setTimeout(() => frame.remove(), 60000)
}
</script>

<template>
  <el-dialog :model-value="!!batch" title="委外批次二维码管理" width="min(900px, 96vw)" append-to-body class="material-code-dialog" @update:model-value="value => { if (!value) emit('close') }">
    <p v-if="batch">委外批次：{{ batch.code }} · 生产订单：{{ batch.production_order_code || '未关联' }}</p>
    <el-select v-if="materials.length > 1" v-model="selectedMaterialId" aria-label="标签所属原材料批号" :disabled="busy">
      <el-option v-for="item in materials" :key="item.id" :value="item.id" :label="item.code" />
    </el-select>
    <el-empty v-if="!materials.length" description="该委外批次暂无原材料" />
    <div v-loading="busy" class="material-code-body">
      <template v-if="code">
        <el-alert v-if="!code.wechat_ready" title="微信外部扫码入口未就绪，当前仅支持开发工具或小程序内扫码" type="warning" :closable="false" />
        <div class="code-header">
          <h3>{{ code.material_code }}</h3>
          <el-tag :type="code.enabled ? 'success' : 'warning'">{{ code.enabled ? '已启用' : '已暂停' }}</el-tag>
        </div>
        <img :src="qrSrc" alt="材料固定二维码" width="220" height="220" />
        <div class="code-actions">
          <el-button type="primary" :icon="Download" @click="saveQr">保存二维码</el-button>
          <el-button :icon="Printer" @click="printQr()">打印二维码</el-button>
          <el-button :disabled="busy" @click="setEnabled">{{ code.enabled ? '暂停提交' : '恢复提交' }}</el-button>
        </div>
        <el-divider>单根固定标签</el-divider>
        <p>每根一个固定码。工人扫本批任一根的码即可按本次加工拍照上报，无需逐根扫码；具体加工根数从照片识别。</p>
        <div v-if="!pieces.length" class="code-actions">
          <el-input-number v-model="pieceQuantity" :min="1" :max="500" :precision="0" aria-label="原材料根数" />
          <el-button type="primary" :disabled="busy" @click="createPieces">生成单根码</el-button>
        </div>
        <template v-else>
          <p>已生成 {{ pieces.length }} 个单根码，编号固定，不随工序变化。</p>
          <div class="code-actions">
            <el-button type="primary" :icon="Download" @click="saveLabels">保存整套标签</el-button>
            <el-button :icon="Printer" @click="printQr(pieces)">打印全部单根码</el-button>
          </div>
          <div class="piece-labels"><div v-for="piece in pieces" :key="piece.number"><img :src="piece.qr_png" :alt="piece.material_code" width="140" height="140" /><p>{{ piece.material_code }}</p></div></div>
        </template>
      </template>
      <template v-else-if="errorText"><p>{{ errorText }}</p><el-button @click="load">重新加载</el-button></template>
    </div>
  </el-dialog>
</template>

<style scoped>
.material-code-body { min-height: 120px; text-align: center; }
.material-code-body :deep(.el-alert) { margin-bottom: 12px; text-align: left; }
.code-header { display: inline-flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.code-header h3 { margin: 0; font-size: 16px; color: #0f172a; }
.material-code-body img { display: block; margin: 8px auto; background: white; }
.code-actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-top: 14px; }
.code-actions :deep(.el-button) { margin-left: 0; }
.piece-labels { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-top: 16px; }
:global(.material-code-dialog .el-dialog__body) { max-height: 70vh; overflow-y: auto; }
</style>
