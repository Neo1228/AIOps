---
description: GitHub 계정·git 작성자 변경 시도 감지 (Neo1228 고정)
condition: "gh\\s+auth\\s+(switch|login|logout|token)|git\\s+(-c\\s+)?config\\b[^\\n;&|]*\\buser\\.(name|email)|\\buser\\.(name|email)=|--author[=\\s]|GIT_(AUTHOR|COMMITTER)_(NAME|EMAIL)|\\bGH_TOKEN=|\\bGITHUB_TOKEN="
scope: "tool:bash"
interruptMode: tool-only
repeatMode: always
---

GitHub 신원 규칙 (`.omp/RULES.md` GitHub 계정 절).

- 모든 GitHub 작업은 `Neo1228` 계정 한정
- git 작성자: `Neo1228 <162654709+Neo1228@users.noreply.github.com>`
- 금지: 다른 계정으로 `gh auth switch`·`gh auth login`, `gh auth logout`, 다른 계정 토큰, `GH_TOKEN` 직접 지정, 다른 `--author`·`user.name`·`user.email`
- 설정: `tools/git-identity.sh configure`, 확인: `tools/git-identity.sh check`
- `gh` 토큰은 `.omp/hooks/pre/guardrails.ts`가 자동 주입
