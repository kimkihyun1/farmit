"""생성 작업 직렬화용 이름 잠금 (2026-12-21, Codex 리뷰 B-4).

같은 내 농사·같은 날(주)의 할 일(계획)을 두 요청이 동시에 처음 만들면 LLM을 두 번 부르고,
늦게 끝난 쪽이 먼저 만든 것을 바꿔 버린다. UNIQUE 제약은 중복 행만 막고 중복 LLM 호출은 못 막는다.

MySQL GET_LOCK을 쓴다.
- 행·표 잠금이 아니라 이름만 잠근다 → LLM을 기다리는 동안 다른 쿼리(할 일 체크 등)를 막지 않는다
- 잠금은 DB 연결에 붙는다 → 프로세스가 죽어 연결이 끊기면 저절로 풀린다 (영구히 막히지 않는다)
- 여러 컨테이너(backend·brief-maker)가 같은 DB를 보므로 프로세스 사이에서도 통한다
MySQL이 아니면(개발용 SQLite 등) 잠그지 않는다.
"""
from contextlib import contextmanager

from django.db import connection

WAIT_SECONDS = 120   # 앞 요청의 LLM 호출(도구 포함 보통 10~40초)을 기다리는 최대 시간


class Busy(Exception):
    """잠금을 기다리다 시간이 다 됐다 (앞 요청이 아직 만드는 중)."""


@contextmanager
def named(name, wait=WAIT_SECONDS):
    if connection.vendor != 'mysql':
        yield
        return
    key = f'farmit:{name}'[:64]   # MySQL 잠금 이름은 64자까지
    with connection.cursor() as cur:
        cur.execute('SELECT GET_LOCK(%s, %s)', [key, wait])
        got = cur.fetchone()[0]
    if got != 1:
        raise Busy(name)
    try:
        yield
    finally:
        with connection.cursor() as cur:
            cur.execute('SELECT RELEASE_LOCK(%s)', [key])
