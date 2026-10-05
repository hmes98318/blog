#!/bin/sh

set -eu

php occ config:system:set redis host --value redis
php occ config:system:set redis port --type integer --value 6379
php occ config:system:set redis password --value "$NC_TEST_REDIS_PASSWORD" --quiet

php occ config:system:set memcache.local --value '\OC\Memcache\APCu'
php occ config:system:set memcache.distributed --value '\OC\Memcache\Redis'
php occ config:system:set memcache.locking --value '\OC\Memcache\Redis'

php occ config:system:set trusted_domains 1 --value nextcloud
php occ config:system:set default_phone_region --value TW
php occ config:system:set maintenance_window_start --type integer --value 18
php occ config:system:set overwrite.cli.url --value http://nextcloud

php occ background:cron
php occ app:enable serverinfo
