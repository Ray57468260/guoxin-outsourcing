import base64
import logging

import pymupdf


logger = logging.getLogger("ledger.ai")

PDF_IMAGE_SCALE = 1.5
PDF_IMAGE_MAX_SIDE = 4096
PDF_IMAGE_MAX_PAGES = 600
PDF_IMAGE_MAX_BYTES = 30 * 1024 * 1024
PDF_JPEG_QUALITY = 80


def extract_pdf_bytes(data, name=""):
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            return "\n".join(page.get_text("text") for page in document).strip()
    except Exception as exc:
        logger.warning("PDF extract failed %s: %s", name, exc.__class__.__name__)
        return ""


def _page_matrix(page, scale=PDF_IMAGE_SCALE, max_side=PDF_IMAGE_MAX_SIDE):
    scale = min(scale, max_side / max(page.rect.width, page.rect.height, 1))
    return pymupdf.Matrix(scale, scale)


def render_pdf_bytes(data, name=""):
    images = []
    truncated = False
    used = 0
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            for index, page in enumerate(document):
                if index >= PDF_IMAGE_MAX_PAGES or used >= PDF_IMAGE_MAX_BYTES:
                    truncated = True
                    break
                try:
                    pix = page.get_pixmap(matrix=_page_matrix(page), alpha=False)
                    jpeg = pix.tobytes("jpeg", jpg_quality=PDF_JPEG_QUALITY)
                except Exception as exc:
                    logger.warning("PDF render failed %s page %s: %s", name, index + 1, exc.__class__.__name__)
                    continue
                if used + len(jpeg) > PDF_IMAGE_MAX_BYTES:
                    truncated = True
                    break
                used += len(jpeg)
                images.append(
                    {
                        "name": name,
                        "page": index + 1,
                        "mime": "image/jpeg",
                        "base64": base64.b64encode(jpeg).decode("ascii"),
                        "bytes": len(jpeg),
                    }
                )
    except Exception as exc:
        logger.warning("PDF render failed %s: %s", name, exc.__class__.__name__)
    return {"images": images, "truncated": truncated}
