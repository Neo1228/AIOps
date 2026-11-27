"""PostgreSQL 연결 설정 (ADR-0013). 기능 패키지 어댑터가 같은 연결을 공유."""

import os

import psycopg

DATABASE_URL_ENV = "INTELLIGENCE_DATABASE_URL"
DEFAULT_DATABASE_URL = "postgresql://intelligence:intelligence@localhost:5432/intelligence"
CONNECT_TIMEOUT_SECONDS = 5


def database_url() -> str:
    return os.environ.get(DATABASE_URL_ENV, DEFAULT_DATABASE_URL)


def connect(url: str | None = None, schema: str | None = None) -> psycopg.Connection:
    """autocommit 연결. 원자 단위는 호출 측 `connection.transaction()` 블록.

    schema: 통합 테스트 격리용 search_path (기본 public).
    """
    options = f"-c search_path={schema}" if schema else None
    return psycopg.connect(
        url or database_url(),
        autocommit=True,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        options=options,
    )
