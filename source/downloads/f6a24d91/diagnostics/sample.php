<?php

for ($i = 0; $i < 150; $i++) {
    $status = json_decode(
        file_get_contents('http://127.0.0.1/fpm-status?json'),
        true
    );

    $status['sample_time'] = microtime(true);
    $status['cgroup_memory_bytes'] = trim(
        file_get_contents('/sys/fs/cgroup/memory.current')
    );

    echo json_encode($status) . PHP_EOL;

    usleep(200000);
}
