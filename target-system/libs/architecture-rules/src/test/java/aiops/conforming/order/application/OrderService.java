package aiops.conforming.order.application;

import aiops.conforming.order.domain.Order;
import aiops.conforming.order.domain.OrderRepository;

public class OrderService {
    private final OrderRepository repository;

    public OrderService(OrderRepository repository) {
        this.repository = repository;
    }

    public void placeOrder(String id) {
        repository.save(new Order(id));
    }
}
