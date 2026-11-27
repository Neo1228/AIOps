package aiops.target.orchestrator.fixture;

import java.util.List;
import org.springframework.transaction.support.SimpleTransactionStatus;
import org.springframework.transaction.support.TransactionCallback;
import org.springframework.transaction.support.TransactionOperations;

/** 테스트 대역 트랜잭션: 콜백 예외 시 참여 저장소 상태 복원 (DB 롤백 대응). 단일 스레드 전용. */
public final class InMemoryTransactions implements TransactionOperations {

    /** 상태 저장·복원이 가능한 메모리 저장소. */
    public interface Participant {

        Object snapshot();

        void restore(Object snapshot);
    }

    private final List<Participant> participants;

    public InMemoryTransactions(Participant... participants) {
        this.participants = List.of(participants);
    }

    @Override
    public <T> T execute(TransactionCallback<T> action) {
        List<Object> snapshots =
                participants.stream().map(Participant::snapshot).toList();
        try {
            return action.doInTransaction(new SimpleTransactionStatus());
        } catch (RuntimeException e) {
            for (int i = 0; i < participants.size(); i++) {
                participants.get(i).restore(snapshots.get(i));
            }
            throw e;
        }
    }
}
