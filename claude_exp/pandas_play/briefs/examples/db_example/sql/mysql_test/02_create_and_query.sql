-- Connection: mysql_local. Re-runnable: works in its own database per_test.
CREATE DATABASE IF NOT EXISTS per_test;
USE per_test;
DROP TABLE IF EXISTS demo_people;
CREATE TABLE demo_people (id INT, name VARCHAR(30), country CHAR(2));
INSERT INTO demo_people VALUES
    (1, 'Anna',  'DK'),
    (2, 'Bo',    'SE'),
    (3, 'Carla', 'DK');
SELECT country, COUNT(*) AS n FROM demo_people GROUP BY country ORDER BY country;
