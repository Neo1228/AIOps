package aiops.target.toolruntime.knowledge.domain;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class TokenizerTests {

    @Test
    void splitsOnPunctuationAndDropsStopWordsAndSingleCharacters() {
        assertThat(Tokenizer.tokenize("What is the QUOTA_EXCEEDED code for aiops-chat-small? A 429!"))
                .containsExactly("quota", "exceeded", "code", "aiop", "chat", "small", "429");
    }

    @Test
    void normalizesPluralSuffixes() {
        assertThat(Tokenizer.tokenize("reservations expires queries status class does goes"))
                .containsExactly("reservation", "expire", "query", "status", "class", "goe");
    }

    @Test
    void keepsShortTokensUnstemmed() {
        assertThat(Tokenizer.stem("ids")).isEqualTo("ids");
        assertThat(Tokenizer.stem("timeouts")).isEqualTo("timeout");
    }
}
