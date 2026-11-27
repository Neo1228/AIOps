package aiops.conforming.support;

import aiops.conforming.order.application.OrderService;
import aiops.conforming.order.infrastructure.InMemoryOrderRepository;

public class WiringConfiguration {
    public OrderService orderService() {
        return new OrderService(new InMemoryOrderRepository());
    }
}
