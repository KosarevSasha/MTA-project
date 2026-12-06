-- mta: rebuild
CREATE TABLE sales_new (
    sale_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    device_id TEXT NOT NULL REFERENCES devices(device_id),
    product_id TEXT NOT NULL REFERENCES products(product_id),
    price INTEGER NOT NULL CHECK (price > 0),
    payment TEXT NOT NULL,
    dispense TEXT NOT NULL,
    sold_at TEXT NOT NULL,
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    UNIQUE (device_id, session_id)
);
INSERT INTO sales_new (
    sale_id, session_id, device_id, product_id, price, payment, dispense, sold_at, event_id
)
SELECT sale_id, session_id, device_id, product_id, price, payment, dispense, sold_at, event_id
FROM sales;
INSERT INTO sqlite_sequence (name, seq)
SELECT 'sales_new', seq FROM sqlite_sequence
WHERE name = 'sales'
  AND NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'sales_new');
UPDATE sqlite_sequence
SET seq = MAX(seq, COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'sales'), seq))
WHERE name = 'sales_new';
DROP TABLE sales;
ALTER TABLE sales_new RENAME TO sales;
CREATE INDEX sales_device_time ON sales (device_id, sold_at DESC);
