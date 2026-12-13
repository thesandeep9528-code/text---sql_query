-- B2B SaaS Platform PostgreSQL Schema
-- Database: saas_business_db
-- 10 relational tables with PKs, FKs, constraints, and indexes.

-- 1. Companies (Tenant Organizations)
CREATE TABLE IF NOT EXISTS companies (
    company_id       BIGSERIAL PRIMARY KEY,
    company_name     VARCHAR(160) NOT NULL UNIQUE,
    industry         VARCHAR(80) NOT NULL,
    company_size     VARCHAR(30) NOT NULL CHECK (company_size IN ('startup', 'smb', 'mid_market', 'enterprise')),
    country          VARCHAR(80) NOT NULL,
    city             VARCHAR(80) NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Users
CREATE TABLE IF NOT EXISTS users (
    user_id          BIGSERIAL PRIMARY KEY,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    full_name        VARCHAR(120) NOT NULL,
    email            VARCHAR(180) NOT NULL UNIQUE,
    role             VARCHAR(30) NOT NULL CHECK (role IN ('owner', 'admin', 'analyst', 'member', 'viewer')),
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at    TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Subscription Plans
CREATE TABLE IF NOT EXISTS subscription_plans (
    plan_id          BIGSERIAL PRIMARY KEY,
    plan_code        VARCHAR(40) NOT NULL UNIQUE,
    plan_name        VARCHAR(80) NOT NULL UNIQUE,
    billing_cycle    VARCHAR(20) NOT NULL CHECK (billing_cycle IN ('monthly', 'annual')),
    price_inr        NUMERIC(10, 2) NOT NULL CHECK (price_inr >= 0),
    max_seats        INTEGER NOT NULL CHECK (max_seats > 0),
    is_active        BOOLEAN NOT NULL DEFAULT TRUE
);

-- 4. Plan Features
CREATE TABLE IF NOT EXISTS plan_features (
    feature_id       BIGSERIAL PRIMARY KEY,
    plan_id          BIGINT NOT NULL REFERENCES subscription_plans(plan_id) ON DELETE CASCADE,
    feature_key      VARCHAR(60) NOT NULL,
    feature_limit    INTEGER,
    is_enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (plan_id, feature_key)
);

-- 5. Subscriptions
CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id  BIGSERIAL PRIMARY KEY,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    plan_id          BIGINT NOT NULL REFERENCES subscription_plans(plan_id),
    status           VARCHAR(30) NOT NULL CHECK (status IN ('trialing', 'active', 'past_due', 'cancelled', 'expired')),
    seats_purchased  INTEGER NOT NULL CHECK (seats_purchased > 0),
    started_at       DATE NOT NULL,
    ended_at         DATE,
    auto_renew       BOOLEAN NOT NULL DEFAULT TRUE
);

-- 6. Invoices
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id       BIGSERIAL PRIMARY KEY,
    subscription_id  BIGINT NOT NULL REFERENCES subscriptions(subscription_id) ON DELETE CASCADE,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id),
    invoice_number   VARCHAR(40) NOT NULL UNIQUE,
    invoice_status   VARCHAR(30) NOT NULL CHECK (invoice_status IN ('draft', 'open', 'paid', 'void', 'uncollectible')),
    issued_date      DATE NOT NULL,
    due_date         DATE NOT NULL,
    subtotal_inr     NUMERIC(12, 2) NOT NULL CHECK (subtotal_inr >= 0),
    tax_inr          NUMERIC(10, 2) NOT NULL DEFAULT 0.00 CHECK (tax_inr >= 0),
    total_inr        NUMERIC(12, 2) NOT NULL CHECK (total_inr >= 0),
    paid_at          TIMESTAMPTZ
);

-- 7. Payments
CREATE TABLE IF NOT EXISTS payments (
    payment_id       BIGSERIAL PRIMARY KEY,
    invoice_id       BIGINT NOT NULL REFERENCES invoices(invoice_id) ON DELETE CASCADE,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id),
    payment_method   VARCHAR(30) NOT NULL CHECK (payment_method IN ('card', 'upi', 'bank_transfer', 'neft')),
    payment_status   VARCHAR(30) NOT NULL CHECK (payment_status IN ('pending', 'succeeded', 'failed', 'refunded')),
    amount_inr       NUMERIC(12, 2) NOT NULL CHECK (amount_inr >= 0),
    paid_at          TIMESTAMPTZ
);

-- 8. Refunds
CREATE TABLE IF NOT EXISTS refunds (
    refund_id        BIGSERIAL PRIMARY KEY,
    payment_id       BIGINT NOT NULL REFERENCES payments(payment_id) ON DELETE CASCADE,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id),
    reason           VARCHAR(140) NOT NULL,
    refund_status    VARCHAR(30) NOT NULL CHECK (refund_status IN ('pending', 'processed', 'rejected')),
    refund_amount_inr NUMERIC(12, 2) NOT NULL CHECK (refund_amount_inr >= 0),
    requested_at     TIMESTAMPTZ NOT NULL,
    processed_at     TIMESTAMPTZ
);

-- 9. Usage Events
CREATE TABLE IF NOT EXISTS usage_events (
    event_id         BIGSERIAL PRIMARY KEY,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    user_id          BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    event_type       VARCHAR(60) NOT NULL,
    units_consumed   INTEGER NOT NULL CHECK (units_consumed > 0),
    occurred_at      TIMESTAMPTZ NOT NULL
);

-- 10. Support Tickets
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id        BIGSERIAL PRIMARY KEY,
    company_id       BIGINT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
    user_id          BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    subject          VARCHAR(160) NOT NULL,
    priority         VARCHAR(20) NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'urgent')),
    status           VARCHAR(30) NOT NULL CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    created_at       TIMESTAMPTZ NOT NULL,
    resolved_at      TIMESTAMPTZ
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_saas_users_company ON users(company_id);
CREATE INDEX IF NOT EXISTS idx_saas_subs_company ON subscriptions(company_id);
CREATE INDEX IF NOT EXISTS idx_saas_subs_status ON subscriptions(status);
CREATE INDEX IF NOT EXISTS idx_saas_inv_company ON invoices(company_id);
CREATE INDEX IF NOT EXISTS idx_saas_inv_issued ON invoices(issued_date);
CREATE INDEX IF NOT EXISTS idx_saas_inv_status ON invoices(invoice_status);
CREATE INDEX IF NOT EXISTS idx_saas_pay_invoice ON payments(invoice_id);
CREATE INDEX IF NOT EXISTS idx_saas_pay_status ON payments(payment_status);
CREATE INDEX IF NOT EXISTS idx_saas_events_company_time ON usage_events(company_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_saas_tickets_company_status ON support_tickets(company_id, status);
