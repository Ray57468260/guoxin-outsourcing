<script setup>
import { computed } from 'vue'
import { loadingState } from '../../composables/usePageLoading'

const barStyle = computed(() => ({
  transform: `scaleX(${loadingState.value})`,
}))
</script>

<template>
  <div
    class="console-loading-bar"
    :class="{ 'is-visible': loadingState.visible }"
    role="progressbar"
    aria-label="页面加载进度"
    :aria-hidden="loadingState.visible ? 'false' : 'true'"
    :aria-valuenow="Math.round(loadingState.value * 100)"
    aria-valuemin="0"
    aria-valuemax="100"
  >
    <div class="console-loading-bar__inner" :style="barStyle" />
  </div>
</template>
