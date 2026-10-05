<?php

header('Content-Type: application/json');

$status = opcache_get_status(false);

echo json_encode(
    [
        'sapi' => PHP_SAPI,
        'memory_limit' => ini_get('memory_limit'),
        'opcache_memory' => $status['memory_usage'],
        'interned_strings' => $status['interned_strings_usage'],
        'statistics' => $status['opcache_statistics'],
    ],
    JSON_PRETTY_PRINT
);
