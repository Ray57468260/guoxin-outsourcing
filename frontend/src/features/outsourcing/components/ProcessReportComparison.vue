<script setup>
import { computed } from 'vue'
import { timeLabel, useOutsourcing } from '../composables/useOutsourcing'

const props = defineProps({
  photos: { type: Array, default: () => [] },
  ingotId: { type: String, default: '' },
  process: { type: String, required: true },
  processPass: { type: Number, default: 0 },
})
const { ingots } = useOutsourcing()
const screenshots = computed(() => {
  const photos = [...props.photos]
  const ingot = ingots.value.find(item => item.id === props.ingotId)
  // 管理员补图只保存原图；这里补上同一工序批次尚未识别的图片。
  for (const capture of ingot?.pending_photos || []) {
    if (capture.processing?.process !== props.process || capture.processing.process_pass !== props.processPass) continue
    for (const url of Object.values(capture.photos || {})) {
      const photo = { url, status: capture.archived_at ? 'accepted' : capture.recognition_status, uploaded_at: capture.uploaded_at }
      const index = photos.findIndex(item => item.url === url)
      if (index === -1) photos.push(photo)
      else photos[index] = { ...photos[index], ...photo }
    }
  }
  return photos
})
const previewUrls = computed(() => screenshots.value.map(photo => photo.url))
function photoStatus(status) {
  if (status === 'accepted') return '已采用'
  if (status === 'manual_saved') return '管理员补图'
  if (status === 'debug_saved') return '待识别'
  if (status === 'rejected') return '需重拍'
  return '未采用'
}
</script>

<template>
  <div class="sheet-photos-wrap" aria-label="附件缩略图">
    <div v-if="screenshots.length" class="screenshot-list">
      <figure v-for="(photo, index) in screenshots" :key="photo.url" class="screenshot-item">
        <el-image
          :src="photo.url"
          :alt="'加工附件 ' + (index + 1)"
          :preview-src-list="previewUrls"
          :initial-index="index"
          preview-teleported
          fit="contain"
        />
        <figcaption>
          <span>图片 {{ index + 1 }} · {{ photoStatus(photo.status) }}</span>
          <small v-if="photo.uploaded_at">{{ timeLabel(photo.uploaded_at) }}</small>
        </figcaption>
      </figure>
    </div>
    <span v-else class="sheet-photos-empty">暂无附件图片</span>
  </div>
</template>

<style scoped>
.sheet-photos-wrap {
  text-align: left;
}
.screenshot-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: 12px;
}
.screenshot-item {
  margin: 0;
  min-width: 0;
  padding: 8px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  background: #ffffff;
  text-align: center;
}
.el-image {
  display: block;
  width: 100%;
  height: 132px;
  background: #f8fafc;
  border-radius: 4px;
  cursor: zoom-in;
}
figcaption {
  margin-top: 6px;
  color: #334155;
  font-size: 12px;
  line-height: 1.45;
}
figcaption small {
  display: block;
  color: #64748b;
  font-size: 11px;
}
.sheet-photos-empty {
  color: #94a3b8;
  font-size: 12px;
}
</style>
