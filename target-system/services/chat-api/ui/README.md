# Chat UI

chat-api 정적 UI. React 18, TypeScript, Vite 5, Tailwind 3, shadcn/ui 컴포넌트.

## 개발

```bash
cd target-system/services/chat-api/ui
npm ci
npm run dev
```

- Vite dev 서버: `http://127.0.0.1:5173`
- `/v1` 요청은 `127.0.0.1:8080` chat-api로 프록시

## 빌드

```bash
npm run build
```

- 산출물: `dist/`
- Docker chat-api 이미지가 `dist/`를 Gradle 정적 자원으로 복사
- 기존 `src/main/resources/static/index.html`은 제거, 소스는 이 디렉터리만 사용

## 구성

| 경로 | 역할 |
| --- | --- |
| `src/App.tsx` | 대화·메시지·첨부·증거 상태 |
| `src/components/markdown.tsx` | Markdown·코드 복사·증거 이미지 |
| `src/components/ui/` | shadcn/ui 컴포넌트 |
| `src/lib/api.ts` | chat-api 클라이언트 |
| `tailwind.config.ts` | shadcn 색상 토큰 |
