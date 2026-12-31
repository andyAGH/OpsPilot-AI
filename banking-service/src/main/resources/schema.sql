CREATE TABLE IF NOT EXISTS security_price (
    symbol VARCHAR(10) PRIMARY KEY,
    price NUMERIC(12,2) NOT NULL
);
CREATE TABLE IF NOT EXISTS holding (
    portfolio_id VARCHAR(12),
    symbol VARCHAR(10) REFERENCES security_price(symbol),
    quantity INTEGER NOT NULL,
    PRIMARY KEY (portfolio_id, symbol)
);
