"""검사에서 잡음(코드·링크·URL·인용)을 걷어내는 순수 함수."""

import re


def strip_noise(line: str) -> str:
    line = re.sub(r"`[^`]*`", " CODE ", line)
    line = re.sub(r"!\[\[[^\]]*\]\]", " ", line)
    line = re.sub(r"\[([^\]\s]*-[^\]\s]*)\]\([^)]*\)", " LINK ", line)
    line = re.sub(r"\]\([^)]*\)", "]", line)
    line = re.sub(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|(?<![가-힣A-Za-z])'[^']+'", " QUOTE ", line)
    line = re.sub(r"https?://\S+", " URL ", line)
    line = re.sub(r"<[^>]+>", " ", line)
    return line


def last_word(seg: str) -> str:
    s = seg.strip()
    for _ in range(3):
        s = re.sub(r"\s*\([^()]*\)\s*$", "", s)
        s = re.sub(r"[\s*_~:.,;!?\"'\]\[…→←↔·]+$", "", s)
    m = re.search(r"([가-힣A-Za-z0-9]+)$", s)
    return m.group(1) if m else ""


def segments(line: str):
    cells = line.split("|") if line.lstrip().startswith("|") else [line]
    for cell in cells:
        if re.fullmatch(r"\s*:?-{3,}:?\s*", cell):
            continue
        for part in re.split(r"(?<=[가-힣A-Za-z0-9)\]])[.;]\s+", cell):
            if part.strip():
                yield part
