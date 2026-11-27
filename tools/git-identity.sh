#!/usr/bin/env bash
# GitHub 계정·git 작성자 고정 (Neo1228)
#
#   tools/git-identity.sh configure              저장소 로컬 git 신원·자격 증명 사용자·훅 경로 설정
#   tools/git-identity.sh check                  저장소 로컬 신원 확인 (불일치 시 실패)
#   tools/git-identity.sh check-push <remote-url> push 대상 소유자와 gh 토큰 확인
set -euo pipefail

readonly GITHUB_ACCOUNT="Neo1228"
readonly GIT_USER_NAME="Neo1228"
readonly GIT_USER_EMAIL="162654709+Neo1228@users.noreply.github.com"

fail() {
	echo "git-identity: $*" >&2
	exit 1
}

require_repo() {
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		fail "git 저장소가 아님 ($(pwd)). 'git init' 뒤 'tools/git-identity.sh configure' 실행 필요"
	fi
	cd "$(git rev-parse --show-toplevel)"
}

cmd_configure() {
	require_repo
	git config --local user.name "${GIT_USER_NAME}"
	git config --local user.email "${GIT_USER_EMAIL}"
	git config --local credential.https://github.com.username "${GITHUB_ACCOUNT}"
	git config --local core.hooksPath .githooks
	echo "git-identity: 설정 완료 — ${GIT_USER_NAME} <${GIT_USER_EMAIL}>, credential 사용자 ${GITHUB_ACCOUNT}, hooksPath .githooks"
}

cmd_check() {
	require_repo
	local name email
	name="$(git config user.name || true)"
	email="$(git config user.email || true)"
	if [[ "${name}" != "${GIT_USER_NAME}" || "${email}" != "${GIT_USER_EMAIL}" ]]; then
		fail "git 신원 불일치: 현재 '${name:-미설정} <${email:-미설정}>', 기대 '${GIT_USER_NAME} <${GIT_USER_EMAIL}>'. 'tools/git-identity.sh configure' 실행 필요"
	fi
	# 커밋 시점 환경 변수 덮어쓰기 확인
	local var value
	for var in GIT_AUTHOR_NAME GIT_COMMITTER_NAME; do
		value="${!var:-}"
		if [[ -n "${value}" && "${value}" != "${GIT_USER_NAME}" ]]; then
			fail "${var}='${value}' 설정 감지. ${GIT_USER_NAME} 외 작성자 금지"
		fi
	done
	for var in GIT_AUTHOR_EMAIL GIT_COMMITTER_EMAIL; do
		value="${!var:-}"
		if [[ -n "${value}" && "${value}" != "${GIT_USER_EMAIL}" ]]; then
			fail "${var}='${value}' 설정 감지. ${GIT_USER_EMAIL} 외 이메일 금지"
		fi
	done
	echo "git-identity: 확인 완료 — ${GIT_USER_NAME} <${GIT_USER_EMAIL}>"
}

# 원격 URL에서 GitHub 소유자 추출: https://github.com/<owner>/..., git@github.com:<owner>/..., ssh://git@github.com/<owner>/...
remote_owner() {
	local url="$1"
	if [[ "${url}" =~ ^(https://([^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+)/ ]]; then
		echo "${BASH_REMATCH[3]}"
	fi
}

cmd_check_push() {
	local url="${1:-}"
	[[ -n "${url}" ]] || fail "사용법: tools/git-identity.sh check-push <remote-url>"
	local owner
	owner="$(remote_owner "${url}")"
	[[ -n "${owner}" ]] || fail "GitHub 원격이 아님 또는 해석 불가: ${url}. push 대상은 github.com/${GITHUB_ACCOUNT}/* 한정"
	if [[ "$(printf %s "${owner}" | tr "[:upper:]" "[:lower:]")" != "$(printf %s "${GITHUB_ACCOUNT}" | tr "[:upper:]" "[:lower:]")" ]]; then
		fail "push 대상 소유자 '${owner}' ≠ ${GITHUB_ACCOUNT}. ${GITHUB_ACCOUNT} 소유 저장소만 허용"
	fi
	command -v gh >/dev/null 2>&1 || fail "gh CLI 부재. ${GITHUB_ACCOUNT} 토큰 확인 불가"
	if ! gh auth token --user "${GITHUB_ACCOUNT}" >/dev/null 2>&1; then
		fail "gh에 ${GITHUB_ACCOUNT} 로그인 정보 부재. 사용자가 직접 'gh auth login' 실행 필요"
	fi
	echo "git-identity: push 대상 확인 완료 — ${owner}"
}

case "${1:-}" in
configure) cmd_configure ;;
check) cmd_check ;;
check-push)
	shift
	cmd_check_push "${1:-}"
	;;
*)
	echo "사용법: tools/git-identity.sh {configure|check|check-push <remote-url>}" >&2
	exit 2
	;;
esac
