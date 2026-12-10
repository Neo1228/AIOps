"""시험 스키마 dump 공용 도구: `detection_trial.py`·`remediation_trial.py`가 종료 경로에서 사용 (ADR-0077, ADR-0080).

시험 스키마 전체를 `pg_dump -Fc`로 호스트에 저장해 중단·실패 시험도 DB 상태 보존. 표준 라이브러리만 사용(순환 import 없음).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def dump_schema(schema: str, path: Path) -> None:
    """시험 스키마 전체를 pg_dump(-Fc)로 저장: 중단·실패 시험도 DB 상태 보존 (ADR-0077, 복구 시 export 한계 보완)."""
    if os.path.lexists(path):
        raise FileExistsError(f"스키마 dump 경로가 이미 존재: {path}")
    result = subprocess.run(
        [
            "docker",
            "exec",
            "aiops-intelligence-db-1",
            "pg_dump",
            "-U",
            "intelligence",
            "-d",
            "intelligence",
            "-n",
            schema,
            "-Fc",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode == 0 and result.stdout:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=f".{path.name}.", delete=False
            ) as output:
                temporary_path = Path(output.name)
                output.write(result.stdout)
            os.link(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink()
    else:
        detail = result.stderr.decode(errors="replace")[:200]
        raise RuntimeError(
            f"스키마 dump 실패 ({schema}): pg_dump 종료 코드 {result.returncode}, "
            f"{'빈 dump' if not result.stdout else '불완전한 dump'}: {detail}"
        )


def dump_schema_at_trial_end(schema: str, path: Path, trial_error: BaseException | None) -> None:
    """종료 경로 dump: 시험 오류가 이미 있으면 dump 실패를 경고로만 남겨 원 오류 보존, 없으면 dump 실패를 전파."""
    try:
        dump_schema(schema, path)
    except Exception as error:
        if trial_error is None:
            raise
        print(f"경고: schema dump 실패 ({schema}): {error}", file=sys.stderr)
