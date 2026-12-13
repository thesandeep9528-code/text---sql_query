-- Phase 1: Sample seed data for company_a_db (idempotent where practical)
-- Run after 01_schema.sql:
--   psql -U postgres -d company_a_db -f sql/company_a/02_seed.sql

INSERT INTO departments (name, budget) VALUES
    ('Sales', 450000.00),
    ('Engineering', 850000.00),
    ('Customer Success', 260000.00),
    ('Finance', 220000.00)
ON CONFLICT (name) DO NOTHING;

INSERT INTO employees (department_id, full_name, email, role, salary, hired_on) VALUES
    ((SELECT id FROM departments WHERE name = 'Sales'),            'Aarav Mehta',    'aarav.mehta@companya.example',    'Account Executive',         78000.00, '2023-02-14'),
    ((SELECT id FROM departments WHERE name = 'Sales'),            'Priya Nair',     'priya.nair@companya.example',     'Senior Account Executive',  96000.00, '2021-09-01'),
    ((SELECT id FROM departments WHERE name = 'Sales'),            'Liam Carter',    'liam.carter@companya.example',    'Sales Development Rep',     56000.00, '2024-05-20'),
    ((SELECT id FROM departments WHERE name = 'Engineering'),      'Maya Verma',     'maya.verma@companya.example',     'Backend Engineer',         115000.00, '2022-07-11'),
    ((SELECT id FROM departments WHERE name = 'Engineering'),      'Noah Brooks',    'noah.brooks@companya.example',    'Data Engineer',            122000.00, '2021-03-15'),
    ((SELECT id FROM departments WHERE name = 'Customer Success'), 'Sofia Alvarez',  'sofia.alvarez@companya.example',  'Customer Success Manager',  72000.00, '2023-11-06'),
    ((SELECT id FROM departments WHERE name = 'Finance'),          'Rohan Kulkarni', 'rohan.kulkarni@companya.example', 'Financial Analyst',         81000.00, '2022-01-10')
ON CONFLICT (email) DO NOTHING;

INSERT INTO customers (full_name, email, segment, city, country) VALUES
    ('Northstar Retail',    'ops@northstar-retail.example',    'enterprise', 'Bengaluru', 'India'),
    ('Harbor Logistics',    'billing@harbor-log.example',      'mid_market', 'Mumbai',    'India'),
    ('Crestline Health',    'finance@crestline-health.example','enterprise', 'Austin',    'USA'),
    ('Greenleaf Foods',     'admin@greenleaf-foods.example',   'smb',        'Pune',      'India'),
    ('Beacon Manufacturing','ap@beacon-mfg.example',           'mid_market', 'Chicago',   'USA'),
    ('Summit Education',    'accounts@summit-edu.example',     'smb',        'London',    'UK')
ON CONFLICT (email) DO NOTHING;

INSERT INTO products (sku, name, category, unit_price, is_active) VALUES
    ('SW-CORE-100', 'Core Analytics Platform (Annual)', 'Software', 1200.00, TRUE),
    ('SW-PRO-200',  'Pro Reporting Suite (Annual)',     'Software', 2400.00, TRUE),
    ('SW-ENT-300',  'Enterprise Data Connector',        'Software', 4800.00, TRUE),
    ('SVC-ONB-01',  'Guided Onboarding Package',        'Services',  900.00, TRUE),
    ('SVC-TRN-02',  'Team SQL Workshop',                'Services',  600.00, TRUE),
    ('ADD-AUD-01',  'Audit Log Retention Add-on',       'Add-on',    350.00, TRUE)
ON CONFLICT (sku) DO NOTHING;

-- Insert sample orders only when orders table is empty to keep repeated runs clean
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM orders) THEN
        WITH ins_orders AS (
            INSERT INTO orders (customer_id, sales_rep_id, status, ordered_at)
            VALUES
                ((SELECT id FROM customers WHERE email = 'ops@northstar-retail.example'),     (SELECT id FROM employees WHERE email = 'priya.nair@companya.example'),  'paid',      '2026-09-12 10:15:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'billing@harbor-log.example'),       (SELECT id FROM employees WHERE email = 'aarav.mehta@companya.example'), 'shipped',   '2026-09-28 14:30:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'finance@crestline-health.example'), (SELECT id FROM employees WHERE email = 'priya.nair@companya.example'),  'paid',      '2026-10-05 09:00:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'admin@greenleaf-foods.example'),    (SELECT id FROM employees WHERE email = 'liam.carter@companya.example'), 'paid',      '2026-10-19 16:45:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'ap@beacon-mfg.example'),            (SELECT id FROM employees WHERE email = 'aarav.mehta@companya.example'), 'pending',   '2026-11-03 11:20:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'accounts@summit-edu.example'),      (SELECT id FROM employees WHERE email = 'liam.carter@companya.example'), 'cancelled', '2026-11-11 13:10:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'ops@northstar-retail.example'),     (SELECT id FROM employees WHERE email = 'priya.nair@companya.example'),  'paid',      '2026-11-24 15:00:00+05:30'),
                ((SELECT id FROM customers WHERE email = 'finance@crestline-health.example'), (SELECT id FROM employees WHERE email = 'aarav.mehta@companya.example'), 'refunded',  '2026-12-01 12:05:00+05:30')
            RETURNING id, ordered_at
        )
        INSERT INTO order_items (order_id, product_id, quantity, unit_price)
        SELECT o.id, p.id, v.qty, p.unit_price
        FROM ins_orders o
        JOIN (VALUES
            ('2026-09-12 10:15:00+05:30'::timestamptz, 'SW-ENT-300', 2),
            ('2026-09-12 10:15:00+05:30'::timestamptz, 'SVC-ONB-01', 1),
            ('2026-09-28 14:30:00+05:30'::timestamptz, 'SW-PRO-200', 3),
            ('2026-10-05 09:00:00+05:30'::timestamptz, 'SW-ENT-300', 1),
            ('2026-10-05 09:00:00+05:30'::timestamptz, 'ADD-AUD-01', 2),
            ('2026-10-19 16:45:00+05:30'::timestamptz, 'SW-CORE-100', 2),
            ('2026-10-19 16:45:00+05:30'::timestamptz, 'SVC-TRN-02', 1),
            ('2026-11-03 11:20:00+05:30'::timestamptz, 'SW-PRO-200', 1),
            ('2026-11-11 13:10:00+05:30'::timestamptz, 'SW-CORE-100', 1),
            ('2026-11-24 15:00:00+05:30'::timestamptz, 'ADD-AUD-01', 4),
            ('2026-12-01 12:05:00+05:30'::timestamptz, 'SVC-TRN-02', 2)
        ) AS v(ordered_at, sku, qty) ON o.ordered_at = v.ordered_at
        JOIN products p ON p.sku = v.sku;
    END IF;
END $$;
