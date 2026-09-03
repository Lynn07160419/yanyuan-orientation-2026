from __future__ import annotations

import io
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import Settings


MAX_ORIGINAL_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_EDGE = 1600


class UploadError(ValueError):
    pass


@dataclass(frozen=True)
class SavedPhoto:
    storage_name: str
    mime_type: str
    byte_size: int
    width: int
    height: int


def _encode_jpeg(image: Image.Image, quality: int) -> bytes:
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=quality, optimize=True, progressive=True)
    return output.getvalue()


def save_photo(settings: Settings, raw: bytes) -> SavedPhoto:
    if not raw:
        raise UploadError("请选择一张合照。")
    if len(raw) > MAX_ORIGINAL_BYTES:
        raise UploadError("原始照片不能超过 8MB。")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            source.seek(0)
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        raise UploadError("文件不是可识别的照片，请重新拍摄。")
    if image.width < 320 or image.height < 240:
        raise UploadError("照片尺寸过小，无法完成审核。")
    image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    encoded = _encode_jpeg(image, 84)
    if len(encoded) > MAX_OUTPUT_BYTES:
        encoded = _encode_jpeg(image, 72)
    if len(encoded) > MAX_OUTPUT_BYTES:
        image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        encoded = _encode_jpeg(image, 70)
    if len(encoded) > MAX_OUTPUT_BYTES:
        raise UploadError("照片压缩后仍过大，请调整拍摄距离后重试。")

    folder = datetime.now().strftime("%Y%m%d")
    target_dir = settings.upload_dir / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    target_dir.chmod(0o700)
    filename = f"{uuid.uuid4().hex}.jpg"
    relative = f"{folder}/{filename}"
    target = target_dir / filename
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(encoded)
    os.replace(temporary, target)
    target.chmod(0o600)
    return SavedPhoto(relative, "image/jpeg", len(encoded), image.width, image.height)


def photo_path(settings: Settings, storage_name: str) -> Path:
    candidate = (settings.upload_dir / storage_name).resolve()
    if settings.upload_dir.resolve() not in candidate.parents:
        raise UploadError("照片路径无效。")
    return candidate


def delete_photo_file(settings: Settings, storage_name: str) -> bool:
    path = photo_path(settings, storage_name)
    if path.exists():
        path.unlink()
        return True
    return False
