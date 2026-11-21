#!/bin/sh
# Runs once, on first start of an empty data volume. Creates the database used by pytest
# so tests never touch the development data.
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE DATABASE ${POSTGRES_TEST_DB:-eris_test} OWNER $POSTGRES_USER;
EOSQL
