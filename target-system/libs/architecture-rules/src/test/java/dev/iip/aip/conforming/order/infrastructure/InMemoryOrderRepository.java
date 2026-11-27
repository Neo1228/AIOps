package dev.iip.aip.conforming.order.infrastructure;

import dev.iip.aip.conforming.order.domain.Order;
import dev.iip.aip.conforming.order.domain.OrderRepository;
import java.util.ArrayList;
import java.util.List;

public class InMemoryOrderRepository implements OrderRepository {
    private final List<Order> orders = new ArrayList<>();

    @Override
    public void save(Order order) {
        orders.add(order);
    }
}
