import base64
import binascii
from datetime import datetime, timedelta
from io import BytesIO
from typing import Any

from PIL import Image, ImageOps

from ..config import get_settings
from ..database import fetch_one, transaction
from ..schemas import ATTACHMENT_MAX_BYTES, SubmissionAttachment
from ..utils import AppError, new_id, utc_now


RETENTION_DAYS = 30
MAX_IMAGE_PIXELS = 16_000_000


def prepare_attachment(attachment: SubmissionAttachment) -> bytes:
    try:
        data = base64.b64decode(attachment.image_base64, validate=True)
        if len(data) > ATTACHMENT_MAX_BYTES:
            raise AppError(422, "ATTACHMENT_TOO_LARGE", "单张凭证图片不能超过 2 MiB")
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if getattr(source, "is_animated", False) or source.width * source.height > MAX_IMAGE_PIXELS:
                raise AppError(422, "ATTACHMENT_IMAGE_LIMIT", "请选择静态图片，且像素总数不超过 1600 万")
            oriented = ImageOps.exif_transpose(source)
            oriented.thumbnail((1920, 1920))
            background = Image.new("RGB", oriented.size, "white")
            with oriented.convert("RGBA") as pixels:
                background.paste(pixels, mask=pixels.getchannel("A"))
            output = BytesIO()
            background.save(output, format="JPEG", quality=80)
            if output.tell() > ATTACHMENT_MAX_BYTES:
                raise AppError(422, "ATTACHMENT_TOO_LARGE", "处理后的凭证图片不能超过 2 MiB")
            return output.getvalue()
    except (binascii.Error, Image.DecompressionBombError, OSError, ValueError):
        raise AppError(422, "ATTACHMENT_INVALID", "凭证图片无法读取，请选择有效的 JPG、PNG 或 WebP") from None


def attachment_entries(count: int, created_at: str) -> list[dict[str, str]]:
    expires_at = (datetime.fromisoformat(created_at) + timedelta(days=RETENTION_DAYS)).isoformat(timespec="microseconds")
    return [
        {"attachment_id": new_id("ATT"), "name": f"凭证照片 {index + 1}", "content_type": "image/jpeg", "expires_at": expires_at}
        for index in range(count)
    ]


def get_attachment(workorder_id: str, attachment_id: str, actor: dict[str, Any]) -> bytes:
    role = actor["role"]
    now = utc_now()
    environment = get_settings().environment_kind
    row = fetch_one(
        """SELECT a.content IS NOT NULL AND a.expires_at > ? AS available,
                  CASE WHEN a.expires_at > ? THEN a.content END AS content
        FROM submission_attachments a
        JOIN submissions s ON s.id=a.submission_id
        JOIN workorders w ON w.id=s.workorder_id
        WHERE w.id=? AND a.id=? AND s.environment_kind=? AND w.environment_kind=?
          AND (? IN ('ACC','DISP') OR (?='OPS' AND s.submitted_by=? AND w.assigned_to=?))""",
        (now, now, workorder_id, attachment_id, environment, environment, role, role, actor["id"], actor["id"]),
    )
    if row is None:
        raise AppError(404, "ATTACHMENT_NOT_FOUND", "工单凭证图片不存在或无权查看")
    if not row["available"]:
        raise AppError(410, "ATTACHMENT_EXPIRED", "工单凭证图片已超过留存期限")
    return row["content"]


def purge_expired_attachments() -> None:
    now = utc_now()
    predicate = "content IS NOT NULL AND expires_at <= ?"
    if fetch_one(f"SELECT 1 FROM submission_attachments WHERE {predicate} LIMIT 1", (now,)) is None:
        return
    with transaction() as conn:
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute(f"UPDATE submission_attachments SET content=NULL WHERE {predicate}", (now,))
