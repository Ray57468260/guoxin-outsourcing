<script setup>

defineOptions({ inheritAttrs: false })
</script>

<template>
  <el-pagination v-bind="$attrs" :layout="($attrs.layout || 'prev, pager, next').replace(/\btotal\b/, 'slot')">
    <template #default><span class="el-pagination__total">共 {{ ($attrs.total || 0) }} 条</span></template>
  </el-pagination>
</template>
