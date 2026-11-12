-- Connection: mysql_local. Two tables and a join -- try "Run & table".
CREATE DATABASE IF NOT EXISTS per_test;
USE per_test;
DROP TABLE IF EXISTS demo_orders;
DROP TABLE IF EXISTS demo_customers;
CREATE TABLE demo_customers (id INT, name VARCHAR(30));
CREATE TABLE demo_orders (id INT, customer_id INT, amount DECIMAL(10,2));
INSERT INTO demo_customers VALUES (1, 'Anna'), (2, 'Bo');
INSERT INTO demo_orders VALUES (10, 1, 99.50), (11, 1, 20.00), (12, 2, 5.25);
SELECT c.name, COUNT(*) AS orders, SUM(o.amount) AS total
FROM demo_customers c JOIN demo_orders o ON o.customer_id = c.id
GROUP BY c.name ORDER BY c.name;
