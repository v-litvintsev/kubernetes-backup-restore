\getenv pass READER
BEGIN;
CREATE TABLE IF NOT EXISTS orders(id integer PRIMARY KEY, label text NOT NULL, cents integer NOT NULL);
TRUNCATE orders;
INSERT INTO orders SELECT i,'order-'||i,i*17%10000 FROM generate_series(1,1000) i;
SELECT 'CREATE ROLE reader LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='reader') \gexec
ALTER ROLE reader PASSWORD :'pass';
GRANT SELECT ON orders TO reader;
COMMIT;
