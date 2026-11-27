package aiops.crossinfra.order.infrastructure;

import aiops.crossinfra.billing.infrastructure.HttpBillingClient;

public class JdbcOrderRepository {
    public void save(HttpBillingClient client) {
        client.charge();
    }
}
