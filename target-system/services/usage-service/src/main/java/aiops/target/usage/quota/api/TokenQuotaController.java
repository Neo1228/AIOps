package aiops.target.usage.quota.api;

import aiops.target.usage.quota.application.TokenQuotaService;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.util.UUID;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

/** 계약 contracts/http/usage-service.openapi.yaml {@code quotas}. */
@RestController
public class TokenQuotaController {

    private final TokenQuotaService service;

    public TokenQuotaController(TokenQuotaService service) {
        this.service = service;
    }

    /** operationId {@code getTokenQuota}. */
    @GetMapping("/v1/workspaces/{workspace_id}/quota")
    public TokenQuotaResponse getTokenQuota(@PathVariable("workspace_id") UUID workspaceId) {
        return TokenQuotaResponse.from(service.getTokenQuota(new WorkspaceId(workspaceId)));
    }
}
