package aiops.target.chat.openai.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** OpenAI 호환 모델 목록. */
public record ModelListResponse(String object, List<Model> data) {

    public record Model(
            String id,
            String object,
            @JsonProperty("owned_by") String ownedBy) {}
}
