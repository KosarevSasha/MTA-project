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
DROP TABLE sales;
ALTER TABLE sales_new RENAME TO sales;
CREATE INDEX sales_device_time ON sales (device_id, sold_at DESC);
