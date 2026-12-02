<script setup>
defineProps({ text: [String, Number], reference: Boolean })
</script>

<template>{{ String(text ?? '') }}</template>
