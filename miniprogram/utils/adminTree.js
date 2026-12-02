const { prepareMaterial } = require('./reviewForm')

// 工序来自订单固定路线；材料在每道工序下的实际数据称为加工。
function workspaceTree(workspace) {
  const materials = (workspace.ingots || []).map(prepareMaterial)
  const orders = (workspace.orders || []).map(order => {
    const members = materials.filter(item => item.order_id === order.id)
    const tasks = (workspace.operation_tasks || []).filter(task => task.order_id === order.id)
    const steps = (order.steps || tasks.map(task => task.process)).map((process, index) => {
      const sequence = index + 1
      const task = tasks.find(item => item.sequence === sequence)
      const rows = members.map(material => {
        const step = material.route.find(item => item.sequence === sequence)
        return { id: material.id, material_code: material.material_code, status: step?.status || '未开始',
          actual_completed: !!step?.actual_completed, photo_count: step?.photo_count || 0,
          performed_at: step?.performed_at || '', output_weight: step?.output_weight ?? '',
        }
      }).sort((a, b) => Number(b.status === '待审核') - Number(a.status === '待审核') || a.material_code.localeCompare(b.material_code))
      return { id: order.id + ':' + sequence, sequence, process,
        label: task?.label || '第 ' + sequence + ' 道 · ' + (workspace.processes?.[process] || process),
        factory: task?.factory || '未分派', materials: rows,
        completedCount: rows.filter(item => item.status === '已完成').length,
        pendingCount: rows.filter(item => item.status === '待审核').length,
      }
    })
    return { id: order.id, code: order.code, product: order.product || '', steps, count: members.length,
      completedCount: members.filter(item => item.completed).length,
      pendingCount: members.reduce((total, item) => total + item.pendingCount, 0),
    }
  }).sort((a, b) => b.pendingCount - a.pendingCount || a.code.localeCompare(b.code))
  return { orders, materials }
}

module.exports = { workspaceTree }
