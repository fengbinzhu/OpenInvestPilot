#!/bin/bash
# MySQL sources non-executable init scripts. Keep shell options local in either case.
(
    set -eu
    # In NO_BACKSLASH_ESCAPES a doubled quote is the only escape in a string.
    app=${OIP_APP_PASSWORD//\'/\'\'}
    migrate=${OIP_MIGRATE_PASSWORD//\'/\'\'}
    MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --protocol=socket -uroot --binary-mode <<SQL
SET SESSION sql_mode = 'NO_BACKSLASH_ESCAPES';
CREATE USER 'oip'@'%' IDENTIFIED BY '$app';
CREATE USER 'oip_migrate'@'%' IDENTIFIED BY '$migrate';
GRANT SELECT, INSERT, UPDATE, DELETE ON oip.* TO 'oip'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES ON oip.* TO 'oip_migrate'@'%';
SQL
)
