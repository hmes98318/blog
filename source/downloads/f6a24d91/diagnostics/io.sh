#!/bin/sh

set -eu
umask 077

mkdir -p /var/www/html/nextclouddata/.perf-io /mnt/host-io
df -hT /var/www/html/nextclouddata /mnt/host-io > /opt/results/disk-filesystems.txt
df -i /var/www/html/nextclouddata /mnt/host-io > /opt/results/disk-inodes.txt
iostat -xz -y 1 5 > /opt/results/iostat-idle.txt

failed=0

for kind in volume host; do
  if [ "$kind" = volume ]; then
    directory=/var/www/html/nextclouddata/.perf-io
  else
    directory=/mnt/host-io
  fi

  if fio --name=prepare \
    --filename="$directory/bench.bin" \
    --rw=write \
    --bs=1m \
    --size=64m \
    --ioengine=psync \
    --iodepth=1 \
    --numjobs=1 \
    --direct=1 \
    --end_fsync=1 \
    --group_reporting \
    --output-format=json \
    --output="/opt/results/fio-$kind-prepare.json"; then
    fio --name=read4k \
      --filename="$directory/bench.bin" \
      --rw=randread \
      --bs=4k \
      --size=64m \
      --ioengine=psync \
      --iodepth=1 \
      --numjobs=1 \
      --direct=1 \
      --time_based \
      --runtime=10 \
      --group_reporting \
      --output-format=json \
      --output="/opt/results/fio-$kind-read.json" || failed=1
  else
    failed=1
  fi
done

exit "$failed"
