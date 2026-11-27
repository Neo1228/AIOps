package aiops.conforming.order.infrastructure;

import aiops.conforming.order.domain.Order;
import aiops.conforming.order.domain.OrderRepository;
import java.util.ArrayList;
import java.util.List;

public class InMemoryOrderRepository implements OrderRepository {
    private final List<Order> orders = new ArrayList<>();

    @Override
    public void save(Order order) {
        orders.add(order);
    }
}
