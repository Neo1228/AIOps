"""check.py, check_structure.py, lint.py 공용 명령줄 처리.

종료 코드: error 있음 1, 파일 읽기 실패 2(check_structure.py는 경고만 있으면 0, --strict면 1).
"""
import argparse
import sys

from . import noun, structure
from .report import emit, load_allow, parse_skip
from .rules import table


def _read(path):
    """문서 내용. 읽기 실패면 None. 표준 입력은 한 번만 읽어 둔다."""
    try:
        if path == "-":
            return sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"-- {path}: 읽기 실패({e.__class__.__name__})", file=sys.stderr)
        return None


def _parser(prog, doc, noun_opts, struct_opts):
    p = argparse.ArgumentParser(prog=prog, description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="*", help="Markdown 파일. '-'는 표준 입력")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--skip", action="append", default=[], metavar="CODES", help="끌 규칙 코드(쉼표 구분)")
    p.add_argument("--list-rules", action="store_true", help="규칙 표 출력")
    p.add_argument("--profile", choices=tuple(PROFILES), default="doc",
                   help="문서 성격. doc: 개발·업무 문서(기본), guide: 공지·안내문·설명서, official: 공문서, "
                        "prose: 이메일·편지·보도자료·칼럼·학술 본문 같은 문장 글")
    if noun_opts:
        p.add_argument("--allow", action="append", default=[], metavar="WORDS", help="끝말 검사에서 허용할 낱말(쉼표 구분)")
        p.add_argument("--commit", action="store_true", help="커밋 메시지 검사(첫 줄은 제목 규칙)")
        p.add_argument("--conventional", action="store_true", help="제목을 Conventional Commits 형식으로 강제")
        p.add_argument("--endings", choices=("error", "warn", "off"), default=None,
                       help="목록·표·제목 끝말(E1~E3) 등급. 지정하면 --profile보다 우선")
    if struct_opts:
        p.add_argument("--strict", action="store_true", help="경고가 하나라도 있으면 종료 코드 1")
    return p


# 문서 성격별 기본값: (끝말 등급, 끄는 구조 규칙, 공문 표기 검사, 정중한 요청·절차 문장 허용)
# 유형별 매핑은 references/08-doctypes.md
PROFILES = {
    "doc": ("error", set(), False, False),
    "guide": ("warn", {"S5"}, False, True),
    "official": ("warn", {"S3", "S5"}, True, True),
    "prose": ("off", {"S5", "S6", "S7", "S10", "S11"}, False, True),
}


def _args(prog, doc, argv, noun_opts, struct_opts):
    args = _parser(prog, doc, noun_opts, struct_opts).parse_intermixed_args(argv)  # 파일 사이 옵션 허용
    profile = PROFILES[args.profile]
    if noun_opts and args.endings is None:
        args.endings = profile[0]
    args.skip = list(args.skip) + [",".join(profile[1])]
    args.official, args.polite_ok = profile[2], profile[3]
    return args


def _load(files):
    """[(이름, 내용)]과 실패 여부."""
    docs, failed = [], False
    for f in files:
        text = _read(f)
        if text is None:
            failed = True
        else:
            docs.append(("<stdin>" if f == "-" else f, text))
    return docs, failed


def _noun(args, docs, files, skip):
    allow = load_allow(files, [w for v in args.allow for w in v.split(",")])
    issues = []
    for name, text in docs:
        issues += noun.check_text(name, text, allow, args.commit, args.conventional, args.endings, args.official,
                                  args.polite_ok)
    return [i for i in issues if i.code not in skip]


def run_noun(prog, doc, argv):
    args = _args(prog, doc, argv, True, False)
    if args.list_rules:
        print(table("noun"))
        return 0
    files = args.files or ["-"]
    docs, failed = _load(files)
    issues = _noun(args, docs, files, parse_skip(args.skip))
    emit(issues, args.format, "noun")
    e = sum(i.level == "error" for i in issues)
    print(f"-- error {e}, warn {len(issues) - e}", file=sys.stderr)
    return 2 if failed else (1 if e else 0)


def run_structure(prog, doc, argv):
    args = _args(prog, doc, argv, False, True)
    if args.list_rules:
        print(table("structure"))
        return 0
    if not args.files:
        print("usage: check_structure.py [--strict] <md...>")
        return 2
    skip = parse_skip(args.skip)
    docs, failed = _load(args.files)
    all_issues = []
    for name, text in docs:
        warns = structure.check_text(name, text, skip)
        all_issues += warns
        if args.format == "text":
            emit(warns, "text", "structure")
            print(f"-- {name.rsplit('/', 1)[-1]}: {len(warns)} warn")
    if args.format == "json":
        emit(all_issues, "json", "structure")
    else:
        print(f"-- total warn {len(all_issues)}")
    if failed:
        return 2
    return 1 if (args.strict and all_issues) else 0


def run_all(prog, doc, argv):
    """두 검사를 한 번에. 출력은 각 검사기의 텍스트 형식 그대로."""
    args = _args(prog, doc, argv, True, True)
    if args.list_rules:
        print(table())
        return 0
    if not args.files:
        print(f"usage: {prog} <md...>")
        return 2
    skip = parse_skip(args.skip)
    docs, failed = _load(args.files)
    issues = _noun(args, docs, args.files, skip)
    for name, text in docs:
        issues += structure.check_text(name, text, skip)
    issues.sort(key=lambda i: (i.file, i.line, i.code))
    if args.format == "json":
        emit(issues, "json", "noun")
    else:
        for i in issues:
            emit([i], "text", "noun" if i.code[0] in "ETMC" else "structure")
    e = sum(i.level == "error" for i in issues)
    w = len(issues) - e
    print(f"-- error {e}, warn {w}", file=sys.stderr)
    if failed:
        return 2
    return 1 if e or (args.strict and w) else 0
