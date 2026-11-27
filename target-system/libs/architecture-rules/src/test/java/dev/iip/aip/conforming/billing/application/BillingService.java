package dev.iip.aip.conforming.billing.application;

import dev.iip.aip.conforming.order.application.OrderService;

public class BillingService {
    private final OrderService orderService;

    public BillingService(OrderService orderService) {
        this.orderService = orderService;
    }

    public void bill(String id) {
        orderService.placeOrder(id);
    }
}
