\getenv app_password INVENTORY_DB_PASSWORD
CREATE ROLE inventory LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';

CREATE TABLE products (
    sku text PRIMARY KEY,
    stock bigint NOT NULL CHECK (stock >= 0)
);
CREATE TABLE reservations (
    order_id uuid PRIMARY KEY,
    sku text NOT NULL REFERENCES products(sku),
    quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 10),
    created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO products (sku, stock) VALUES
    ('keyboard', 1000000000), ('mouse', 1000000000), ('monitor', 1000000000);
GRANT CONNECT ON DATABASE inventory TO inventory;
GRANT USAGE ON SCHEMA public TO inventory;
GRANT SELECT, UPDATE ON products TO inventory;
GRANT SELECT, INSERT ON reservations TO inventory;
