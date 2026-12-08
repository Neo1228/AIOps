package aiops.target.toolruntime.mcp.application;

/** MCP JSON-RPC 프로토콜 오류. HTTP 200 응답 본문의 {@code error}로 전달한다. */
public class McpProtocolException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final int code;

    public McpProtocolException(int code, String message) {
        super(message);
        this.code = code;
    }

    public int code() {
        return code;
    }
}
