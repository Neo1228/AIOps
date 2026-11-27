package aiops.target.toolruntime.knowledge.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.groups.Tuple.tuple;

import java.util.List;
import org.junit.jupiter.api.Test;

class KnowledgeIndexTests {

    private final KnowledgeDocument quota = KnowledgeDocument.parse("quota", """
            # Quota policy

            ## Reservation

            A run reserves tokens before a model call.
            Reservations expire after five minutes.

            ## Quota exceeded

            A reservation larger than the remaining quota is rejected with QUOTA_EXCEEDED.
            """);

    private final KnowledgeDocument models = KnowledgeDocument.parse("models", """
            # Model aliases

            | Alias | Model |
            | --- | --- |
            | aiops-chat-small | qwen2.5:1.5b |
            """);

    private final KnowledgeDocument timeouts = KnowledgeDocument.parse("timeouts", """
            # Timeouts

            ## Model calls

            A model call times out after ten seconds.
            """);

    private final KnowledgeIndex index = KnowledgeIndex.build(List.of(timeouts, quota, models));

    @Test
    void parsesTitleSectionsAndSkipsTableDelimiterRows() {
        assertThat(quota.title()).isEqualTo("Quota policy");
        assertThat(quota.sections())
                .extracting(KnowledgeSection::heading)
                .containsExactly("Reservation", "Quota exceeded");
        assertThat(models.sections()).singleElement().satisfies(section -> {
            assertThat(section.heading()).isEqualTo("Model aliases");
            assertThat(section.lines()).containsExactly("| Alias | Model |", "| aiops-chat-small | qwen2.5:1.5b |");
        });
        assertThat(index.sectionCount()).isEqualTo(4);
    }

    @Test
    void ranksSectionWithMoreMatchingTermsFirst() {
        List<SearchHit> hits = index.search("quota exceeded", 10);

        assertThat(hits)
                .extracting(SearchHit::documentId, SearchHit::section)
                .containsExactly(tuple("quota", "Quota exceeded"), tuple("quota", "Reservation"));
        assertThat(hits.get(0).score()).isGreaterThan(hits.get(1).score());
        assertThat(hits.get(0).snippet())
                .isEqualTo("A reservation larger than the remaining quota is rejected with QUOTA_EXCEEDED.");
    }

    @Test
    void breaksScoreTiesByDocumentIdThenSectionOrder() {
        KnowledgeDocument beta = KnowledgeDocument.parse("beta", "# Beta\n\nshared term\n");
        KnowledgeDocument alpha = KnowledgeDocument.parse("alpha", "# Alpha\n\nshared term\n");
        KnowledgeIndex tied = KnowledgeIndex.build(List.of(beta, alpha));

        List<SearchHit> hits = tied.search("shared", 10);

        assertThat(hits).extracting(SearchHit::documentId).containsExactly("alpha", "beta");
        assertThat(hits.get(0).score()).isEqualByComparingTo(hits.get(1).score());
    }

    @Test
    void returnsSameResultsForRepeatedQueriesAndIndexOrder() {
        KnowledgeIndex reordered = KnowledgeIndex.build(List.of(models, quota, timeouts));

        List<SearchHit> first = index.search("model call timeout", 3);

        assertThat(index.search("model call timeout", 3)).isEqualTo(first);
        assertThat(reordered.search("model call timeout", 3)).isEqualTo(first);
        assertThat(first.getFirst().documentId()).isEqualTo("timeouts");
    }

    @Test
    void matchesTokensCaseInsensitivelyAcrossPunctuation() {
        assertThat(index.search("AIOPS-Chat-Small?", 1)).singleElement().satisfies(hit -> {
            assertThat(hit.documentId()).isEqualTo("models");
            assertThat(hit.snippet()).isEqualTo("aiops-chat-small | qwen2.5:1.5b");
        });
    }

    @Test
    void returnsNothingForStopWordsOrUnknownTerms() {
        assertThat(index.search("what is the", 3)).isEmpty();
        assertThat(index.search("kubernetes", 3)).isEmpty();
    }

    @Test
    void limitsResultsToTopK() {
        assertThat(index.search("model quota reservation timeouts", 2)).hasSize(2);
        assertThatThrownBy(() -> index.search("quota", 0)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void truncatesLongSnippets() {
        String longLine = "keyword " + "x".repeat(400);
        KnowledgeIndex single = KnowledgeIndex.build(List.of(KnowledgeDocument.parse("long", "# Long\n\n" + longLine)));

        String snippet = single.search("keyword", 1).getFirst().snippet();

        assertThat(snippet).hasSize(KnowledgeIndex.SNIPPET_MAX_LENGTH).endsWith("...");
    }

    @Test
    void rejectsDocumentsWithoutTitleOrDuplicateIds() {
        assertThatThrownBy(() -> KnowledgeDocument.parse("untitled", "no heading"))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> KnowledgeIndex.build(List.of(quota, quota)))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
