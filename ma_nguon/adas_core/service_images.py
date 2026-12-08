from io import BytesIO
from PIL import Image


def encode(rgb):
    buf = BytesIO()
    Image.fromarray(rgb).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def encode_overlay(rgb):
    buf = BytesIO()
    Image.fromarray(rgb).save(buf, 'PNG', compress_level=1)
    return buf.getvalue()
