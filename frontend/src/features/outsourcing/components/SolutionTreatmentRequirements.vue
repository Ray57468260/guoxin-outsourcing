<script setup>
defineProps({ form: { type: Object, required: true } })
</script>
<template>
  <el-form-item label="加热温度要求（℃）">
    <el-input v-model="form.heating_temperature_c" aria-label="加热温度要求" placeholder="填写温度数值，未配置可留空" maxlength="30" />
  </el-form-item>
  <el-form-item label="保温时间要求（分钟）">
    <el-input v-model="form.hold_minutes" aria-label="保温时间要求" placeholder="填写分钟数，未配置可留空" maxlength="30" />
  </el-form-item>
  <el-form-item label="冷却方式要求">
    <el-select v-model="form.cooling_method" aria-label="冷却方式要求" clearable placeholder="未配置可留空">
      <el-option label="淬水" value="淬水" />
      <el-option label="空冷" value="空冷" />
    </el-select>
  </el-form-item>
</template>
