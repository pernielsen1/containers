-- Connection: sqlite_test. Re-runnable: drops and recreates its own table.
DROP TABLE IF EXISTS demo_people;
CREATE TABLE demo_people (id INTEGER, name TEXT, country TEXT);
INSERT INTO demo_people VALUES
    (1, 'Anna',  'DK'),
    (2, 'Bo',    'SE'),
    (3, 'Carla', 'DK');
SELECT country, COUNT(*) AS n FROM demo_people GROUP BY country ORDER BY country;
