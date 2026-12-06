"""Display the current live LDW result without sending commands."""
import time

from PIL import ImageDraw


def state(app, stamp):
    core = getattr(app, '_core', None)
    if core is not None:
        data = core.data
        if data.get('screen') or data.get('settings', {}).get('ldw') is False:
            return None
        sample = data.get('images', {}).get('lane')
        if not sample or sample.get('test'):
            return None
        observed_at = sample.get('stamp', 0.)
        side = sample.get('observation', {}).get('ldw')
    else:
        ldw = getattr(app, '_live_ldw', None)
        if ldw is None:
            return None
        with ldw.cv:
            result = ldw.result
        if result is None:
            return None
        observed_at, side, _ = result
    if not 0 <= time.monotonic() - observed_at <= .32 or not 0 <= stamp - observed_at <= .32:
        return None
    return side if side in ('LEFT', 'OK', 'RIGHT') else None


def draw(image, side):
    output = image.copy()
    canvas = ImageDraw.Draw(output)
    w, h = output.size
    box_w, box_h = max(22, round(.12*w)), max(18, round(.08*h))
    step = box_w + 3
    baseline = round(.88*h)
    for label, key, x, y in (
        ('L', 'LEFT', w//2-step, baseline),
        ('T', 'OK', w//2, baseline-box_h-3),
        ('R', 'RIGHT', w//2+step, baseline),
    ):
        active = side == key
        color = ('#227448' if key == 'OK' else '#b33232') if active else '#292b30'
        border = '#f7f7f7' if active else '#93969e'
        a, b = x-box_w//2, y-box_h//2
        canvas.rounded_rectangle((a,b,a+box_w,b+box_h), radius=4, fill=color, outline=border, width=2 if active else 1)
        canvas.text((x, y), label, fill='white', anchor='mm')
    return output
