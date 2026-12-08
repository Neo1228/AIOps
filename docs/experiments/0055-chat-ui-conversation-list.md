# EXP-0055: 채팅 UI 대화 목록

- 날짜: 2026-12-08
- Phase / 작업: 채팅 UI 대화 목록
- 환경: 로컬 Compose 스택, chat-api 8080

## 질문

- `GET /v1/conversations`가 워크스페이스 대화를 최신순으로 반환하는가
- UI 사이드바가 목록을 표시하고 선택 시 메시지를 불러오는가

## 원시 데이터

- 스크린샷: `docs/experiments/assets/chat-ui-list.png`
- 실행 산출물: `experiments/runs/chat-ui-list.png`

## 재현 명령

```bash
make up
curl -s 'http://127.0.0.1:8080/v1/conversations?workspace_id=00000000-0000-4000-8000-000000000001&limit=30'
```

- 브라우저: `http://127.0.0.1:8080/index.html`

## 결과

| 항목 | 값 |
| --- | --- |
| 목록 응답 | 30건 |
| 사이드바 항목 | 30건 |
| 선택 대화 | `6380a6a5` |
| 메시지 로드 | 기존 사용자·어시스턴트 표시 |

## 해석

- 대화 목록 API와 사이드바 연결
- 선택 시 `GET /v1/conversations/{id}/messages`로 이력 표시

## 한계

- active 항목 표시가 스모크 시점 미확인
- 대화 삭제·검색·페이지네이션 UI 0건
