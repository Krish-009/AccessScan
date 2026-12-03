-- A second, empty database for the test suite (TEST_DATABASE_URL, D32). The suite wipes
-- whatever database it is given, so it must never share one with the running API.
-- Postgres runs this only when the data volume is first created.
CREATE DATABASE accessscan_test;
