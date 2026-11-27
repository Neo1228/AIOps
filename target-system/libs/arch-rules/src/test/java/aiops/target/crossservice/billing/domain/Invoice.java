package aiops.target.crossservice.billing.domain;

import aiops.target.ordersvc.order.domain.Order;

/** 다른 서비스(ordersvc)의 domain에 직접 의존: 허용 목록 위반 (음성 픽스처). */
public class Invoice {

    private final Order order;

    public Invoice(Order order) {
        this.order = order;
    }
}
