package aiops.target.toolruntime.knowledge.domain;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 검색 토큰화: 소문자 변환, 문자·숫자 외 구분자 분리, 1자 토큰과 영어 불용어 제거, 복수형 어미 정규화.
 *
 * <p>어미 정규화: Harman S-stemmer 규칙 (Harman 1991, "How effective is suffixing?"). {@code -ies → -y}, {@code -es → -e},
 * {@code -s} 제거. 예외 어미 {@code -aies, -eies, -aes, -ees, -oes, -us, -ss}.
 */
final class Tokenizer {

    private static final Pattern SEPARATOR = Pattern.compile("[^\\p{L}\\p{N}]+");

    private static final Set<String> STOP_WORDS = Set.of(
            "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from", "has", "have", "how",
            "i", "if", "in", "is", "it", "its", "my", "not", "of", "on", "or", "so", "than", "that", "the", "their",
            "then", "there", "these", "this", "to", "was", "we", "what", "when", "which", "who", "why", "will", "with");

    private Tokenizer() {}

    static String stem(String token) {
        if (token.length() <= 3) {
            return token;
        }
        if (token.endsWith("ies") && !token.endsWith("aies") && !token.endsWith("eies")) {
            return token.substring(0, token.length() - 3) + "y";
        }
        if (token.endsWith("es") && !token.endsWith("aes") && !token.endsWith("ees") && !token.endsWith("oes")) {
            return token.substring(0, token.length() - 1);
        }
        if (token.endsWith("s") && !token.endsWith("us") && !token.endsWith("ss")) {
            return token.substring(0, token.length() - 1);
        }
        return token;
    }

    static List<String> tokenize(String text) {
        List<String> tokens = new ArrayList<>();
        for (String token : SEPARATOR.split(text.toLowerCase(Locale.ROOT))) {
            if (token.length() > 1 && !STOP_WORDS.contains(token)) {
                tokens.add(stem(token));
            }
        }
        return tokens;
    }
}
