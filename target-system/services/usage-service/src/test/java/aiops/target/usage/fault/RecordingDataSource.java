package aiops.target.usage.fault;

import java.io.PrintWriter;
import java.lang.reflect.Proxy;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.SQLFeatureNotSupportedException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.logging.Logger;
import javax.sql.DataSource;

/** 커넥션 대여·반환 기록 DataSource 대역. 커넥션은 {@code close}·{@code isClosed}만 동작. */
final class RecordingDataSource implements DataSource {

    private final AtomicInteger open = new AtomicInteger();
    private final AtomicInteger acquired = new AtomicInteger();
    private volatile int availableConnections = Integer.MAX_VALUE;

    /** 현재 대여 중(미반환) 커넥션 수. */
    int openConnections() {
        return open.get();
    }

    /** 누적 대여 수. */
    int acquiredConnections() {
        return acquired.get();
    }

    /** 이후 대여 가능 수 제한. 초과 대여는 {@link SQLException} (풀 획득 timeout 대응). */
    void limitAvailableConnections(int available) {
        this.availableConnections = available;
    }

    @Override
    public Connection getConnection() throws SQLException {
        if (open.get() >= availableConnections) {
            throw new SQLException("connection is not available, request timed out");
        }
        open.incrementAndGet();
        acquired.incrementAndGet();
        AtomicBoolean closed = new AtomicBoolean();
        return (Connection) Proxy.newProxyInstance(
                Connection.class.getClassLoader(), new Class<?>[] {Connection.class}, (proxy, method, args) -> {
                    switch (method.getName()) {
                        case "close" -> {
                            if (closed.compareAndSet(false, true)) {
                                open.decrementAndGet();
                            }
                            return null;
                        }
                        case "isClosed" -> {
                            return closed.get();
                        }
                        case "hashCode" -> {
                            return System.identityHashCode(proxy);
                        }
                        case "equals" -> {
                            return proxy == args[0];
                        }
                        default -> throw new UnsupportedOperationException(method.getName());
                    }
                });
    }

    @Override
    public Connection getConnection(String username, String password) throws SQLException {
        return getConnection();
    }

    @Override
    public PrintWriter getLogWriter() {
        return null;
    }

    @Override
    public void setLogWriter(PrintWriter out) {}

    @Override
    public void setLoginTimeout(int seconds) {}

    @Override
    public int getLoginTimeout() {
        return 0;
    }

    @Override
    public Logger getParentLogger() throws SQLFeatureNotSupportedException {
        throw new SQLFeatureNotSupportedException();
    }

    @Override
    public <T> T unwrap(Class<T> iface) throws SQLException {
        throw new SQLException("not a wrapper");
    }

    @Override
    public boolean isWrapperFor(Class<?> iface) {
        return false;
    }
}
