package dev.iip.aip.conforming.order.application;

import dev.iip.aip.conforming.order.domain.Order;
import dev.iip.aip.conforming.order.domain.OrderRepository;

public class OrderService {
    private final OrderRepository repository;

    public OrderService(OrderRepository repository) {
        this.repository = repository;
    }

    public void placeOrder(String id) {
        repository.save(new Order(id));
    }
}
