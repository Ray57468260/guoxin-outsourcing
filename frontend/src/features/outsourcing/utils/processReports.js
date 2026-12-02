// 记录表的展示能力；实际工艺路线始终来自订单。
export const processReports = {
  forging: { label: '锻造', afterLabel: '锻后', field: 'forging_reports', tone: 'tone-blue', tags: ['温控', '锻后规格', '称重'] },
  'hot-rolling': { label: '热轧', afterLabel: '轧后', field: 'hot_rolling_reports', tone: 'tone-amber', tags: ['温控', '轧后规格', '称重'] },
  annealing: { label: '固溶', afterLabel: '固溶后', field: 'solution_treatment_reports', tone: 'tone-purple', tags: ['加热温度', '保温时间', '称重'] },
  'cold-drawing': { label: '拉拔', afterLabel: '拉拔后', field: 'drawing_reports', tone: 'tone-green', tags: ['尺寸测量', '称重', '变形量'] },
}

export function reportLabel(process) {
  return processReports[process]?.label || ''
}

export function findProcessReport(material, process, number) {
  const definition = processReports[process]
  if (!definition) return null
  const reports = material?.[definition.field] || []
  return reports.find(report => report.process_pass === number) || null
}
