"""生图服务(2026-11-29 生图批):OpenAI 兼容 /v1/images/generations 客户端 +
``img 围栏兑现(materialize)。配置在设置页(0022 img_* 三件套),三项配齐才启用。
"""

from app.service.img.client import ImageGenError, generate_image
from app.service.img.materialize import MAX_IMAGES_PER_ANSWER, materialize_images

__all__ = ["ImageGenError", "MAX_IMAGES_PER_ANSWER", "generate_image", "materialize_images"]
