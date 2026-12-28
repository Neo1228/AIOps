"""검사 결과 형식. 텍스트 형식은 저장소 게이트가 파싱하므로 바꾸지 않는다."""
from dataclasses import asdict, dataclass
import json
import os


@dataclass(frozen=True)
class Issue:
    file: str
    line: int
    level: str   # error | warn
    code: str
    msg: str
    snippet: str = ""


def load_allow(paths, extra=()):
    """`--allow` 값과, 각 문서 위치에서 위로 올라가며 찾은 `.kns-allow` 파일의 낱말(줄당 1개, # 주석)."""
    words = {w for w in extra if w}
    seen = set()
    for p in paths:
        d = os.path.dirname(os.path.abspath(p)) if p != "-" else os.getcwd()
        while True:
            f = os.path.join(d, ".kns-allow")
            if f not in seen and os.path.isfile(f):
                seen.add(f)
                with open(f, encoding="utf-8-sig", errors="replace") as fh:
                    words.update(w for w in (line.split("#", 1)[0].strip() for line in fh) if w)
            # 저장소 루트에서 멈춤(.git은 worktree, submodule에서 파일일 수 있음)
            if os.path.exists(os.path.join(d, ".git")) or os.path.dirname(d) == d:
                break
            d = os.path.dirname(d)
    return frozenset(words)


def parse_skip(values):
    return {c.strip() for v in values for c in v.split(",") if c.strip()}


def emit(issues, fmt, style):
    """style: noun(check.py) | structure(check_structure.py)."""
    if fmt == "json":
        print(json.dumps([asdict(i) for i in issues], ensure_ascii=False, indent=1))
        return
    for i in issues:
        if style == "noun":
            print(f"{i.file}:{i.line}: {i.level} {i.code} {i.msg} | {i.snippet}")
        else:
            print(f"{i.file}:{i.line}: {i.level} {i.code} {i.msg}")
