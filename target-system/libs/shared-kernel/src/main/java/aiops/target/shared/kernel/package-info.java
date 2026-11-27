/**
 * 서비스 간 공통 기술 값 객체와 도메인 예외 (멱등 키, 상태 전이 예외). 의존성 없는 순수 Java.
 *
 * <p>서비스 고유 도메인 타입(식별자, 값 객체)은 여기 두지 않는다. 도메인은 {@code java.*}, 이 패키지, 같은 서비스의 domain 패키지만
 * 의존할 수 있다 ({@code ArchitectureRules}, design-conventions §2.2).
 */
package aiops.target.shared.kernel;
