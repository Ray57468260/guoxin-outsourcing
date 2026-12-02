<script setup>
defineProps({ groups: { type: Array, default: () => [] } })
</script>

<template>
  <template v-for="group in groups" :key="group.key">
    <tr v-for="(fields, index) in group.rows" :key="index">
      <th v-if="index === 0" :rowspan="group.rows.length">{{ group.label }}</th>
      <template v-for="field in fields" :key="field.key">
        <th>{{ field.label }}</th><td class="actual-record-value">{{ field.value }}</td>
      </template>
      <td v-if="fields.length === 1" colspan="2"></td>
    </tr>
  </template>
</template>

<style scoped>
.actual-record-value{white-space:pre-line}
</style>
