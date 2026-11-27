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

class AipArchitectureRulesTests {

    private static JavaClasses importPackage(String suffix) {
        return new ClassFileImporter().importPackages(AipArchitectureRules.BASE_PACKAGE + "." + suffix);
    }

    @Test
    void acceptsConformingFeatureStructure() {
        JavaClasses classes = importPackage("conforming");

        assertThat(classes).isNotEmpty();
        assertThatCode(() -> AipArchitectureRules.all().check(classes)).doesNotThrowAnyException();
    }

    @Test
    void acceptsEmptyPackage() {
        JavaClasses classes = importPackage("absent");

        assertThatCode(() -> AipArchitectureRules.all().check(classes)).doesNotThrowAnyException();
    }

    static Stream<Arguments> violations() {
        return Stream.of(
                Arguments.of("layerviolation", AipArchitectureRules.LAYER_DEPENDENCIES),
                Arguments.of("frameworkdomain", AipArchitectureRules.DOMAIN_IS_FRAMEWORK_FREE),
                Arguments.of("naming", AipArchitectureRules.NO_VAGUE_CLASS_NAMES),
                Arguments.of("prefixnaming", AipArchitectureRules.NO_VAGUE_CLASS_NAMES),
                Arguments.of("interfacenaming", AipArchitectureRules.NO_I_PREFIXED_INTERFACES),
                Arguments.of("catchall", AipArchitectureRules.NO_CATCH_ALL_PACKAGES),
                Arguments.of("target.cycle", AipArchitectureRules.NO_CYCLES_BETWEEN_FEATURES),
                Arguments.of("crossinfra", AipArchitectureRules.NO_ACCESS_TO_OTHER_FEATURE_INFRASTRUCTURE));
    }

    @ParameterizedTest(name = "{0}")
    @MethodSource("violations")
    void detectsViolation(String fixturePackage, ArchRule rule) {
        JavaClasses classes = importPackage(fixturePackage);

        assertThat(classes).isNotEmpty();
        assertThat(rule.evaluate(classes).hasViolation()).isTrue();
    }

    @Test
    void derivesFeatureRootFromFirstLayerSegment() {
        assertThat(AipArchitectureRules.featureRootOf("aiops.target.usage.reservation.domain"))
                .contains("aiops.target.usage.reservation");
        assertThat(AipArchitectureRules.featureRootOf("aiops.target.usage.reservation.infrastructure.jdbc"))
                .contains("aiops.target.usage.reservation");
        assertThat(AipArchitectureRules.featureRootOf("aiops.target.usage.support")).isEmpty();
    }
}
