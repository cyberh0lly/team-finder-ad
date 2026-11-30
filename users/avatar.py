from io import BytesIO

from django.conf import settings
from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont

from team_finder.constants import (
    AVATAR_BACKGROUND_COLOR,
    AVATAR_FONT_PATH,
    AVATAR_FONT_SCALE,
    AVATAR_PADDING_RATIO,
    AVATAR_SIZE,
    AVATAR_TEXT_COLOR,
)


def generate_avatar(name):
    image = Image.new(
        'RGB',
        AVATAR_SIZE,
        color=AVATAR_BACKGROUND_COLOR,
    )

    draw = ImageDraw.Draw(image)
    letter = name[0].upper()
    short_side = min(image.size)
    font_size = max(1, int(short_side * AVATAR_FONT_SCALE))
    padding = int(short_side * AVATAR_PADDING_RATIO)
    while True:
        font = ImageFont.truetype(settings.BASE_DIR / AVATAR_FONT_PATH, size=font_size)
        bbox = draw.textbbox((0, 0), letter, font=font)
        fits = (
            bbox[2] - bbox[0] <= image.width - 2 * padding
            and bbox[3] - bbox[1] <= image.height - 2 * padding
        )
        if fits or font_size == 1:
            break
        font_size -= 1

    # Убираем боковые поля шрифта для центрирования видимой части буквы.
    ink_bbox = font.getmask(letter).getbbox()
    if ink_bbox:
        bbox = (
            bbox[0] + ink_bbox[0], bbox[1] + ink_bbox[1],
            bbox[0] + ink_bbox[2], bbox[1] + ink_bbox[3],
        )
    x = (image.width - (bbox[2] - bbox[0])) / 2 - bbox[0]
    y = (image.height - (bbox[3] - bbox[1])) / 2 - bbox[1]

    draw.text(
        (x, y),
        letter,
        fill=AVATAR_TEXT_COLOR,
        font=font,
    )

    buffer = BytesIO()
    image.save(buffer, format='PNG')

    return ContentFile(
        buffer.getvalue(),
        name='avatar.png',
    )
