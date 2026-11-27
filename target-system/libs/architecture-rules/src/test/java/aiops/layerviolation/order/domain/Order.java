package aiops.layerviolation.order.domain;

import aiops.layerviolation.order.application.OrderService;

public class Order {
    public void place(OrderService service) {
        service.placeOrder();
    }
}
