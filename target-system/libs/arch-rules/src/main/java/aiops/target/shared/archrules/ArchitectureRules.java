package aiops.target.shared.archrules;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.Architectures.layeredArchitecture;
import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;

import com.tngtech.archunit.base.DescribedPredicate;
import com.tngtech.archunit.core.domain.Dependency;
import com.tngtech.archunit.core.domain.JavaClass;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchCondition;
import com.tngtech.archunit.lang.ArchRule;
import com.tngtech.archunit.lang.CompositeArchRule;
import com.tngtech.archunit.lang.ConditionEvents;
import com.tngtech.archunit.lang.SimpleConditionEvent;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 서비스 구조 규칙 모음. 규칙의 유일한 정의 위치.
 *
 * <p>서비스 패키지 구조: {@code aiops.<service>.<feature>.(api|application|domain|infrastructure)}.
 * 빈 패키지·빈 계층에서도 통과 (규칙 대상 클래스가 아직 없는 서비스 허용).
 */
public final class ArchitectureRules {

    /** 서비스 기본 패키지. */
    public static final String BASE_PACKAGE = "aiops";

    /** 공용 커널 패키지. 도메인이 의존할 수 있는 유일한 공용 모듈 (libs/shared-kernel). */
    public static final String KERNEL_PACKAGE = "aiops.target.shared.kernel";

    private static final Set<String> LAYERS = Set.of("api", "application", "domain", "infrastructure");

    private static final Pattern FORBIDDEN_SUFFIX =
            Pattern.compile(".*(Manager|Helper|Util|Utils|Processor|Data|Info|Item|Object|Common|Impl|Wrapper)");

    private static final Pattern FORBIDDEN_PREFIX = Pattern.compile("(Base|Abstract|Common)[A-Z0-9].*");

    private static final Pattern INTERFACE_I_PREFIX = Pattern.compile("I[A-Z].*");

    /** 계층 의존 방향: api → application → domain ← infrastructure. */
    @ArchTest
    public static final ArchRule LAYER_DEPENDENCIES = layeredArchitecture()
            .consideringOnlyDependenciesInLayers()
            .withOptionalLayers(true)
            .layer("api")
            .definedBy("..api..")
            .layer("application")
            .definedBy("..application..")
            .layer("domain")
            .definedBy("..domain..")
            .layer("infrastructure")
            .definedBy("..infrastructure..")
            .whereLayer("api")
            .mayNotBeAccessedByAnyLayer()
            .whereLayer("application")
            .mayOnlyBeAccessedByLayers("api")
            .whereLayer("domain")
            .mayOnlyBeAccessedByLayers("api", "application", "infrastructure")
            .whereLayer("infrastructure")
            .mayNotBeAccessedByAnyLayer()
            .allowEmptyShould(true)
            .because("design-conventions §2.2: api → application → domain ← infrastructure");

    /** domain은 순수 Java: Spring, AWS SDK, Jackson, 서블릿 API, JDBC 의존 금지. */
    @ArchTest
    public static final ArchRule DOMAIN_IS_FRAMEWORK_FREE = noClasses()
            .that()
            .resideInAPackage("..domain..")
            .should()
            .dependOnClassesThat()
            .resideInAnyPackage(
                    "org.springframework..",
                    "software.amazon..",
                    "com.fasterxml..",
                    "tools.jackson..",
                    "jakarta.servlet..",
                    "javax.servlet..",
                    "java.sql..",
                    "javax.sql..")
            .allowEmptyShould(true)
            .because("design-conventions §2.2: domain은 순수 Java");

    /**
     * 도메인 의존 허용 목록: {@code java.*}, 공용 커널({@value #KERNEL_PACKAGE}), 같은 서비스({@code aiops.target.<svc>})의
     * domain 패키지. 다른 서비스, 공용 lib(shared.web·shared.ssm 등)의 도메인 의존은 위반 (design-conventions §2.2: 공용 lib에 도메인
     * 타입 금지, 기능 간 참조는 domain·application 경유). 허용 목록 밖 의존은 모두 위반이므로 특정 모듈을 나열하지 않는다.
     */
    @ArchTest
    public static final ArchRule DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN = classes()
            .that()
            .resideInAPackage("..domain..")
            .should(dependOnlyOnAllowedDomainPackages())
            .allowEmptyShould(true)
            .because("design-conventions §2.2: 도메인은 java.*, shared-kernel, 같은 서비스의 domain만 의존");

    /** 책임이 드러나지 않는 클래스 이름 금지 (Manager, Helper, Impl, Base…, Abstract… 등). */
    @ArchTest
    public static final ArchRule NO_VAGUE_CLASS_NAMES = noClasses()
            .should(haveSimpleNameMatching("forbidden suffix", FORBIDDEN_SUFFIX))
            .orShould(haveSimpleNameMatching("forbidden prefix", FORBIDDEN_PREFIX))
            .allowEmptyShould(true)
            .because("design-conventions §3.2: 책임이 드러나는 이름 사용");

    /** 인터페이스 I 접두사 금지. */
    @ArchTest
    public static final ArchRule NO_I_PREFIXED_INTERFACES = noClasses()
            .that()
            .areInterfaces()
            .should(haveSimpleNameMatching("I-prefixed interface name", INTERFACE_I_PREFIX))
            .allowEmptyShould(true)
            .because("design-conventions §3.3: 인터페이스 이름은 역할");

    /** common, util, helper, misc, support 패키지 금지. */
    @ArchTest
    public static final ArchRule NO_CATCH_ALL_PACKAGES = noClasses()
            .should()
            .resideInAnyPackage(
                    "..common..",
                    "..commons..",
                    "..util..",
                    "..utils..",
                    "..helper..",
                    "..helpers..",
                    "..misc..",
                    "..support..")
            .allowEmptyShould(true)
            .because("design-conventions §2.2: 설정은 config, 웹 어댑터는 web, 서비스 간 공통 기술 요소는 libs/shared-web");

    /** 기능 패키지 간 순환 의존 금지. */
    @ArchTest
    public static final ArchRule NO_CYCLES_BETWEEN_FEATURES = slices().matching(BASE_PACKAGE + ".target.*.(*)..")
            .should()
            .beFreeOfCycles()
            .allowEmptyShould(true)
            .because("design-conventions §2.2: 패키지 순환 의존 금지");

    /** 다른 기능의 infrastructure 참조 금지. */
    @ArchTest
    public static final ArchRule NO_ACCESS_TO_OTHER_FEATURE_INFRASTRUCTURE = classes()
            .that()
            .resideInAPackage("..infrastructure..")
            .should(onlyBeAccessedFromOwnFeature())
            .allowEmptyShould(true)
            .because("design-conventions §2.2: 기능 간 참조는 application·domain 경유");

    private ArchitectureRules() {}

    /** 모든 규칙의 목록. */
    public static List<ArchRule> rules() {
        return List.of(
                LAYER_DEPENDENCIES,
                DOMAIN_IS_FRAMEWORK_FREE,
                NO_VAGUE_CLASS_NAMES,
                NO_I_PREFIXED_INTERFACES,
                NO_CATCH_ALL_PACKAGES,
                NO_CYCLES_BETWEEN_FEATURES,
                NO_ACCESS_TO_OTHER_FEATURE_INFRASTRUCTURE,
                DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN);
    }

    /** 모든 규칙의 합성 규칙. JUnit 밖에서 {@code all().check(classes)} 형태로 사용. */
    public static ArchRule all() {
        List<ArchRule> rules = rules();
        CompositeArchRule composite = CompositeArchRule.of(rules.getFirst());
        for (ArchRule rule : rules.subList(1, rules.size())) {
            composite = composite.and(rule);
        }
        return composite;
    }

    /**
     * 패키지 이름의 기능 루트. 첫 계층 세그먼트(api, application, domain, infrastructure) 직전까지.
     *
     * <p>예: {@code aiops.target.usage.reservation.domain} → {@code aiops.target.usage.reservation}. 계층 밖이면 빈 값.
     */
    static Optional<String> featureRootOf(String packageName) {
        String[] segments = packageName.split("\\.");
        for (int i = 0; i < segments.length; i++) {
            if (LAYERS.contains(segments[i])) {
                return Optional.of(String.join(".", Arrays.copyOfRange(segments, 0, i)));
            }
        }
        return Optional.empty();
    }

    /**
     * 도메인 패키지({@code originPackage})가 {@code targetPackage}에 의존해도 되는지.
     * 허용: {@code java.*}, 공용 커널, 같은 서비스 루트 아래의 domain 패키지.
     */
    static boolean isAllowedDomainDependency(String targetPackage, String originPackage) {
        if (targetPackage.equals("java") || targetPackage.startsWith("java.")) {
            return true;
        }
        if (inPackage(targetPackage, KERNEL_PACKAGE)) {
            return true;
        }
        return serviceRootOf(originPackage)
                .filter(service -> inPackage(targetPackage, service))
                .filter(service -> hasDomainSegment(targetPackage))
                .isPresent();
    }

    /**
     * 서비스 루트. {@code aiops.target.<svc>.…}는 {@code aiops.target.<svc>}, 그 밖의 {@code aiops.<x>.…}는 {@code aiops.<x>}.
     * 서비스 바깥(예: {@code java.*})이면 빈 값.
     */
    static Optional<String> serviceRootOf(String packageName) {
        String[] segments = packageName.split("\\.");
        if (segments.length < 2 || !segments[0].equals(BASE_PACKAGE)) {
            return Optional.empty();
        }
        if (segments.length >= 3 && segments[1].equals("target")) {
            return Optional.of(String.join(".", Arrays.copyOfRange(segments, 0, 3)));
        }
        return Optional.of(segments[0] + "." + segments[1]);
    }

    private static boolean hasDomainSegment(String packageName) {
        return Arrays.asList(packageName.split("\\.")).contains("domain");
    }

    private static boolean inPackage(String packageName, String root) {
        return packageName.equals(root) || packageName.startsWith(root + ".");
    }

    private static ArchCondition<JavaClass> dependOnlyOnAllowedDomainPackages() {
        return new ArchCondition<>("depend only on java.*, " + KERNEL_PACKAGE + " and the same service's domain") {
            @Override
            public void check(JavaClass domainClass, ConditionEvents events) {
                String origin = domainClass.getPackageName();
                for (Dependency dependency : domainClass.getDirectDependenciesFromSelf()) {
                    JavaClass target = dependency.getTargetClass();
                    if (target.isPrimitive() || isAllowedDomainDependency(target.getPackageName(), origin)) {
                        continue;
                    }
                    events.add(SimpleConditionEvent.violated(dependency, dependency.getDescription()));
                }
            }
        };
    }

    private static ArchCondition<JavaClass> haveSimpleNameMatching(String description, Pattern pattern) {
        DescribedPredicate<JavaClass> matches = DescribedPredicate.describe(
                "simple name matching " + pattern.pattern(),
                javaClass -> pattern.matcher(javaClass.getSimpleName()).matches());
        return new ArchCondition<>("have " + description + " (" + pattern.pattern() + ")") {
            @Override
            public void check(JavaClass javaClass, ConditionEvents events) {
                boolean satisfied = matches.test(javaClass);
                events.add(new SimpleConditionEvent(
                        javaClass,
                        satisfied,
                        javaClass.getName() + (satisfied ? " has " : " does not have ") + description));
            }
        };
    }

    private static ArchCondition<JavaClass> onlyBeAccessedFromOwnFeature() {
        return new ArchCondition<>("only be accessed from classes of the same feature") {
            @Override
            public void check(JavaClass target, ConditionEvents events) {
                Optional<String> targetFeature = featureRootOf(target.getPackageName());
                for (Dependency dependency : target.getDirectDependenciesToSelf()) {
                    JavaClass origin = dependency.getOriginClass();
                    Optional<String> originFeature = featureRootOf(origin.getPackageName());
                    if (originFeature.isPresent() && !originFeature.equals(targetFeature)) {
                        events.add(SimpleConditionEvent.violated(dependency, dependency.getDescription()));
                    }
                }
            }
        };
    }
}
