---
description: 장애 대상 시스템·계약의 시나리오 ID·시나리오 낱말 누출 감지 (AGENTS.md R4)
condition: "\\bS(0[1-9]|1[0-4])\\b|[Ss][Cc][Ee][Nn][Aa][Rr][Ii][Oo]"
scope: "tool:edit(target-system/**), tool:write(target-system/**), tool:edit(contracts/**), tool:write(contracts/**)"
interruptMode: tool-only
repeatMode: always
---

정답 누출 감지 (AGENTS.md R4).

- `target-system/`, `contracts/`의 코드·로그·헤더·지표 라벨·주석·테스트 이름에 시나리오 ID(S01~S14)와 시나리오 낱말 금지
- 장애 주입 스위치·매개변수 이름은 메커니즘 기준(지연, 연결 점유, 오류율 등)
- 메커니즘 목록: `docs/architecture/target-system.md` 장애 주입 절
