package aiops.conforming.order.api;

import aiops.conforming.order.application.OrderService;

public class OrderController {
    private final OrderService service;

    public OrderController(OrderService service) {
        this.service = service;
    }

    public void post(String id) {
        service.placeOrder(id);
    }
}
