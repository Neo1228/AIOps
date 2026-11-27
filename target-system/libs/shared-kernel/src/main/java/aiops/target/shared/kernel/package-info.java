/**
 * 도메인이 공유하는 값 객체와 도메인 예외. 의존성 없는 순수 Java.
 *
 * <p>도메인 패키지는 이 패키지와 {@code java.*}, 자기 기능 패키지만 의존할 수 있다 ({@code ArchitectureRules}). 웹·SSM 같은 기술 요소는
 * 여기 두지 않는다 (design-conventions §2.2).
 */
package aiops.target.shared.kernel;
