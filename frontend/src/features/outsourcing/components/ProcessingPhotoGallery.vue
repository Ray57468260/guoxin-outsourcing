<script setup>
import { computed } from 'vue'
import { Document, Right } from '@element-plus/icons-vue'

const props = defineProps({
  photos: { type: Array, default: () => [] },
  reportLabel: { type: String, default: '' },
  showCaption: { type: Boolean, default: true },
})
defineEmits(['open-report'])

const previewUrls = computed(() => props.photos.map(item => item.url))
</script>

<template>
  <div class="processing-photo-gallery">
    <div class="processing-photo-images">
      <button
        v-if="reportLabel"
        type="button"
        class="processing-report-card"
        @click="$emit('open-report')"
      >
        <span class="processing-report-icon">
          <el-icon><Document /></el-icon>
        </span>
        <span class="processing-report-body">
          <strong>工艺记录表</strong>
          <small>{{ reportLabel }}跟踪表 <el-icon><Right /></el-icon></small>
        </span>
      </button>

      <div v-for="(photo, index) in photos" :key="photo.url" class="processing-photo">
        <el-image
          :src="photo.url"
          :alt="photo.label"
          :preview-src-list="previewUrls"
          :initial-index="index"
          preview-teleported
          fit="contain"
          lazy
        >
          <template #error><span>照片读取失败</span></template>
        </el-image>
        <small v-if="showCaption && photo.label">{{ photo.label }}</small>
      </div>
    </div>
  </div>
</template>

<style scoped>
.processing-photo-gallery {
  margin-top: 12px;
}

.processing-photo-images {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 180px));
  gap: 10px;
  align-items: start;
}

.processing-report-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: space-between;
  width: 100%;
  aspect-ratio: 5 / 3;
  padding: 12px 14px;
  box-sizing: border-box;
  border: 1px solid #bfdbfe;
  border-radius: 8px;
  background: linear-gradient(145deg, #eff6ff 0%, #f8fbff 100%);
  color: #1e3a8a;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: all 0.16s ease;
}

.processing-report-card:hover {
  border-color: #2563eb;
  background: linear-gradient(145deg, #dbeafe 0%, #eff6ff 100%);
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.12);
  transform: translateY(-1px);
}

.processing-report-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: #2563eb;
  color: #ffffff;
  font-size: 17px;
  box-shadow: 0 2px 6px rgba(37, 99, 235, 0.24);
}

.processing-report-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
}

.processing-report-body strong {
  color: #1e3a8a;
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.3;
}

.processing-report-body small {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #2563eb;
  font-size: 11.5px;
  font-weight: 500;
}

.processing-photo .el-image {
  display: block;
  width: 100%;
  aspect-ratio: 5 / 3;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
  cursor: zoom-in;
  box-sizing: border-box;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.processing-photo .el-image:hover {
  border-color: #93c5fd;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.08);
}

.processing-photo small {
  display: block;
  margin-top: 6px;
  color: var(--app-muted);
  text-align: center;
  font-size: 11px;
}
</style>
