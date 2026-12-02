export const CONTRACT_TYPES = ['采购', '销售', '综合', '其他']

export const CATEGORY_TAG_TYPE = {
  采购: 'success',
  销售: 'primary',
  综合: 'warning',
  其他: 'info',
}

export const ROLES = ['供方/卖方', '需方/买方']
export const TAX_RATES = ['13%', '6%', '3%', '1%', '0%']
export const PAYMENT_TERMS = ['款到发货', '月结30天', '月结60天', '预付30%+验收70%', '预付100%', '货到付款', '其他']

export const STATUSES = [
  { key: 'pending', label: '待签署', type: 'warning' },
  { key: 'active', label: '履行中', type: 'primary' },
  { key: 'done', label: '已完成', type: 'success' },
  { key: 'terminated', label: '已终止', type: 'info' },
  { key: 'void', label: '已作废', type: 'danger' },
]

export const STATUS_MAP = Object.fromEntries(STATUSES.map((item) => [item.key, item]))

export const RISK_TAGS = [
  { key: 'full_prepay', label: '全额预付', type: 'danger' },
  { key: 'high_penalty', label: '违约金过高', type: 'warning' },
  { key: 'foreign_jurisdiction', label: '异地管辖', type: 'warning' },
  { key: 'unlimited_liability', label: '质量赔偿无上限', type: 'danger' },
  { key: 'mfn_clause', label: '最惠待遇', type: 'info' },
  { key: 'long_warranty', label: '质保期过长', type: 'info' },
  { key: 'short_objection', label: '异议期过短', type: 'warning' },
  { key: 'title_delay', label: '所有权转移延迟', type: 'info' },
  { key: 'auto_renew', label: '自动续期', type: 'info' },
  { key: 'other', label: '其他', type: 'info' },
]

export const RISK_MAP = Object.fromEntries(RISK_TAGS.map((item) => [item.key, item]))
