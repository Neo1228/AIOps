package aiops.target.chat.conversation.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code AttachmentList}. */
public record AttachmentListResponse(@JsonProperty("items") List<AttachmentResponse> items) {}
