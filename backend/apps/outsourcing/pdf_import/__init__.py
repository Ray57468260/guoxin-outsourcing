"""保留同步预览与确认入口，交互式上传使用 pdf_jobs 后台任务。"""
from .recognition import preview
from .persistence import confirm
from .persistence import save_record
from .validation import (
    read_pdf,
    normalize_draft,
    optional_weight,
    document_date,
    validate_entry,
)
from .schema import (
    SALT,
    FIELD_LABELS,
    NUMERIC_FIELDS,
    PRODUCTION_FIELDS,
    PROMPT,
)
