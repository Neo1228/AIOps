package dev.iip.aip.layerviolation.order.domain;

import dev.iip.aip.layerviolation.order.application.OrderService;

public class Order {
    public void place(OrderService service) {
        service.placeOrder();
    }
}
