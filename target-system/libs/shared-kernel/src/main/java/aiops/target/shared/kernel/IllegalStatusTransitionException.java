package aiops.target.shared.kernel;

import java.io.Serial;
import java.util.Objects;
import java.util.Optional;

/**
 * 상태 enum의 전이 표 밖 전이 시도 (design-conventions §4).
 *
 * <p>엔티티 식별자를 모르는 위치(상태 enum 자체)에서는 식별자 없이 생성 가능.
 */
public final class IllegalStatusTransitionException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final String entity;
    private final String entityId;
    private final Enum<?> from;
    private final Enum<?> to;

    public IllegalStatusTransitionException(String entity, String entityId, Enum<?> from, Enum<?> to) {
        super(describe(entity, entityId, from, to));
        this.entity = entity;
        this.entityId = entityId;
        this.from = from;
        this.to = to;
    }

    public IllegalStatusTransitionException(String entity, Enum<?> from, Enum<?> to) {
        this(entity, null, from, to);
    }

    public String entity() {
        return entity;
    }

    public Optional<String> entityId() {
        return Optional.ofNullable(entityId);
    }

    public Enum<?> from() {
        return from;
    }

    public Enum<?> to() {
        return to;
    }

    private static String describe(String entity, String entityId, Enum<?> from, Enum<?> to) {
        Objects.requireNonNull(entity, "entity must not be null");
        Objects.requireNonNull(from, "from must not be null");
        Objects.requireNonNull(to, "to must not be null");
        String target = entityId == null ? entity : entity + " " + entityId;
        return target + ": status transition " + from.name() + " -> " + to.name() + " is not allowed";
    }
}
