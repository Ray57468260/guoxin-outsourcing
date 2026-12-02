export function plannedPhotoGroups(material, labels = {}) {
  const groups = []
  for (const [index, process] of (material?.steps || []).entries()) {
    let group = groups.find(item => item.key === process)
    if (!group) {
      group = { key: process, label: labels[process] || process, passes: [] }
      groups.push(group)
    }
    group.passes.push({ number: group.passes.length + 1, sequence: index + 1 })
  }
  return groups
}
