import os
from . import models


def _normalize_app_icon(env):
    try:
        from PIL import Image
    except ImportError:
        return

    icon_path = os.path.join(os.path.dirname(__file__), 'static', 'description', 'icon.png')
    if not os.path.exists(icon_path):
        return

    img = Image.open(icon_path).convert('RGBA')
    alpha = img.getchannel('A').point(lambda p: 255 if p > 15 else 0)
    bbox = alpha.getbbox()
    if bbox and bbox != (0, 0, img.width, img.height):
        cropped = img.crop(bbox)
        target = int(256 * 0.84)
        ratio = min(target / cropped.width, target / cropped.height)
        new_size = (max(1, int(cropped.width * ratio)), max(1, int(cropped.height * ratio)))
        resized = cropped.resize(new_size, Image.Resampling.LANCZOS)
        canvas = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
        canvas.paste(resized, ((256 - new_size[0]) // 2, (256 - new_size[1]) // 2), resized)
        canvas.save(icon_path, 'PNG')
