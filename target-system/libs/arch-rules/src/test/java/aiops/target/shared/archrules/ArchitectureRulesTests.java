package aiops.target.shared.archrules;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.lang.ArchRule;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;

class ArchitectureRulesTests {

    private static JavaClasses importPackage(String suffix) {
        return new ClassFileImporter().importPackages(ArchitectureRules.BASE_PACKAGE + "." + suffix);
    }

    @Test
    void acceptsConformingFeatureStructure() {
        JavaClasses classes = importPackage("conforming");

        assertThat(classes).isNotEmpty();
        assertThatCode(() -> ArchitectureRules.all().check(classes)).doesNotThrowAnyException();
    }

    @Test
    void acceptsEmptyPackage() {
        JavaClasses classes = importPackage("absent");

        assertThatCode(() -> ArchitectureRules.all().check(classes)).doesNotThrowAnyException();
    }

    static Stream<Arguments> violations() {
        return Stream.of(
                Arguments.of("layerviolation", ArchitectureRules.LAYER_DEPENDENCIES),
                Arguments.of("frameworkdomain", ArchitectureRules.DOMAIN_IS_FRAMEWORK_FREE),
                Arguments.of("naming", ArchitectureRules.NO_VAGUE_CLASS_NAMES),
                Arguments.of("prefixnaming", ArchitectureRules.NO_VAGUE_CLASS_NAMES),
                Arguments.of("interfacenaming", ArchitectureRules.NO_I_PREFIXED_INTERFACES),
                Arguments.of("catchall", ArchitectureRules.NO_CATCH_ALL_PACKAGES),
                Arguments.of("target.cycle", ArchitectureRules.NO_CYCLES_BETWEEN_FEATURES),
                Arguments.of("crossinfra", ArchitectureRules.NO_ACCESS_TO_OTHER_FEATURE_INFRASTRUCTURE),
                Arguments.of(
                        "target.crossservice", ArchitectureRules.DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN),
                Arguments.of("target.webleak", ArchitectureRules.DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN),
                Arguments.of(
                        "target.ssmleak", ArchitectureRules.DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN));
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("violations")
    void detectsViolation(String fixturePackage, ArchRule rule) {
        JavaClasses classes = importPackage(fixturePackage);

        assertThat(classes).isNotEmpty();
        assertThat(rule.evaluate(classes).hasViolation()).isTrue();
    }

    @Test
    void acceptsDomainDependencyOnKernelAndOnSameServiceOtherFeature() {
        JavaClasses kernel = importPackage("target.kernelok");
        JavaClasses sameService = importPackage("target.billingsvc");

        assertThat(kernel).isNotEmpty();
        assertThat(sameService).isNotEmpty();
        assertThatCode(() -> ArchitectureRules.DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN.check(kernel))
                .doesNotThrowAnyException();
        assertThatCode(() -> ArchitectureRules.DOMAIN_DEPENDS_ONLY_ON_KERNEL_AND_SAME_SERVICE_DOMAIN.check(sameService))
                .doesNotThrowAnyException();
    }

    @Test
    void allowsOnlyJavaKernelAndSameServiceDomainInDomain() {
        String origin = "aiops.target.billing.invoice.domain";

        assertThat(ArchitectureRules.isAllowedDomainDependency("java.util", origin))
                .isTrue();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.shared.kernel", origin))
                .isTrue();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.shared.kernel.sub", origin))
                .isTrue();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.billing.quota.domain", origin))
                .isTrue();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.billing.quota.infrastructure", origin))
                .isFalse();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.order.order.domain", origin))
                .isFalse();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.shared.web", origin))
                .isFalse();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.shared.ssm", origin))
                .isFalse();
        assertThat(ArchitectureRules.isAllowedDomainDependency("aiops.target.shared.kernelx", origin))
                .isFalse();
    }

    @Test
    void derivesFeatureRootFromFirstLayerSegment() {
        assertThat(ArchitectureRules.featureRootOf("aiops.target.usage.reservation.domain"))
                .contains("aiops.target.usage.reservation");
        assertThat(ArchitectureRules.featureRootOf("aiops.target.usage.reservation.infrastructure.jdbc"))
                .contains("aiops.target.usage.reservation");
        assertThat(ArchitectureRules.featureRootOf("aiops.target.usage.support"))
                .isEmpty();
    }
}
