package aiops.target.toolruntime.mcp.client;

/** MCP 세션 만료(404). 읽기 전용 요청은 재초기화 후 1회 재시도한다. */
public class McpSessionExpiredException extends IllegalStateException {

    private static final long serialVersionUID = 1L;

    public McpSessionExpiredException(String method) {
        super("MCP session expired during " + method);
    }
}
