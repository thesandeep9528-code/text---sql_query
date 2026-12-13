-- ShopSphere (Indian E-Commerce) PostgreSQL Schema
-- Database: shopsphere_db
-- Safe & idempotent DDL using IF NOT EXISTS.

-- 1. Categories
CREATE TABLE IF NOT EXISTS categories (
    category_id         BIGSERIAL PRIMARY KEY,
    name                VARCHAR(100) NOT NULL UNIQUE,
    slug                VARCHAR(120) NOT NULL UNIQUE,
    parent_category_id  BIGINT REFERENCES categories(category_id) ON DELETE SET NULL,
    description         TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Customers
CREATE TABLE IF NOT EXISTS customers (
    customer_id         BIGSERIAL PRIMARY KEY,
    full_name           VARCHAR(120) NOT NULL,
    email               VARCHAR(180) NOT NULL UNIQUE,
    phone               VARCHAR(20) NOT NULL,
    city                VARCHAR(80) NOT NULL,
    state               VARCHAR(80) NOT NULL,
    address_line        VARCHAR(250) NOT NULL,
    pin_code            CHAR(6) NOT NULL CHECK (pin_code ~ '^[1-9][0-9]{5}$'),
    segment             VARCHAR(30) NOT NULL CHECK (segment IN ('regular', 'plus', 'vip')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Products
CREATE TABLE IF NOT EXISTS products (
    product_id          BIGSERIAL PRIMARY KEY,
    category_id         BIGINT NOT NULL REFERENCES categories(category_id),
    sku                 VARCHAR(40) NOT NULL UNIQUE,
    name                VARCHAR(160) NOT NULL,
    brand               VARCHAR(80) NOT NULL,
    unit_price_inr      NUMERIC(10, 2) NOT NULL CHECK (unit_price_inr > 0),
    cost_price_inr      NUMERIC(10, 2) NOT NULL CHECK (cost_price_inr >= 0),
    gst_percent         NUMERIC(4, 2) NOT NULL DEFAULT 18.00 CHECK (gst_percent IN (0.00, 5.00, 12.00, 18.00, 28.00)),
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Inventory
CREATE TABLE IF NOT EXISTS inventory (
    inventory_id        BIGSERIAL PRIMARY KEY,
    product_id          BIGINT NOT NULL UNIQUE REFERENCES products(product_id) ON DELETE CASCADE,
    warehouse_city      VARCHAR(80) NOT NULL,
    stock_quantity      INTEGER NOT NULL CHECK (stock_quantity >= 0),
    reserved_quantity   INTEGER NOT NULL DEFAULT 0 CHECK (reserved_quantity >= 0),
    reorder_level       INTEGER NOT NULL DEFAULT 20 CHECK (reorder_level >= 0),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Orders
CREATE TABLE IF NOT EXISTS orders (
    order_id            BIGSERIAL PRIMARY KEY,
    customer_id         BIGINT NOT NULL REFERENCES customers(customer_id),
    order_number        VARCHAR(32) NOT NULL UNIQUE,
    order_status        VARCHAR(30) NOT NULL CHECK (
                            order_status IN ('pending', 'confirmed', 'packed', 'shipped', 'delivered', 'cancelled', 'returned')
                        ),
    order_date          TIMESTAMPTZ NOT NULL,
    shipping_city       VARCHAR(80) NOT NULL,
    shipping_state      VARCHAR(80) NOT NULL,
    shipping_pin_code   CHAR(6) NOT NULL CHECK (shipping_pin_code ~ '^[1-9][0-9]{5}$'),
    discount_inr        NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (discount_inr >= 0),
    shipping_fee_inr    NUMERIC(8, 2) NOT NULL DEFAULT 0.00 CHECK (shipping_fee_inr >= 0),
    total_amount_inr    NUMERIC(12, 2) NOT NULL CHECK (total_amount_inr >= 0)
);

-- 6. Order Items
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id       BIGSERIAL PRIMARY KEY,
    order_id            BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id          BIGINT NOT NULL REFERENCES products(product_id),
    quantity            INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_inr      NUMERIC(10, 2) NOT NULL CHECK (unit_price_inr > 0),
    line_total_inr      NUMERIC(12, 2) NOT NULL CHECK (line_total_inr > 0)
);

-- 7. Payments
CREATE TABLE IF NOT EXISTS payments (
    payment_id          BIGSERIAL PRIMARY KEY,
    order_id            BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    payment_method      VARCHAR(30) NOT NULL CHECK (
                            payment_method IN ('upi', 'credit_card', 'debit_card', 'net_banking', 'cod', 'wallet')
                        ),
    payment_status      VARCHAR(30) NOT NULL CHECK (
                            payment_status IN ('pending', 'paid', 'failed', 'refunded', 'partially_refunded')
                        ),
    amount_inr          NUMERIC(12, 2) NOT NULL CHECK (amount_inr >= 0),
    transaction_ref     VARCHAR(64) NOT NULL UNIQUE,
    paid_at             TIMESTAMPTZ
);

-- 8. Shipments
CREATE TABLE IF NOT EXISTS shipments (
    shipment_id         BIGSERIAL PRIMARY KEY,
    order_id            BIGINT NOT NULL UNIQUE REFERENCES orders(order_id) ON DELETE CASCADE,
    courier_partner     VARCHAR(60) NOT NULL,
    tracking_number     VARCHAR(48) NOT NULL UNIQUE,
    shipment_status     VARCHAR(30) NOT NULL CHECK (
                            shipment_status IN ('label_created', 'in_transit', 'out_for_delivery', 'delivered', 'rto', 'cancelled')
                        ),
    shipped_at          TIMESTAMPTZ,
    delivered_at        TIMESTAMPTZ
);

-- 9. Reviews
CREATE TABLE IF NOT EXISTS reviews (
    review_id           BIGSERIAL PRIMARY KEY,
    product_id          BIGINT NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
    customer_id         BIGINT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
    rating              SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    title               VARCHAR(140) NOT NULL,
    review_text         TEXT NOT NULL,
    is_verified_purchase BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. Returns
CREATE TABLE IF NOT EXISTS returns (
    return_id           BIGSERIAL PRIMARY KEY,
    order_id            BIGINT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    order_item_id       BIGINT NOT NULL REFERENCES order_items(order_item_id) ON DELETE CASCADE,
    customer_id         BIGINT NOT NULL REFERENCES customers(customer_id),
    reason              VARCHAR(140) NOT NULL,
    return_status       VARCHAR(30) NOT NULL CHECK (
                            return_status IN ('requested', 'approved', 'picked_up', 'refunded', 'rejected')
                        ),
    refund_amount_inr   NUMERIC(10, 2) NOT NULL CHECK (refund_amount_inr >= 0),
    requested_at        TIMESTAMPTZ NOT NULL,
    resolved_at         TIMESTAMPTZ
);

-- Indexes for analytical queries & joins
CREATE INDEX IF NOT EXISTS idx_customers_city_state ON customers(city, state);
CREATE INDEX IF NOT EXISTS idx_products_category_id ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_products_brand ON products(brand);
CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_order_date ON orders(order_date);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(order_status);
CREATE INDEX IF NOT EXISTS idx_orders_shipping_state ON orders(shipping_state);
CREATE INDEX IF NOT EXISTS idx_order_items_order_id ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_order_items_product_id ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_payments_order_id ON payments(order_id);
CREATE INDEX IF NOT EXISTS idx_payments_status_method ON payments(payment_status, payment_method);
CREATE INDEX IF NOT EXISTS idx_shipments_status ON shipments(shipment_status);
CREATE INDEX IF NOT EXISTS idx_reviews_product_id ON reviews(product_id);
CREATE INDEX IF NOT EXISTS idx_reviews_customer_id ON reviews(customer_id);
CREATE INDEX IF NOT EXISTS idx_returns_order_id ON returns(order_id);
CREATE INDEX IF NOT EXISTS idx_returns_status ON returns(return_status);
