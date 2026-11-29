"""잘못된 요청으로 서버 오류가 발생하지 않도록 입력을 검사한다."""

import hmac
from flask import abort


# 수정 부분 2: 비ASCII 토큰을 예외 없이 거부하는 공통 CSRF 검증.
def csrf_matches(supplied, expected):
    """문자열 형식을 확인한 뒤 CSRF 토큰을 비교한다."""
    if not isinstance(supplied, str) or not isinstance(expected, str):
        return False

    # 앱에서 발급하는 토큰은 ASCII 문자열이다.
    # 한글 등 다른 문자가 포함된 요청은 예외 대신 검증 실패로 처리한다.
    if not supplied.isascii() or not expected.isascii():
        return False

    return hmac.compare_digest(supplied, expected)


# 수정 부분 3: 알림 번호의 누락·형식·SQLite 정수 범위를 공통 검사한다.
def notification_cursor(value, *, required=False):
    """알림 번호를 SQLite 정수 범위 안의 값으로 제한한다."""
    if value is None and not required:
        return None

    try:
        number = int(value)
    except (TypeError, ValueError):
        abort(400, description="알림 번호를 확인해 주세요.")

    if not 0 <= number <= 9223372036854775807:
        abort(400, description="알림 번호를 확인해 주세요.")

    return number
