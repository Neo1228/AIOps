package dev.iip.aip.usage;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.junit.ArchTests;
import dev.iip.aip.architecture.AipArchitectureRules;

@AnalyzeClasses(packagesOf = UsageServiceApplication.class, importOptions = ImportOption.DoNotIncludeTests.class)
class ArchitectureTests {

    @ArchTest
    static final ArchTests aipRules = ArchTests.in(AipArchitectureRules.class);
}
