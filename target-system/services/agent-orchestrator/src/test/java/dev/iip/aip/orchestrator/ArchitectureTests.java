package dev.iip.aip.orchestrator;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.junit.ArchTests;
import dev.iip.aip.architecture.AipArchitectureRules;

@AnalyzeClasses(packagesOf = AgentOrchestratorApplication.class, importOptions = ImportOption.DoNotIncludeTests.class)
class ArchitectureTests {

    @ArchTest
    static final ArchTests aipRules = ArchTests.in(AipArchitectureRules.class);
}
