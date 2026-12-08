# EXP-0053: L2 요약 식별자 보존

- 날짜: 2026-12-08
- Phase / 작업: L1·L2 요약 비교
- 모델: `gpt-4o-mini`

## 질문

- L2 LLM 요약이 반복 대화의 고유 식별자 `FACT-00`~`FACT-19`를 보존하는가
- 프롬프트에 식별자 보존 지시를 추가하면 개선되는가

## 원시 데이터

- 기존 프롬프트: `experiments/runs/l2-summary-retention.json`
- 보존 지시 추가: `experiments/runs/l2-summary-retention-improved.json`
- L1 기준: EXP-0047·0048 (앞 9/9, 끝 8/8)

## 재현 명령

```bash
# 대화 20건, 각 2,407자, 끝에 FACT-00..FACT-19
curl -s -X POST http://127.0.0.1:8081/v1/conversation-summaries \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: retention-1' \
  -d @/tmp/l2-retention.json > /tmp/l2-retention.out
```

## 결과

| 방식 | 보존 식별자 | 지연 | 비고 |
| --- | --- | --- | --- |
| L1 추출 | 9/9 | 즉시 | EXP-0047 |
| L2 기존 프롬프트 | 2/20 | 2,431 ms | 범위로 압축 |
| L2 보존 지시 추가 | 0/20 | 6,475 ms | 반복 자리표시자에 압축 실패 |

## 해석

- L2는 반복·자리표시자 중심 합성 대화에서 고유 식별자 미보존
- 보존 지시 추가가 오히려 요약을 악화. 출력이 자리표시자 복사에 소모
- 식별자·정확 수치 보존이 중요한 대화에는 L1 우선이 합리적

## 한계

- 자리표시자 비중이 높은 인위적 대화. 실제 의미 대화와 다름
- 단일 실행, 사건당 1회
- 판정은 정확 문자열 포함 여부만 사용
