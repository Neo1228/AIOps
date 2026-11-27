package aiops.crossdomain.billing.domain;

import aiops.crossdomain.order.domain.Order;

/** 다른 기능(order) 도메인에 직접 의존: 도메인 허용 목록 위반 (음성 픽스처). */
public class Invoice {

    private final Order order;

    public Invoice(Order order) {
        this.order = order;
    }
}
