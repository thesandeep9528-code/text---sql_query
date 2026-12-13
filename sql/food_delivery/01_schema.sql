-- Food Delivery Platform PostgreSQL Schema
-- Database: food_delivery_db
-- 13 relational tables with PKs, FKs, constraints, and indexes.

-- 1. Customers
CREATE TABLE IF NOT EXISTS customers (
    customer_id     BIGSERIAL PRIMARY KEY,
    full_name       VARCHAR(120) NOT NULL,
    email           VARCHAR(180) NOT NULL UNIQUE,
    phone           VARCHAR(20) NOT NULL,
    city            VARCHAR(80) NOT NULL,
    state           VARCHAR(80) NOT NULL,
    pin_code        CHAR(6) NOT NULL CHECK (pin_code ~ '^[1-9][0-9]{5}$'),
    membership_tier VARCHAR(20) NOT NULL CHECK (membership_tier IN ('standard', 'pro', 'vip')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Restaurants
CREATE TABLE IF NOT EXISTS restaurants (
    restaurant_id   BIGSERIAL PRIMARY KEY,
    name            VARCHAR(140) NOT NULL UNIQUE,
    cuisine_type    VARCHAR(80) NOT NULL,
    price_tier      VARCHAR(10) NOT NULL CHECK (price_tier IN ('budget', 'mid', 'premium')),
    is_pure_veg     BOOLEAN NOT NULL DEFAULT FALSE,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Restaurant Branches
CREATE TABLE IF NOT EXISTS restaurant_branches (
    branch_id       BIGSERIAL PRIMARY KEY,
    restaurant_id   BIGINT NOT NULL REFERENCES restaurants(restaurant_id) ON DELETE CASCADE,
    branch_name     VARCHAR(120) NOT NULL,
    city            VARCHAR(80) NOT NULL,
    locality        VARCHAR(120) NOT NULL,
    pin_code        CHAR(6) NOT NULL CHECK (pin_code ~ '^[1-9][0-9]{5}$'),
    is_open         BOOLEAN NOT NULL DEFAULT TRUE,
    avg_prep_mins   INTEGER NOT NULL CHECK (avg_prep_mins BETWEEN 5 AND 90)
);

-- 4. Menu Categories
CREATE TABLE IF NOT EXISTS menu_categories (
    menu_category_id BIGSERIAL PRIMARY KEY,
    name             VARCHAR(80) NOT NULL UNIQUE,
    display_order    INTEGER NOT NULL DEFAULT 1
);

-- 5. Menu Items
CREATE TABLE IF NOT EXISTS menu_items (
    item_id          BIGSERIAL PRIMARY KEY,
    restaurant_id    BIGINT NOT NULL REFERENCES restaurants(restaurant_id) ON DELETE CASCADE,
    menu_category_id BIGINT NOT NULL REFERENCES menu_categories(menu_category_id),
    item_name        VARCHAR(140) NOT NULL,
    is_veg           BOOLEAN NOT NULL DEFAULT TRUE,
    price_inr        NUMERIC(8, 2) NOT NULL CHECK (price_inr > 0),
    is_available     BOOLEAN NOT NULL DEFAULT TRUE
);

-- 6. Coupons
CREATE TABLE IF NOT EXISTS coupons (
    coupon_id        BIGSERIAL PRIMARY KEY,
    code             VARCHAR(32) NOT NULL UNIQUE,
    discount_type    VARCHAR(20) NOT NULL CHECK (discount_type IN ('flat', 'percent')),
    discount_value   NUMERIC(8, 2) NOT NULL CHECK (discount_value > 0),
    min_order_inr    NUMERIC(8, 2) NOT NULL DEFAULT 0.00 CHECK (min_order_inr >= 0),
    valid_until      DATE NOT NULL,
    is_active        BOOLEAN NOT NULL DEFAULT TRUE
);

-- 7. Orders
CREATE TABLE IF NOT EXISTS orders (
    order_id         BIGSERIAL PRIMARY KEY,
    customer_id      BIGINT NOT NULL REFERENCES customers(customer_id),
    branch_id        BIGINT NOT NULL REFERENCES restaurant_branches(branch_id),
    coupon_id        BIGINT REFERENCES coupons(coupon_id) ON DELETE SET NULL,
    order_status     VARCHAR(30) NOT NULL CHECK (
                         order_status IN ('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')
                     ),
    ordered_at       TIMESTAMPTZ NOT NULL,
    subtotal_inr     NUMERIC(10, 2) NOT NULL CHECK (subtotal_inr >= 0),
    discount_inr     NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (discount_inr >= 0),
    delivery_fee_inr NUMERIC(8, 2) NOT NULL DEFAULT 0.00 CHECK (delivery_fee_inr >= 0),
    total_amount_inr NUMERIC(10, 2) NOT NULL CHECK (total_amount_inr >= 0)
);

-- 8. Order Items
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id    BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    item_id          BIGINT NOT NULL REFERENCES menu_items(item_id),
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_inr   NUMERIC(8, 2) NOT NULL CHECK (unit_price_inr > 0),
    line_total_inr   NUMERIC(10, 2) NOT NULL CHECK (line_total_inr > 0)
);

-- 9. Delivery Partners
CREATE TABLE IF NOT EXISTS delivery_partners (
    partner_id       BIGSERIAL PRIMARY KEY,
    full_name        VARCHAR(120) NOT NULL,
    phone            VARCHAR(20) NOT NULL UNIQUE,
    city             VARCHAR(80) NOT NULL,
    vehicle_type     VARCHAR(20) NOT NULL CHECK (vehicle_type IN ('bike', 'scooter', 'ev_scooter', 'bicycle')),
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    joined_on        DATE NOT NULL
);

-- 10. Delivery Assignments
CREATE TABLE IF NOT EXISTS delivery_assignments (
    assignment_id    BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL UNIQUE REFERENCES orders(order_id) ON DELETE CASCADE,
    partner_id       BIGINT NOT NULL REFERENCES delivery_partners(partner_id),
    assignment_status VARCHAR(30) NOT NULL CHECK (
                         assignment_status IN ('assigned', 'picked_up', 'delivered', 'failed', 'cancelled')
                     ),
    assigned_at      TIMESTAMPTZ NOT NULL,
    picked_up_at     TIMESTAMPTZ,
    delivered_at     TIMESTAMPTZ,
    distance_km      NUMERIC(5, 2) NOT NULL CHECK (distance_km > 0)
);

-- 11. Payments
CREATE TABLE IF NOT EXISTS payments (
    payment_id       BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    payment_method   VARCHAR(30) NOT NULL CHECK (
                         payment_method IN ('upi', 'credit_card', 'debit_card', 'wallet', 'cod')
                     ),
    payment_status   VARCHAR(30) NOT NULL CHECK (
                         payment_status IN ('pending', 'paid', 'failed', 'refunded')
                     ),
    amount_inr       NUMERIC(10, 2) NOT NULL CHECK (amount_inr >= 0),
    paid_at          TIMESTAMPTZ
);

-- 12. Refunds
CREATE TABLE IF NOT EXISTS refunds (
    refund_id        BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    payment_id       BIGINT NOT NULL REFERENCES payments(payment_id) ON DELETE CASCADE,
    reason           VARCHAR(140) NOT NULL,
    refund_status    VARCHAR(30) NOT NULL CHECK (refund_status IN ('initiated', 'processed', 'rejected')),
    refund_amount_inr NUMERIC(10, 2) NOT NULL CHECK (refund_amount_inr >= 0),
    requested_at     TIMESTAMPTZ NOT NULL,
    processed_at     TIMESTAMPTZ
);

-- 13. Reviews
CREATE TABLE IF NOT EXISTS reviews (
    review_id        BIGSERIAL PRIMARY KEY,
    order_id         BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    customer_id      BIGINT NOT NULL REFERENCES customers(customer_id),
    restaurant_id    BIGINT NOT NULL REFERENCES restaurants(restaurant_id),
    food_rating      SMALLINT NOT NULL CHECK (food_rating BETWEEN 1 AND 5),
    delivery_rating  SMALLINT CHECK (delivery_rating BETWEEN 1 AND 5),
    comment          TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_fd_branches_rest_city ON restaurant_branches(restaurant_id, city);
CREATE INDEX IF NOT EXISTS idx_fd_menu_items_rest ON menu_items(restaurant_id);
CREATE INDEX IF NOT EXISTS idx_fd_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_fd_orders_branch ON orders(branch_id);
CREATE INDEX IF NOT EXISTS idx_fd_orders_date ON orders(ordered_at);
CREATE INDEX IF NOT EXISTS idx_fd_orders_status ON orders(order_status);
CREATE INDEX IF NOT EXISTS idx_fd_order_items_order ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_fd_order_items_item ON order_items(item_id);
CREATE INDEX IF NOT EXISTS idx_fd_delivery_partner ON delivery_assignments(partner_id);
CREATE INDEX IF NOT EXISTS idx_fd_payments_order ON payments(order_id);
CREATE INDEX IF NOT EXISTS idx_fd_payments_status ON payments(payment_status);
CREATE INDEX IF NOT EXISTS idx_fd_refunds_order ON refunds(order_id);
CREATE INDEX IF NOT EXISTS idx_fd_reviews_rest ON reviews(restaurant_id);
