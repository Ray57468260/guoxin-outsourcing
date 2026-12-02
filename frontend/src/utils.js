
export function formatMoney(value) {
  if (value === null || value === undefined || value === '') return '-'
  return (Number(value).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }))
}

export function formatSize(bytes) {
  if (!bytes) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}

function roundMoney(value) {
  return Math.round(value * 100) / 100
}

export function productAmounts(product) {
  const preTax = roundMoney((Number(product.quantity) || 0) * (Number(product.price) || 0))
  const taxRate = Number.parseFloat(product.tax_rate) || 0
  return {
    preTax,
    afterTax: roundMoney(preTax * (1 + taxRate / 100)),
  }
}

export function storedProductAmounts(product) {
  return {
    preTax: Number(product.pre_tax_amount || 0),
    afterTax: Number(product.after_tax_amount || 0),
  }
}

export function sumProductAmounts(products = [], amountOf = productAmounts) {
  const totals = products.reduce(
    (result, product) => {
      const amounts = amountOf(product)
      result.pre += amounts.preTax
      result.after += amounts.afterTax
      return result
    },
    { pre: 0, after: 0 },
  )
  return { ...totals, tax: totals.after - totals.pre }
}

export function today() {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 10)
}

export function debounce(fn, wait = 300) {
  let timer
  const debounced = (...args) => {
    clearTimeout(timer)
    timer = setTimeout(() => fn(...args), wait)
  }
  debounced.cancel = () => clearTimeout(timer)
  return debounced
}
