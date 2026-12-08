"""Front-collision indication from valid ECU sensor telemetry only."""


def evaluate_fcw(settings, telemetry, screen):
    if screen:
        return {'active': None, 'reason': 'Phiên thử màn hình'}
    if settings.get('fcw') is False:
        return {'active': False, 'reason': 'Tắt trên CYD'}
    if settings.get('fcw') is not True or telemetry.get('ecu_online') is not True:
        return {'active': None, 'reason': 'Chờ CYD và ECU'}
    distance = telemetry.get('distance_cm')
    if telemetry.get('radar_clear') is True:
        return {'active': False, 'reason': 'ECU báo ngoài tầm đo'}
    if type(distance) not in (int, float) or not 2 <= distance <= 400:
        return {'active': None, 'reason': 'Chờ khoảng cách hợp lệ'}
    # Warning display threshold matches F103 hazard proximity; never commands braking.
    if distance <= 15:
        return {'active': True, 'reason': f'Vật cản phía trước {distance:g} cm'}
    return {'active': False, 'reason': f'Khoảng cách trước {distance:g} cm'}
