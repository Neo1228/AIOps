package aiops.target.toolruntime.knowledge.infrastructure;

import aiops.target.toolruntime.knowledge.domain.KnowledgeDocument;
import aiops.target.toolruntime.knowledge.domain.KnowledgeDocumentSource;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import org.springframework.core.io.Resource;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.core.io.support.ResourcePatternResolver;

/** 클래스패스 {@code knowledge/*.md} 문서 묶음 (서비스 이미지 포함). 문서 식별자 = 파일 이름에서 {@code .md} 제외. */
public class ClasspathKnowledgeDocumentSource implements KnowledgeDocumentSource {

    /** 기본 문서 위치. */
    public static final String DEFAULT_LOCATION = "classpath*:knowledge/*.md";

    private final ResourcePatternResolver resolver = new PathMatchingResourcePatternResolver();
    private final String location;

    public ClasspathKnowledgeDocumentSource(String location) {
        this.location = location;
    }

    @Override
    public List<KnowledgeDocument> loadDocuments() {
        try {
            Resource[] resources = resolver.getResources(location);
            return Arrays.stream(resources)
                    .sorted(Comparator.comparing(Resource::getFilename))
                    .map(ClasspathKnowledgeDocumentSource::read)
                    .toList();
        } catch (IOException e) {
            throw new UncheckedIOException("failed to list knowledge documents: " + location, e);
        }
    }

    private static KnowledgeDocument read(Resource resource) {
        String filename = resource.getFilename();
        String documentId = filename.substring(0, filename.length() - ".md".length());
        try (InputStream in = resource.getInputStream()) {
            return KnowledgeDocument.parse(documentId, new String(in.readAllBytes(), StandardCharsets.UTF_8));
        } catch (IOException e) {
            throw new UncheckedIOException("failed to read knowledge document: " + filename, e);
        }
    }
}
