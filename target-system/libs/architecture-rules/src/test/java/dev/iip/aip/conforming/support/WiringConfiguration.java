package dev.iip.aip.conforming.support;

import dev.iip.aip.conforming.order.application.OrderService;
import dev.iip.aip.conforming.order.infrastructure.InMemoryOrderRepository;

public class WiringConfiguration {
    public OrderService orderService() {
        return new OrderService(new InMemoryOrderRepository());
    }
}
