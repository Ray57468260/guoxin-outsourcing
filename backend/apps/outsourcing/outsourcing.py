"""兼容已有测试和手工脚本的服务入口。新业务直接导入对应职责模块。"""
from .constants import (
    PROCESSES,
    PHOTO_KINDS,
)
from .validation import (
    fail,
    identifier,
    weight,
    ingot_object,
)
from .reports.weights import (
    ZERO,
    number,
    total_weight,
    weight_difference,
    percent,
)
from .orders.production import (
    step_labels,
    production_link,
    operation_payload,
    production_order_payload,
    create_production_order,
    link_production_order,
    capture_operation,
    qr_payload,
)
from .demo import (
    DEMO_STEPS,
    DEMO_LOSS_RATES,
    demo_values,
    render_demo_photo,
    demo_photo,
    ensure_demo_production_orders,
    seed_demo,
)
from .orders.factories import (
    process_factory,
    photo_factory,
    bind_process_factory,
    assign_ready_materials,
    assign_factory,
)
from .photos.captures import (
    create_capture,
    validate_photo,
    create_watermark_capture,
)
from .processing.records import (
    watermark_time,
    record_batch,
    record_processing,
)
from .reports.payloads import (
    capture_photos,
    capture_payload,
    record_payload,
    processing_dates,
    ingot_payload,
)
from .reports.workspace import (
    execution_batches,
    analytics,
    workspace,
)
