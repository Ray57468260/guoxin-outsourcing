"""工序与照片类型。业务录入没有默认工艺路线。"""


PROCESSES = {
    "forging": "锻造", "hot-rolling": "热轧", "annealing": "固溶",
    "cold-drawing": "拉拔", "finishing": "精整", "peeling": "扒皮",
}


PHOTO_KINDS = {"plate": "钢锭铭牌", "process": "加工工序", "weight": "称重读数"}
