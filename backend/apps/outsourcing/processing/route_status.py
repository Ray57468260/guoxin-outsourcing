"""一条已做完的工艺路线被拆到多个炉号上时，订单仍应记为全部完成。"""


def complete_recorded_linear_route(order):
    """各道工序恰好各有一条记录、且拼成完整路线时，把订单内材料都标为已完工。

    并行加工的多件材料会在同一道工序上留下多条记录，不在这里改进度。
    """
    steps = list(order.steps or [])
    ingots = list(order.ingots.prefetch_related("records"))
    if not steps or not ingots:
        return False
    owners = {sequence: [] for sequence in range(1, len(steps) + 1)}
    for ingot in ingots:
        sequences = sorted({record.sequence for record in ingot.records.all()})
        if not sequences or sequences != list(range(sequences[0], sequences[-1] + 1)):
            return False
        for sequence in sequences:
            if sequence not in owners:
                return False
            owners[sequence].append(ingot.pk)
    if any(len(ids) != 1 for ids in owners.values()):
        return False
    changed = False
    for ingot in ingots:
        if ingot.completed_steps != len(steps):
            ingot.completed_steps = len(steps)
            ingot.save(update_fields=["completed_steps"])
            changed = True
    return changed
