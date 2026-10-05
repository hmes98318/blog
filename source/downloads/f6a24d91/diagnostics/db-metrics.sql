SHOW GLOBAL STATUS
WHERE Variable_name IN (
    'Queries',
    'Threads_running',
    'Slow_queries',
    'Innodb_buffer_pool_read_requests',
    'Innodb_buffer_pool_reads',
    'Created_tmp_tables',
    'Created_tmp_disk_tables',
    'Innodb_row_lock_waits',
    'Innodb_row_lock_time'
);

SHOW GLOBAL VARIABLES
WHERE Variable_name IN (
    'version',
    'tx_isolation',
    'binlog_format',
    'log_bin',
    'innodb_buffer_pool_size',
    'slow_query_log',
    'long_query_time'
);
