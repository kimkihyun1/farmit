"""가입과 이메일 변경 때 쓰는 이메일 인증번호 (6자리 숫자).

번호는 서버 캐시에 5분만 둔다 (DB 테이블 없음). 로그인 잠금과 같은 캐시를 쓰므로, 서버 재시작이나 worker가 여러 개면
사라질 수 있다 (배포는 gunicorn worker 1개). 사라지면 번호를 다시 받으면 된다.

흐름: send_code → 메일 → check_code 성공 → "인증됨" 표시(30분) → 가입/이메일 변경이 consume_verified로 한 번 쓴다.
"""
import hashlib
import hmac
import logging
import secrets

from django.core.cache import cache
from django.core.mail import send_mail
from django.conf import settings

from .recovery import normalize_email

logger = logging.getLogger(__name__)

CODE_TTL = 300             # 번호 유효 5분
RESEND_COOLDOWN = 60       # 같은 이메일로 다시 받으려면 1분
MAX_SENDS_PER_HOUR = 5     # 같은 이메일로 1시간에 5번까지
MAX_ATTEMPTS = 5           # 틀리면 5번째에 번호를 지운다 (무작위 대입 방지)
VERIFIED_TTL = 1800        # 인증 뒤 30분 안에 가입·변경을 마쳐야 한다


def _key(kind, email):
    return f'email_{kind}:' + hashlib.sha256(normalize_email(email).encode()).hexdigest()


def send_code(email):
    """번호를 만들어 메일로 보낸다. 'sent' | 'cooldown' | 'limit' 중 하나를 돌려준다."""
    if cache.get(_key('cooldown', email)):
        return 'cooldown'
    sends = cache.get(_key('sends', email), 0)
    if sends >= MAX_SENDS_PER_HOUR:
        return 'limit'
    code = f'{secrets.randbelow(10 ** 6):06d}'
    cache.set(_key('code', email), {'code': code, 'attempts': 0}, CODE_TTL)
    cache.set(_key('cooldown', email), True, RESEND_COOLDOWN)
    cache.set(_key('sends', email), sends + 1, 3600)
    cache.delete(_key('verified', email))  # 새 번호를 받으면 이전 인증은 무효
    try:
        send_mail('[팜잇] 이메일 인증번호',
                  f'안녕하세요, 팜잇입니다.\n\n인증번호는 {code} 입니다. {CODE_TTL // 60}분 안에 입력해 주세요.\n\n'
                  '본인이 요청하지 않았다면 이 메일은 무시하셔도 됩니다.',
                  settings.DEFAULT_FROM_EMAIL, [normalize_email(email)])
    except Exception:
        logger.exception('인증번호 메일 발송 실패')
    return 'sent'


def check_code(email, code):
    """번호를 확인한다. 'ok' | 'invalid' | 'expired' 중 하나. 맞으면 인증됨으로 표시한다."""
    key = _key('code', email)
    entry = cache.get(key)
    if entry is None:
        return 'expired'
    if not hmac.compare_digest(entry['code'], str(code).strip()):
        entry['attempts'] += 1
        if entry['attempts'] >= MAX_ATTEMPTS:
            cache.delete(key)  # 더 맞춰 볼 수 없다. 번호를 다시 받아야 한다
            return 'expired'
        cache.set(key, entry, CODE_TTL)
        return 'invalid'
    cache.delete(key)
    cache.set(_key('verified', email), True, VERIFIED_TTL)
    return 'ok'


def is_verified(email):
    return bool(cache.get(_key('verified', email)))


def consume_verified(email):
    cache.delete(_key('verified', email))
