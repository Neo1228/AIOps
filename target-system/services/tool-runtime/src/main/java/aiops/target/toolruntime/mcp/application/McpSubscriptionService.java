package aiops.target.toolruntime.mcp.application;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * MCP 리소스 구독 상태. 현재 리소스는 정적 문서이므로 변경 알림은 보내지 않고 구독만 수락한다.
 *
 * <p>변경 알림이 필요해지면 {@code notifications/resources/updated} 스트림을 추가한다.
 */
public final class McpSubscriptionService {

    private final Set<String> subscriptions = ConcurrentHashMap.newKeySet();

    public void subscribe(String uri) {
        subscriptions.add(uri);
    }

    public void unsubscribe(String uri) {
        subscriptions.remove(uri);
    }

    public boolean subscribed(String uri) {
        return subscriptions.contains(uri);
    }

    public int size() {
        return subscriptions.size();
    }
}
