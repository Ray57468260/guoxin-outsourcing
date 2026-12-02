<script setup>
import api, { apiErrorMessage } from '../../../api/client'
import { useUi } from '../../../composables/useUi'
import { useProcessReport } from '../composables/useProcessReport'
import ProcessReportComparison from './ProcessReportComparison.vue'
import ProcessingBatchRecords from './ProcessingBatchRecords.vue'
import ProcessReportFields from './ProcessReportFields.vue'
const props = defineProps({ ingotId: { type: String, default: '' }, operation: { type: Object, default: null }, processPass: { type: Number, default: 0 } })
const emit = defineEmits(['close'])
const { report, busy, download } = useProcessReport({
  selection: () => [props.ingotId, props.operation, props.processPass],
  enabled: () => Boolean(props.operation && props.ingotId),
  endpoint: () => props.processPass
    ? `/outsourcing/ingots/${props.ingotId}/drawing-report/`
    : `/outsourcing/ingots/${props.ingotId}/operations/${props.operation.id}/drawing-report/`,
  params: () => props.processPass ? { process_pass: props.processPass } : {},
  label: () => '工艺',
  filename: report => `工艺记录表-${report.material_code}-拉拔第${props.processPass || props.operation.sequence}${props.processPass ? '次' : '道'}.html`,
}, { api, apiErrorMessage, notify: useUi().notify })
</script>
<template>
  <el-dialog :model-value="!!operation" title="工艺记录表" width="min(1280px, 96vw)" top="3vh" append-to-body :close-on-click-modal="false" @close="emit('close')">
    <div v-loading="busy" class="report-scroll"><template v-if="report">
      <div class="report-head"><strong>{{ report.company }}</strong><small>表单编号：{{ report.form_code }}</small></div>
      <h2>{{ report.title }}</h2><p>材料：{{ report.material_code }} · 委外订单：{{ report.outsourcing_order }} · {{ report.operation.label }}<el-tag v-if="report.is_demo" type="warning">模拟材料</el-tag></p>
      <el-alert v-if="report.missing_fields?.length" type="warning" :closable="false" :title="'待补齐：' + report.missing_fields.join('、')" />
      <ProcessingBatchRecords v-if="report.batches?.length" :batches="report.batches" />
      <table v-else class="record-sheet"><colgroup><col style="width:14%"><col style="width:20%"><col style="width:28%"><col style="width:16%"><col style="width:22%"></colgroup><tbody>
        <tr><th rowspan="4">加工信息</th><th>拉拔单位</th><td colspan="3">{{ report.factory || '未记录' }}</td></tr>
        <tr><th>拉拔设备</th><td>{{ report.requirements.equipment || '未配置' }}</td><th>拉拔日期</th><td>{{ report.processing_date || '未记录' }}</td></tr>
        <tr><th>原料炉号</th><td>{{ report.furnace }}</td><th>拉拔前规格（mm）</th><td>{{ report.before_spec || '未记录' }}<small>{{ report.before_source }}</small></td></tr>
        <tr><th>目标成品规格（mm）</th><td>{{ report.requirements.output_spec || '未配置' }}</td><th>拉拔后实测规格（mm）</th><td>{{ report.after_spec || '尺寸不完整' }}</td></tr>
        <tr><th>工序名称</th><th>工艺要求</th><th colspan="2">跟踪记录</th><th>备注</th></tr>
        <tr><td>拉拔工艺</td><td>变形量（断面缩减率）</td><td colspan="2">{{ report.deformation_percent != null ? report.deformation_percent + '%' : '未计算' }}</td><td>{{ report.deformation_basis }}</td></tr>
        <tr v-if="report.requirements.quantity || report.requirements.surface_requirement"><th>其他工序要求</th><th>数量要求</th><td>{{ report.requirements.quantity || '未配置' }} {{ report.requirements.quantity_unit }}</td><th>表面质量要求</th><td>{{ report.requirements.surface_requirement || '未配置' }}</td></tr>
        <ProcessReportFields :groups="report.field_groups" />
        <tr>
          <th>附件图片</th>
          <td colspan="4" class="sheet-photos-cell">
            <ProcessReportComparison :photos="report.photos" :ingot-id="ingotId" process="cold-drawing" :process-pass="processPass || report.process_pass || 0" />
          </td>
        </tr>
      </tbody></table>
      <p class="sign">SQE人员：________________　　确认人：________________</p>
    </template></div>
    <template #footer><el-button @click="emit('close')">关闭</el-button><el-button type="primary" :disabled="!report" :loading="busy" @click="download">下载工艺记录表（可打印）</el-button></template>
  </el-dialog>
</template>
<style scoped>.report-head{display:flex;justify-content:space-between;gap:16px;font-size:14px}h2{text-align:center;font-size:20px;margin:14px 0}p{font-size:13px}.record-sheet{width:100%;border-collapse:collapse;table-layout:fixed;margin-top:12px}.record-sheet :deep(td),.record-sheet :deep(th){padding:10px 8px;border:1px solid #475569;text-align:center;font-size:13px;overflow-wrap:anywhere}.record-sheet :deep(th){background:#f8fafc;font-weight:500}.record-sheet td.sheet-photos-cell{padding:12px;background:#fcfdff}.record-sheet small{display:block;color:#64748b;font-size:11px}.el-alert{margin:8px 0}.sign{margin:20px 0 8px;text-align:center}</style>
