<script setup>
defineProps({ batches: { type: Array, default: () => [] } })
</script>
<template>
  <section v-if="batches.length" aria-label="已审核加工批次">
    <p>已审核 {{ batches.length }} 次加工，共 {{ batches.reduce((sum, row) => sum + row.quantity, 0) }} 根；各批独立保留参数和照片。</p>
    <el-table :data="batches" row-key="id" class="table-mini" size="small" stripe>
      <el-table-column type="expand">
        <template #default="{ row }">
          <div class="batch-evidence">
            <p>{{ row.member_scope }}</p>
            <p v-for="field in row.parameters" :key="field.label">{{ field.label }}：{{ field.value }}</p>
            <el-image v-for="photo in row.photos" :key="photo.url" :src="photo.url" :preview-src-list="row.photos.map(item => item.url)" preview-teleported fit="contain" :alt="row.code + '加工照片'" />
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="code" label="加工批号" min-width="130" />
      <el-table-column prop="quantity" label="本次数量（根）" width="120" />
      <el-table-column prop="factory" label="加工厂" min-width="150" />
      <el-table-column prop="performed_at" label="加工时间" min-width="180" />
      <el-table-column label="投入 / 产出（kg）" min-width="160"><template #default="{ row }">{{ row.input_weight ?? '未记录' }} / {{ row.output_weight ?? '未记录' }}</template></el-table-column>
      <el-table-column prop="operator" label="核对人" min-width="110" />
    </el-table>
  </section>
</template>
<style scoped>
.batch-evidence { padding: 12px 24px; text-align: left; }
.batch-evidence .el-image { width: 160px; height: 120px; margin: 6px; }
</style>
