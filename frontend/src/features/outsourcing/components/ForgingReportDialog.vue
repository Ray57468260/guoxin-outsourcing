<script setup>
import { processReports, reportLabel } from '../utils/processReports'
import { computed } from 'vue'
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'
import { useProcessReport } from '../composables/useProcessReport'
import ProcessReportComparison from './ProcessReportComparison.vue'
import ProcessingBatchRecords from './ProcessingBatchRecords.vue'
import ProcessReportFields from './ProcessReportFields.vue'
const props = defineProps({ ingotId: { type: String, default: '' }, processPass: { type: Number, default: 0 }, process: { type: String, default: 'forging' } })
const processName = computed(() => reportLabel(props.process))
const afterLabel = computed(() => processReports[props.process]?.afterLabel || '')
const emit = defineEmits(['close'])
const { report, busy, download } = useProcessReport({
  selection: () => [props.ingotId, props.processPass, props.process],
  enabled: () => Boolean(props.ingotId && props.processPass),
  endpoint: () => `/outsourcing/ingots/${props.ingotId}/${props.process}-report/`,
  params: () => ({ process_pass: props.processPass }),
  label: () => '工艺',
  filename: report => `工艺记录表-${report.material_code}-${processName.value}第${props.processPass}次.html`,
}, { api, apiErrorMessage, notify: useUi().notify })
</script>
<template>
  <el-dialog :model-value="!!processPass" title="工艺记录表" width="min(1280px, 96vw)" top="3vh" append-to-body :close-on-click-modal="false" @close="emit('close')">
    <div v-loading="busy" class="forging-scroll"><template v-if="report">
      <div class="sheet-head"><strong>{{ report.company }}</strong><small>表单编号：{{ report.form_code || '待配置' }}</small></div>
      <h2>{{ report.title }}</h2>
      <p>委外订单：{{ report.outsourcing_order }} · 材料：{{ report.material_code }} · 第 {{ report.process_pass }} 次{{ processName }} <el-tag v-if="report.is_demo" type="warning">模拟材料</el-tag></p>
      <el-alert v-if="report.missing_fields.length" type="warning" :closable="false" :title="'待补齐：' + report.missing_fields.join('、')" />
      <el-descriptions v-if="process === 'annealing'" title="当前固溶工序要求" :column="3" size="small">
        <el-descriptions-item label="加热温度">{{ report.current_requirements.heating_temperature_c ? report.current_requirements.heating_temperature_c + ' ℃' : '未配置' }}</el-descriptions-item>
        <el-descriptions-item label="保温时间">{{ report.current_requirements.hold_minutes ? report.current_requirements.hold_minutes + ' 分钟' : '未配置' }}</el-descriptions-item>
        <el-descriptions-item label="冷却方式">{{ report.current_requirements.cooling_method || '未配置' }}</el-descriptions-item>
      </el-descriptions>
      <ProcessingBatchRecords v-if="report.batches?.length" :batches="report.batches" />
      <table v-else class="forging-sheet"><colgroup><col style="width:14%"><col style="width:20%"><col style="width:28%"><col style="width:16%"><col style="width:22%"></colgroup><tbody>
        <tr><th :rowspan="process === 'annealing' ? 3 : 4">加工信息</th><th>{{ processName }}单位</th><td colspan="3">{{ report.factory || '系统未配置' }}</td></tr>
        <tr><th>{{ processName }}设备</th><td>{{ report.equipment || '系统未配置' }}</td><th>{{ processName }}日期</th><td>{{ report.processing_date || '未记录' }}</td></tr>
        <tr><th>原料炉号</th><td>{{ report.furnace || '未记录' }}</td><th>原料规格（mm）</th><td>{{ report.input_spec || '系统未配置' }}</td></tr>
        <tr v-if="process !== 'annealing'"><th>成品规格要求（mm）</th><td>{{ report.target_spec || '系统未配置' }}</td><th>{{ afterLabel }}实测规格（mm）</th><td>{{ report.values.product_spec_mm || (report.source_document ? '原表未记录' : '待补拍') }}</td></tr>
        <ProcessReportFields :groups="report.field_groups" />
        <tr>
          <th>附件图片</th>
          <td colspan="4" class="sheet-photos-cell">
            <ProcessReportComparison :photos="report.photos" :ingot-id="ingotId" :process="process" :process-pass="processPass" />
          </td>
        </tr>
      </tbody></table>
      <p class="sign">SQE人员：________________　　确认人：________________</p>
    </template></div>
    <template #footer><el-button @click="emit('close')">关闭</el-button><el-button type="primary" :disabled="!report" :loading="busy" @click="download">下载工艺记录表（可打印）</el-button></template>
  </el-dialog>
</template>
<style scoped>
.sheet-head{display:flex;justify-content:space-between;gap:15px;font-size:14px}h2{text-align:center;font-size:20px;margin:14px 0}p{font-size:12px}.forging-sheet{width:100%;border-collapse:collapse;table-layout:fixed;margin-top:12px}.forging-sheet :deep(th),.forging-sheet :deep(td){border:1px solid #475569;text-align:center;padding:10px 8px;font-size:13px;overflow-wrap:anywhere}.forging-sheet :deep(th){background:#f8fafc;font-weight:500}.forging-sheet td.sheet-photos-cell{padding:12px;background:#fcfdff}.sign{text-align:center;margin:20px 0 8px}.el-alert{margin:8px 0}
</style>
