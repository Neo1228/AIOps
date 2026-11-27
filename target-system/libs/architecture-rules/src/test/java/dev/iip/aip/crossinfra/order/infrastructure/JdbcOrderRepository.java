package dev.iip.aip.crossinfra.order.infrastructure;

import dev.iip.aip.crossinfra.billing.infrastructure.HttpBillingClient;

public class JdbcOrderRepository {
    public void save(HttpBillingClient client) {
        client.charge();
    }
}
