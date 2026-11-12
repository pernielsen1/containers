-- Connection: sqlite_test. Two tables and a join -- try "Run & table".
DROP TABLE IF EXISTS demo_orders;
DROP TABLE IF EXISTS demo_customers;
CREATE TABLE demo_customers (id INTEGER, name TEXT);
CREATE TABLE demo_orders (id INTEGER, customer_id INTEGER, amount REAL);
INSERT INTO demo_customers VALUES (1, 'Anna'), (2, 'Bo');
INSERT INTO demo_orders VALUES (10, 1, 99.5), (11, 1, 20), (12, 2, 5.25);
SELECT c.name, COUNT(*) AS orders, SUM(o.amount) AS total
FROM demo_customers c JOIN demo_orders o ON o.customer_id = c.id
GROUP BY c.name ORDER BY c.name;
