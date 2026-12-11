"""RCAEval 공개 데이터셋 선택 다운로드 (EXP-0114). 저장소 밖 `~/.local/state/aiops/datasets/rcaeval/`에만 저장.

출처: Hugging Face `phamquiluan/RCAEval`(Parquet 사본, 원본 Zenodo 10.5281/zenodo.14590730과 같은 735건).
선택: 전 사례 metrics, RE2·RE3의 trace 일부(RE2 서비스·결함 조합별 반복 1회, RE3 전체), RE3 logs 전체.
RE2 logs 제외(분석 경로 미사용, 용량). 재현: `uv run --no-project --with pyarrow --with pandas python experiments/tools/scale_rca_download.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

BASE = "https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/main"
DEFAULT_ROOT = Path.home() / ".local/state/aiops/datasets/rcaeval"
SIZE_BUDGET_BYTES = 3_000_000_000


def wanted_files(index: pd.DataFrame) -> list[str]:
    files: list[str] = []
    for row in index.itertuples():
        case = row.case
        files += [f"{case}/metrics.parquet", f"{case}/inject_time.txt"]
        if row.suite == "RE3":
            if row.has_logs:
                files.append(f"{case}/logs.parquet")
            if row.has_traces:
                files.append(f"{case}/traces.parquet")
        elif row.suite == "RE2" and row.has_traces and int(row.repetition) == 1:
            files.append(f"{case}/traces.parquet")
    return files


def fetch(root: Path, rel: str) -> dict[str, object]:
    target = root / rel
    if target.exists() and target.stat().st_size > 0:
        return record(rel, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{BASE}/{rel}", timeout=120) as response, partial.open("wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
            partial.replace(target)
            return record(rel, target)
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            print(f"retry {attempt + 1} {rel}: {error}", file=sys.stderr)
    return {"file": rel, "error": "download_failed"}


def record(rel: str, path: Path) -> dict[str, object]:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return {"file": rel, "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--suites", default="RE1,RE2,RE3")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    root: Path = args.root
    index = pd.read_parquet(root / "cases.parquet")
    index = index[index.suite.isin(args.suites.split(","))]
    files = wanted_files(index)
    print(f"files={len(files)} cases={len(index)}")
    with ThreadPoolExecutor(args.workers) as pool:
        records = list(pool.map(lambda rel: fetch(root, rel), files))
    failed = [r for r in records if "error" in r]
    total = sum(int(r.get("bytes", 0)) for r in records)
    manifest = {
        "source": "https://huggingface.co/datasets/phamquiluan/RCAEval",
        "zenodo": "https://doi.org/10.5281/zenodo.14590730",
        "downloaded": date.today().isoformat(),
        "files": sorted(records, key=lambda r: str(r["file"])),
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1))
    combined = hashlib.sha256("".join(f"{r['file']}:{r.get('sha256')}\n" for r in manifest["files"]).encode())
    print(f"downloaded_bytes={total} failed={len(failed)} manifest_sha256={combined.hexdigest()}")
    return 1 if failed or total > SIZE_BUDGET_BYTES else 0


if __name__ == "__main__":
    raise SystemExit(main())
