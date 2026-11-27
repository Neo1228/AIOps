/**
 * 프로젝트 가드레일 훅 (OMP pre `tool_call`)
 *
 * | 대상 | 처리 |
 * | --- | --- |
 * | edit/write 계열: `docs/PROJECT.md`, `tools/guardrails/spec.sha256` | 차단 (AGENTS.md R7) |
 * | bash: 검증 우회·파괴적 명령 | 차단 (R8, R10) |
 * | bash: GitHub 계정 변경, 다른 git 작성자 | 차단 (Neo1228 고정) |
 * | bash: `gh` 호출 | Neo1228 토큰 확인 뒤 서브셸 안 `GH_TOKEN` 주입. 확인 실패 시 차단 |
 *
 * 원칙
 * - 의존성 0. 런타임 Bun(node 호환 API만 사용)
 * - 입력 모양이 예상과 다르면 "해당 없음" 취급. 의도한 차단만 fail-closed
 * - 2차 방어: `.omp/config.yml` bash.patterns, `.githooks/*`, `tools/git-identity.sh`
 */
import type { HookAPI } from "@oh-my-pi/pi-coding-agent/extensibility/hooks";
import { spawnSync } from "node:child_process";
import * as path from "node:path";
import { fileURLToPath } from "node:url";

// GitHub 신원 상수 (tools/git-identity.sh와 동일 값)
const GITHUB_ACCOUNT = "Neo1228";
const GIT_USER_NAME = "Neo1228";
const GIT_USER_EMAIL = "162654709+Neo1228@users.noreply.github.com";

// 저장소 루트: .omp/hooks/pre/ 기준 세 단계 위
const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");

// 수정 금지 파일 (저장소 루트 기준 상대 경로)
const PROTECTED_FILES = ["docs/PROJECT.md", "tools/guardrails/spec.sha256"];

// 파일을 바꾸는 도구 이름
const MUTATING_TOOLS: Record<string, true> = { edit: true, write: true, ast_edit: true, notebook: true, apply_patch: true };

// bash 차단 목록: 공백을 한 칸으로 줄인 명령 전체 대상 정규식
const DENIED_COMMANDS: Array<{ pattern: RegExp; reason: string }> = [
	{ pattern: /(^|\s)--no-verify(\s|=|$)/, reason: "`--no-verify` 금지 (R8: 검증 우회)" },
	{
		pattern: /\bgit\s+(?:-[^\s]+\s+)*commit\b[^;&|]*\s-[a-zA-Z]*n[a-zA-Z]*(?=\s|$)/,
		reason: "`git commit -n` 금지 (R8: pre-commit 우회)",
	},
	{
		pattern: /\bgit\s+(?:-[^\s]+\s+)*push\b[^;&|]*(\s--force\b|\s-[a-zA-Z]*f[a-zA-Z]*(?=\s|$)|\s\+[^\s]+)/,
		reason: "`git push --force`·`-f`·`+refspec` 금지 (R10)",
	},
	{ pattern: /\bgit\s+(?:-[^\s]+\s+)*reset\b[^;&|]*\s--hard\b/, reason: "`git reset --hard` 금지 (R10)" },
	{ pattern: /\bdocker\s+system\s+prune\b/, reason: "`docker system prune` 금지 (R10)" },
	{ pattern: /\bdocker\s+volume\s+prune\b/, reason: "`docker volume prune` 금지 (R10)" },
	{
		pattern: /\bcompose\b[^;&|]*\sdown\b[^;&|]*(\s-[a-zA-Z]*v[a-zA-Z]*(?=\s|$)|\s--volumes\b)/,
		reason: "`compose down -v` 금지 (R10: 실험 데이터 볼륨 삭제)",
	},
	{ pattern: /(\bmake\s+(?:\S+\s+)*approve-spec\b|--approve-spec\b)/, reason: "`approve-spec`은 사용자 전용 (R7)" },
];

// bash로 보호 파일을 바꾸는 패턴: 리다이렉트 대상, 제자리 편집기, 삭제·이동
const PROTECTED_WRITE_VERBS =
	/(\b(sed|perl|ruby)\b[^;&|]*\s-[a-zA-Z]*i|\b(tee|mv|rm|truncate|sd|dd|ln)\b|\bgit\s+(checkout|restore|rm|mv)\b)/;

// gh 호출 감지 보조 정규식: 큰따옴표 안 명령 치환 `"$(gh ...)"`처럼 토큰 분해로 못 찾는 경우
const GH_IN_SUBSTITUTION = /(\$\(|`)\s*(?:[\w./-]*\/)?gh(?=\s|\)|`|$)/;

// 토큰 주입 서브셸 머리. 이미 감싼 명령의 재주입 방지 표식 겸용
const GH_TOKEN_LINE = `GH_TOKEN="$(gh auth token --user ${GITHUB_ACCOUNT})" || { echo "guardrails: ${GITHUB_ACCOUNT} 토큰 조회 실패" >&2; exit 97; }`;
const GH_TOKEN_SUBSTITUTION = `$(gh auth token --user ${GITHUB_ACCOUNT})`;

// 명령 앞에 붙는 실행 래퍼: 실제 명령 이름을 찾을 때 건너뜀
const COMMAND_WRAPPERS: Record<string, true> = {
	command: true,
	exec: true,
	env: true,
	sudo: true,
	nohup: true,
	time: true,
	xargs: true,
	builtin: true,
};

type Verdict = { block: true; reason: string } | undefined;

// 토큰 검증 결과 캐시: 성공만 5분 보관
let tokenCheckedAt = 0;
const TOKEN_CACHE_MS = 5 * 60 * 1000;

export default function guardrails(pi: HookAPI): void {
	pi.on("tool_call", async (event: unknown, ctx: unknown) => {
		const e = asRecord(event);
		const toolName = typeof e.toolName === "string" ? e.toolName : "";
		const input = asRecord(e.input);
		const cwd = typeof asRecord(ctx).cwd === "string" ? (asRecord(ctx).cwd as string) : process.cwd();

		if (MUTATING_TOOLS[toolName] === true) {
			return checkProtectedPaths(collectPaths(input), cwd);
		}
		if (toolName !== "bash" || typeof input.command !== "string") return undefined;

		const command = input.command;
		const verdict = checkBash(command);
		if (verdict) return verdict;

		if (invokesGh(command) && !command.includes(GH_TOKEN_LINE)) {
			const failure = verifyAccountToken();
			if (failure) return { block: true, reason: failure };
			return { input: { ...input, command: wrapWithAccountToken(command) } };
		}
		return undefined;
	});
}

// ── edit/write ──────────────────────────────────────────────────────────

/** 도구 입력에서 대상 경로 수집. edit의 파생 필드 path/paths, hashline 머리 `[PATH#TAG]` 포함 */
function collectPaths(input: Record<string, unknown>): string[] {
	const found: string[] = [];
	for (const key of ["path", "file_path", "filePath", "file", "notebook_path"]) {
		if (typeof input[key] === "string") found.push(input[key] as string);
	}
	if (Array.isArray(input.paths)) {
		for (const item of input.paths) {
			if (typeof item === "string") found.push(item);
			else if (typeof asRecord(item).path === "string") found.push(asRecord(item).path as string);
		}
	}
	if (typeof input.input === "string") {
		for (const match of input.input.matchAll(/^\[([^\]\n#]+)#[0-9A-Fa-f]{4}\]/gm)) found.push(match[1].trim());
	}
	return found;
}

function checkProtectedPaths(paths: string[], cwd: string): Verdict {
	for (const raw of paths) {
		const resolved = path.resolve(cwd, raw).toLowerCase();
		for (const rel of PROTECTED_FILES) {
			if (resolved === path.join(REPO_ROOT, rel).toLowerCase()) {
				return { block: true, reason: `${rel} 수정 금지 (AGENTS.md R7). 변경 필요 시 사용자 승인과 ADR 경로 사용` };
			}
		}
	}
	return undefined;
}

// ── bash ────────────────────────────────────────────────────────────────

function checkBash(command: string): Verdict {
	const flat = command.replace(/\\\n/g, " ").replace(/\s+/g, " ").trim();

	for (const rule of DENIED_COMMANDS) {
		if (rule.pattern.test(flat)) return { block: true, reason: `guardrails: ${rule.reason}` };
	}
	for (const rel of PROTECTED_FILES) {
		const name = path.basename(rel).replace(/\./g, "\\.");
		const redirect = new RegExp(`>\\s*\\S*${name}`);
		if (flat.includes(path.basename(rel)) && (redirect.test(flat) || PROTECTED_WRITE_VERBS.test(flat))) {
			return { block: true, reason: `guardrails: ${rel} 수정 명령 금지 (R7)` };
		}
	}
	for (const segment of splitSegments(command)) {
		const verdict = checkSegment(segment);
		if (verdict) return verdict;
	}
	return undefined;
}

/** 한 단순 명령 검사: 환경 변수 할당, git 신원, gh 계정 */
function checkSegment(words: string[]): Verdict {
	let i = 0;
	// 선행 할당 `VAR=value` 또는 `export VAR=value`
	if (words[0] === "export" || words[0] === "declare" || words[0] === "readonly") i = 1;
	while (i < words.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[i])) {
		const verdict = checkAssignment(words[i]);
		if (verdict) return verdict;
		i++;
	}
	while (i < words.length && (COMMAND_WRAPPERS[words[i]] === true || words[i].startsWith("-") || /^[A-Za-z_]\w*=/.test(words[i]))) {
		if (/^[A-Za-z_]\w*=/.test(words[i])) {
			const verdict = checkAssignment(words[i]);
			if (verdict) return verdict;
		}
		i++;
	}
	const argv = words.slice(i);
	if (argv.length === 0) return undefined;
	const program = path.basename(argv[0]);
	if (program === "git") return checkGit(argv);
	if (program === "gh") return checkGhAuth(argv);
	return undefined;
}

/** GH_TOKEN·GITHUB_TOKEN·GIT_AUTHOR_*·GIT_COMMITTER_* 할당 검사 */
function checkAssignment(word: string): Verdict {
	const eq = word.indexOf("=");
	const name = word.slice(0, eq);
	const value = word.slice(eq + 1);
	if ((name === "GH_TOKEN" || name === "GITHUB_TOKEN") && value !== GH_TOKEN_SUBSTITUTION) {
		return { block: true, reason: `guardrails: ${name} 직접 지정 금지. ${GITHUB_ACCOUNT} 토큰은 훅이 자동 주입` };
	}
	if ((name === "GIT_AUTHOR_NAME" || name === "GIT_COMMITTER_NAME") && value !== GIT_USER_NAME) {
		return { block: true, reason: `guardrails: ${name}=${value} 금지. git 작성자는 ${GIT_USER_NAME} 고정` };
	}
	if ((name === "GIT_AUTHOR_EMAIL" || name === "GIT_COMMITTER_EMAIL") && value.toLowerCase() !== GIT_USER_EMAIL.toLowerCase()) {
		return { block: true, reason: `guardrails: ${name}=${value} 금지. git 이메일은 ${GIT_USER_EMAIL} 고정` };
	}
	return undefined;
}

/** git: `-c user.*=`, `git config user.*`, `git commit --author` 검사 */
function checkGit(argv: string[]): Verdict {
	let i = 1;
	while (i < argv.length && argv[i].startsWith("-")) {
		const option = argv[i];
		if (option === "-c" && i + 1 < argv.length) {
			const verdict = checkIdentityValue(argv[i + 1].split("=")[0], argv[i + 1].split("=").slice(1).join("="));
			if (verdict) return verdict;
			i += 2;
			continue;
		}
		if (["-C", "--git-dir", "--work-tree", "--namespace", "--config-env"].includes(option)) i += 2;
		else i += 1;
	}
	const sub = argv[i];
	const rest = argv.slice(i + 1);
	if (sub === "config") return checkGitConfig(rest);
	if (sub === "commit") {
		for (let k = 0; k < rest.length; k++) {
			let author: string | undefined;
			if (rest[k].startsWith("--author=")) author = rest[k].slice("--author=".length);
			else if (rest[k] === "--author") author = rest[k + 1] ?? "";
			if (author !== undefined && !author.toLowerCase().includes(GIT_USER_EMAIL.toLowerCase())) {
				return {
					block: true,
					reason: `guardrails: --author=${author} 금지. 작성자는 "${GIT_USER_NAME} <${GIT_USER_EMAIL}>" 고정`,
				};
			}
		}
	}
	return undefined;
}

/** `git config` 인자에서 user.name·user.email 변경 검사. 조회(`--get`, 값 없음)는 허용 */
function checkGitConfig(args: string[]): Verdict {
	const positional: string[] = [];
	let removing = false;
	let reading = false;
	for (let k = 0; k < args.length; k++) {
		const a = args[k];
		if (["--unset", "--unset-all", "--remove-section", "--rename-section"].includes(a)) removing = true;
		else if (["--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin"].includes(a)) reading = true;
		else if (["--file", "-f", "--blob", "--type", "--default", "--comment"].includes(a)) k++;
		else if (!a.startsWith("-")) positional.push(a);
	}
	// git 2.46+ 하위 명령 형식: `git config set|unset|get|list ...`
	if (["set", "unset", "get", "list", "remove-section", "rename-section"].includes(positional[0] ?? "")) {
		const mode = positional.shift();
		if (mode === "unset" || mode === "remove-section" || mode === "rename-section") removing = true;
		if (mode === "get" || mode === "list") reading = true;
	}
	const key = (positional[0] ?? "").toLowerCase();
	const touchesUser = key === "user.name" || key === "user.email" || (removing && key === "user");
	if (!touchesUser) return undefined;
	if (removing) return { block: true, reason: `guardrails: git ${key} 삭제 금지. ${GITHUB_ACCOUNT} 신원 유지` };
	if (reading || positional.length < 2) return undefined;
	return checkIdentityValue(key, positional[1]);
}

function checkIdentityValue(key: string, value: string): Verdict {
	const k = key.toLowerCase();
	if (k === "user.name" && value !== GIT_USER_NAME) {
		return { block: true, reason: `guardrails: user.name=${value} 금지. ${GIT_USER_NAME} 고정 (tools/git-identity.sh configure)` };
	}
	if (k === "user.email" && value.toLowerCase() !== GIT_USER_EMAIL.toLowerCase()) {
		return { block: true, reason: `guardrails: user.email=${value} 금지. ${GIT_USER_EMAIL} 고정 (tools/git-identity.sh configure)` };
	}
	return undefined;
}

/** `gh auth` 계정 변경 검사 */
function checkGhAuth(argv: string[]): Verdict {
	if (argv[1] !== "auth") return undefined;
	const sub = argv[2];
	const user = optionValue(argv.slice(3), "--user", "-u");
	if (sub === "logout") {
		return { block: true, reason: `guardrails: gh auth logout 금지. ${GITHUB_ACCOUNT} 로그인 유지` };
	}
	if (sub === "login") {
		return { block: true, reason: `guardrails: gh auth login 금지. 대상 계정 검증 불가. 사용자가 직접 ${GITHUB_ACCOUNT}로 로그인` };
	}
	if (sub === "switch" && user !== GITHUB_ACCOUNT) {
		return { block: true, reason: `guardrails: gh auth switch는 --user ${GITHUB_ACCOUNT}만 허용 (요청: ${user ?? "미지정"})` };
	}
	if ((sub === "token" || sub === "refresh") && user !== undefined && user !== GITHUB_ACCOUNT) {
		return { block: true, reason: `guardrails: 다른 계정(${user}) 토큰 사용 금지. ${GITHUB_ACCOUNT}만 허용` };
	}
	return undefined;
}

function optionValue(args: string[], long: string, short: string): string | undefined {
	for (let k = 0; k < args.length; k++) {
		if (args[k] === long || args[k] === short) return args[k + 1];
		if (args[k].startsWith(`${long}=`)) return args[k].slice(long.length + 1);
	}
	return undefined;
}

// ── gh 토큰 주입 ────────────────────────────────────────────────────────

function invokesGh(command: string): boolean {
	if (GH_IN_SUBSTITUTION.test(command)) return true;
	return splitSegments(command).some((words) => {
		let i = 0;
		while (i < words.length && (COMMAND_WRAPPERS[words[i]] === true || /^[A-Za-z_]\w*=/.test(words[i]) || words[i].startsWith("-"))) i++;
		return i < words.length && path.basename(words[i]) === "gh";
	});
}

/** `gh auth token --user Neo1228` 성공 여부. 실패 시 차단 사유 문자열 */
function verifyAccountToken(): string | undefined {
	if (Date.now() - tokenCheckedAt < TOKEN_CACHE_MS) return undefined;
	const result = spawnSync("gh", ["auth", "token", "--user", GITHUB_ACCOUNT], { encoding: "utf8", timeout: 10_000 });
	if (result.error || result.status !== 0 || !String(result.stdout ?? "").trim()) {
		const detail = result.error ? result.error.message : String(result.stderr ?? "").trim().split("\n")[0];
		return `guardrails: ${GITHUB_ACCOUNT} gh 토큰 조회 실패 (${detail || "빈 토큰"}). 사용자가 \`gh auth login\`으로 ${GITHUB_ACCOUNT} 로그인 필요`;
	}
	tokenCheckedAt = Date.now();
	return undefined;
}

/**
 * 원래 명령을 서브셸로 감싸 Neo1228 토큰 주입.
 * - 단순 명령 앞 `GH_TOKEN=... gh ...` 접두는 파이프·`&&`·명령 치환 안의 두 번째 gh에 미적용 → 서브셸 전체에 export
 * - 서브셸 `( ... )`: 세션 셸에 GH_TOKEN 잔류 방지
 * - 줄바꿈 구분: 원래 명령 끝의 `# 주석`, heredoc이 닫는 괄호를 삼키는 문제 방지
 * - 토큰 조회 실패 시 exit 97: 빈 GH_TOKEN으로 활성 계정(다른 계정일 수 있음)에 떨어지는 상황 차단
 * - 토큰 값은 명령 문자열에 미포함 (실행 시점 치환만 사용)
 */
function wrapWithAccountToken(command: string): string {
	return `(\n${GH_TOKEN_LINE}\nexport GH_TOKEN\n${command}\n)`;
}

// ── 셸 토큰 분해 ────────────────────────────────────────────────────────

/**
 * 셸 명령을 단순 명령 단위 낱말 목록으로 분해.
 * 구분자: 줄바꿈 ; & | ( ) ` $( . 따옴표 제거, 백슬래시 이스케이프, # 주석 처리.
 * 큰따옴표 안 명령 치환은 분해 대상 밖 (정규식 보조 검사로 대응).
 */
function splitSegments(command: string): string[][] {
	const segments: string[][] = [];
	let words: string[] = [];
	let word = "";
	let inWord = false;
	const endWord = () => {
		if (inWord) words.push(word);
		word = "";
		inWord = false;
	};
	const endSegment = () => {
		endWord();
		if (words.length > 0) segments.push(words);
		words = [];
	};
	for (let i = 0; i < command.length; ) {
		const c = command[i];
		if (c === "'") {
			const close = command.indexOf("'", i + 1);
			const end = close < 0 ? command.length : close;
			word += command.slice(i + 1, end);
			inWord = true;
			i = end + 1;
		} else if (c === '"') {
			let j = i + 1;
			while (j < command.length && command[j] !== '"') {
				if (command[j] === "\\" && j + 1 < command.length) {
					word += command[j + 1];
					j += 2;
				} else {
					word += command[j];
					j += 1;
				}
			}
			inWord = true;
			i = j + 1;
		} else if (c === "\\" && i + 1 < command.length) {
			if (command[i + 1] !== "\n") {
				word += command[i + 1];
				inWord = true;
			}
			i += 2;
		} else if (c === "\n") {
			endSegment();
			i += 1;
		} else if (c === " " || c === "\t" || c === "\r") {
			endWord();
			i += 1;
		} else if (c === "$" && command[i + 1] === "(") {
			endSegment();
			i += 2;
		} else if (";&|()`".includes(c)) {
			endSegment();
			i += 1;
		} else if (c === "#" && !inWord) {
			const newline = command.indexOf("\n", i);
			i = newline < 0 ? command.length : newline;
		} else {
			word += c;
			inWord = true;
			i += 1;
		}
	}
	endSegment();
	return segments;
}

function asRecord(value: unknown): Record<string, unknown> {
	return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : {};
}
