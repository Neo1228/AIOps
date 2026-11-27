package aiops.target.usage.quota.domain;

import aiops.target.shared.kernel.WorkspaceId;
import java.io.Serial;

/** 쿼터 미등록 워크스페이스. */
public final class WorkspaceNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient WorkspaceId workspaceId;

    public WorkspaceNotFoundException(WorkspaceId workspaceId) {
        super("workspace " + workspaceId + " not found");
        this.workspaceId = workspaceId;
    }

    public WorkspaceId workspaceId() {
        return workspaceId;
    }
}
