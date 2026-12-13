# ShopSphere Database (`shopsphere_db`)

Realistic Indian e-commerce PostgreSQL database designed for testing and benchmarking **AI Text-to-SQL Copilot**.

## Tables (10)
1. `categories` (15 categories)
2. `customers` (1,000 customers across Indian cities, states, and PIN codes)
3. `products` (200 products priced in INR with GST)
4. `inventory` (200 warehouse stock records)
5. `orders` (5,000 orders spanning 2024–2026)
6. `order_items` (10,000+ line items)
7. `payments` (5,000 payment records across UPI, cards, net banking, COD, and wallets)
8. `shipments` (delivery tracking records across Indian courier partners)
9. `reviews` (2,000 product reviews)
10. `returns` (300 return and refund records)

## Setup & Seeding

1. Create the database:
   ```powershell
   psql -U postgres -c "CREATE DATABASE shopsphere_db;"
   ```
2. Create the schema:
   ```powershell
   psql -U postgres -d shopsphere_db -f sql/shopsphere/01_schema.sql
   ```
3. Grant read-only access to `copilot_readonly`:
   ```powershell
   psql -U postgres -d shopsphere_db -f sql/shopsphere/02_readonly_role.sql
   ```
4. Configure `.env` (using `.env.example` as reference) and run the idempotent Python seed script:
   ```powershell
   .\.venv\Scripts\python.exe scripts/seed_shopsphere.py
   ```
   *(Re-running `seed_shopsphere.py` skips seeding if data already exists, preventing duplicate records.)*
