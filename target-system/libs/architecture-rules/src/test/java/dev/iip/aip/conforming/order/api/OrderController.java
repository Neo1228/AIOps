package dev.iip.aip.conforming.order.api;

import dev.iip.aip.conforming.order.application.OrderService;

public class OrderController {
    private final OrderService service;

    public OrderController(OrderService service) {
        this.service = service;
    }

    public void post(String id) {
        service.placeOrder(id);
    }
}
