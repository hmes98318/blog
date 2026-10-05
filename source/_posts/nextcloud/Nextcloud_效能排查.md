---
title: 'Nextcloud 效能排查：找出 PHP、資料庫與磁碟瓶頸'
tags:
  - Nextcloud
  - Docker
  - PHP
  - MariaDB
  - Redis
categories: Nextcloud
keywords: 'Nextcloud 效能排查,PHP-FPM,max_children,MariaDB 慢速查詢,Redis,磁碟 I/O,Docker Compose,WebDAV'
description: 實測 PHP-FPM 從 1 個處理程序調成 4 個後，WebDAV P95 從 520 ms 降到 295 ms。整理判斷 PHP、MariaDB 與磁碟瓶頸的指令，附 Docker Compose 測試設定。
cover: /img/background/nextcloud.png
abbrlink: f6a24d91
comments: true
date: 2026-10-05 10:50:06
updated: 2026-10-06 01:03:25
---

Nextcloud 架好之後，開資料夾或多人同時存取時，仍可能遇到反應變慢的情況。要改善這類問題，先確認時間花在 PHP 處理、資料庫查詢，還是檔案讀寫。

這次我用 [nextcloud-custom](https://github.com/hmes98318/nextcloud-custom) 搭配 Docker Compose 建了一個測試站，先重現 PHP-FPM 處理程序不足的情況，再調整設定並重測。下面記錄前後差異，也整理檢查 MariaDB 與磁碟時用到的指令。

## 調整前後差異

**只改 PHP-FPM 的處理程序數，資料庫、快取、儲存路徑與測試資料都相同。**

測試資料是 1000 個檔案，以 8 個並行請求列出同一個資料夾。我先用 4 個處理程序建立基準，再刻意減為 1 個，重現處理程序不足的情況，最後恢復成 4 個驗證；表中的「調整前／後」對應 1 個與 4 個處理程序。

| 指標 | 調整前：1 個處理程序 | 調整後：4 個處理程序 | 差異 |
| --- | ---: | ---: | ---: |
| P95 請求延遲 | 519.81 ms | 294.85 ms | **降低 43.3%** |
| 每秒完成的請求 | 16.35 | 31.18 | **增加 90.6%** |
| HTTP 207 回應 | 144/144 | 144/144 | 兩組均無 HTTP 錯誤 |
| 取樣到的容器記憶體最高值 | 320.37 MiB | 354.00 MiB | 增加約 34 MiB |

每組測 3 輪，每輪 48 個請求。表內 P95 是三輪 P95 的中位數；吞吐量是 144 個請求除以三輪總耗時。這是已暖機的列目錄測試，沒有包含產生預覽圖或大檔案傳輸。

最初 4 個處理程序的基準為 **294.33 ms、30.50 次／秒**，與恢復後接近，因此這次改善能對應到 FPM 設定變更。

## 怎麼確認該先調 PHP

我在同一批請求前後，記錄 FPM、MariaDB 與 Redis 的狀態：

| 檢查項目 | 這次看到的結果 | 處理方式 |
| --- | --- | --- |
| FPM | 8 個並行請求，FPM 最多同時使用 1 個處理程序 | 先把處理程序數調回 4 |
| MariaDB | 慢速查詢、緩衝集區的磁碟讀取、資料列鎖定等待增量均為 0 | 保留原資料庫設定 |
| OPcache／Redis | OPcache 無記憶體不足重啟；Redis 無淘汰或拒絕連線 | 保留原快取設定 |

測試站的資料庫只有約 7.3 MiB。這些數字讓我先測 FPM 同時處理請求的能力；換成大型資料集，仍要重新量測 SQL 與儲存延遲。

### 看 FPM 與容器限制

以下指令使用本文的 [診斷配置設定](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/nginx/nextcloud.conf)。FPM 狀態端點只允許容器內存取：

```bash
docker compose exec -T nextcloud \
  curl -fsS 'http://127.0.0.1/fpm-status?json'

docker compose exec -T nextcloud sh -c '
  cat /sys/fs/cgroup/memory.max
  cat /sys/fs/cgroup/memory.current
  cat /sys/fs/cgroup/cpu.stat
'
```

先比對 `active processes`、`idle processes` 與配置設定的 `pm.max_children`。本次即使限成 1 個處理程序，`listen queue` 仍回報 0；不能只靠佇列長度排除 FPM 問題。

容器上限也要一起看：系統頁面顯示 31.3 GiB RAM，但 Compose 給 Nextcloud 的上限只有 **2 GiB、2 CPU**。使用 4 個處理程序的測試期間，`nr_throttled` 增加 46，代表也碰到 CPU 配額；再增加處理程序未必繼續加速。

<details>
<summary>查看 FPM 與系統頁面的實際畫面</summary>

![FPM 處理程序集區：總數 4、作用中最多 4](/img/blogs/f6a24d91/fpm-monitor.jpg)

畫面的「最大子處理程序數」對應 `max children reached`，表示曾碰到上限的記錄，並非 `pm.max_children` 的配置設定值。欄位定義見 [PHP-FPM 狀態文件](https://www.php.net/manual/en/fpm.status.php)。

![系統頁面顯示 Docker 虛擬機的總資源](/img/blogs/f6a24d91/system-monitor.jpg)

</details>

## PHP-FPM 改哪幾行

修改 `php-fpm/nextcloud.conf`：

```diff
-pm.max_children = 1
-pm.start_servers = 1
-pm.min_spare_servers = 1
-pm.max_spare_servers = 1
+pm.max_children = 4
+pm.start_servers = 4
+pm.min_spare_servers = 2
+pm.max_spare_servers = 4
```

檢查配置設定後，重新載入 FPM：

```bash
docker compose exec -T nextcloud php-fpm -t
docker compose exec -T nextcloud sh -c 'kill -USR2 "$(pgrep -o php-fpm)"'
```

再查狀態頁，確認 FPM 啟動時間與處理程序數已更新。若編輯器更換了單檔繫結掛載（bind mount）的來源檔案，容器仍讀到舊設定，需重新建立容器。

本次多用約 34 MiB 容器記憶體，但這是小型文字檔工作負載。圖片轉檔與其他應用程式的用量可能高很多；調整時要預留 Cron、OPcache 和轉檔空間，並檢查是否發生記憶體不足（OOM）。**4 個處理程序是這次的測試值，不是所有站台的建議值。**

## 用相同請求重測

[bench.py](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/bench.py) 只需 Python 3。先在 Nextcloud「個人設定 → 安全性」建立應用程式密碼，執行時輸入；程式不會把密碼寫進 CSV。

```bash
# 建立 PerfLab：1000 個檔案，每個 4 KiB。
python3 bench.py --url http://127.0.0.1:18180 --user perfadmin --seed

# 每組 8 個並行請求，每輪 48 次，連測 3 輪。
python3 bench.py --url http://127.0.0.1:18180 --user perfadmin \
  --workers 8 --requests 48 --runs 3 --out results/php4.csv
```

已經建立過 `PerfLab` 就略過 `--seed`。量測期間關閉會輪詢的系統監控頁面，並保持相同檔案、並行請求數與背景工作。

請求使用 WebDAV `PROPFIND`、`Depth: 1`，讀取檔案大小與修改時間；不會逐一下載檔案內容。每組先暖機 6 次，延遲從發出請求計到完整讀完回應。每輪 P95 取排序後第 46 筆。

<details>
<summary>重現「4 個 → 1 個 → 4 個」完整測試</summary>

在獨立測試站執行，先保留下載配置檔案中的 4 個處理程序設定：

```bash
cp php-fpm/nextcloud.conf php-fpm/php4.conf

python3 bench.py --url http://127.0.0.1:18180 --user perfadmin \
  --out results/php4-initial.csv

# 覆寫原檔，保留單檔 bind mount 指向的 inode。
sed -e 's/pm.max_children = 4/pm.max_children = 1/' \
    -e 's/pm.start_servers = 4/pm.start_servers = 1/' \
    -e 's/pm.min_spare_servers = 2/pm.min_spare_servers = 1/' \
    -e 's/pm.max_spare_servers = 4/pm.max_spare_servers = 1/' \
    php-fpm/php4.conf > php-fpm/nextcloud.conf

docker compose exec -T nextcloud php-fpm -t
docker compose exec -T nextcloud sh -c 'kill -USR2 "$(pgrep -o php-fpm)"'

python3 bench.py --url http://127.0.0.1:18180 --user perfadmin \
  --out results/php1.csv

# 恢復 4 個處理程序，再測一次。
cat php-fpm/php4.conf > php-fpm/nextcloud.conf
docker compose exec -T nextcloud php-fpm -t
docker compose exec -T nextcloud sh -c 'kill -USR2 "$(pgrep -o php-fpm)"'

python3 bench.py --url http://127.0.0.1:18180 --user perfadmin \
  --out results/php4-restored.csv
```

每次重新載入後，確認 FPM 狀態已更新再開始測試。script 的預設就是 8 個並行請求、48 次、3 輪。

![PerfLab 內的固定大小測試檔案](/img/blogs/f6a24d91/webdav-workload.jpg)

</details>

<details>
<summary>查看 9 輪原始數據</summary>

| 配置／輪次 | requests/s | P50（ms） | P95（ms） |
| --- | ---: | ---: | ---: |
| 初始 4 個處理程序，第 1 輪 | 31.16 | 250.42 | 289.02 |
| 初始 4 個處理程序，第 2 輪 | 31.91 | 250.97 | 294.33 |
| 初始 4 個處理程序，第 3 輪 | 28.60 | 277.31 | 313.94 |
| 限制 1 個處理程序，第 1 輪 | 16.38 | 482.40 | 522.23 |
| 限制 1 個處理程序，第 2 輪 | 16.37 | 480.91 | 519.81 |
| 限制 1 個處理程序，第 3 輪 | 16.32 | 484.47 | 513.21 |
| 恢復 4 個處理程序，第 1 輪 | 31.20 | 238.96 | 294.85 |
| 恢復 4 個處理程序，第 2 輪 | 31.94 | 243.35 | 290.40 |
| 恢復 4 個處理程序，第 3 輪 | 30.45 | 253.00 | 308.33 |

共 432 次量測，外層 HTTP status 全部為 207，每次完整讀取 288505 bytes 回應。程式沒有逐一核對 XML 子項目；測試資料另確認過 1000 個檔案各為 4096 bytes，並核對其中一個檔案的下載內容。

</details>

## 如果調 PHP 沒有效果，接著查什麼

### MariaDB：查增量與慢 SQL

在同一輪測試前後，各執行一次；第二次把輸出檔名改成 `db-after.txt`：

```bash
docker compose exec -T db sh -c \
  'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot -N nextcloud' \
  < diagnostics/db-metrics.sql > results/db-before.txt

docker compose exec -T db tail -n 20 /var/lib/mysql/slow.log
```

比較兩個檔案的差值：

- `Slow_queries` 增加：追查 slow log 的 SQL 與執行計畫；本篇門檻為 1 秒。
- `Innodb_row_lock_waits` 增加：查資料列鎖定等待與同時執行的交易。
- `Innodb_buffer_pool_reads` 增加：一起看 buffer pool 用量與儲存延遲，再決定是否增加快取。

本次三組測試上述增量均為 0，因此沒有修改資料庫設定。`SELECT SLEEP(1.2)` 曾成功寫入 slow log，只用來驗證記錄功能，未計入這三組數據。配置設定見 [MariaDB slow log 文件](https://mariadb.com/docs/server/server-management/server-monitoring-logs/slow-query-log/slow-query-log-overview)。

### 磁碟：分清楚資料路徑與測試種類

```bash
docker compose exec -T nextcloud \
  df -hT /var/www/html/nextclouddata /mnt/host-io
docker compose exec -T nextcloud df -i /var/www/html/nextclouddata
```

我另外用 fio 3.33 比較 Docker volume（ext4）與 Windows bind mount（9p）。相同的 64 MiB 測試檔、4 KiB random read、1 個同步工作、queue depth 1、`direct=1`，各跑 10 秒：

| 路徑 | IOPS | 平均完成延遲 | P95 完成延遲 |
| --- | ---: | ---: | ---: |
| Docker volume／ext4 | 8163.98 | 120.94 μs | 154.62 μs |
| Windows bind mount／9p | 6657.73 | 148.57 μs | 173.06 μs |

這一輪 volume 較快。但兩個測試包含不同掛載路徑及其他儲存層快取，資料目錄也沒有在 WebDAV 測試中搬移；**這張表是儲存路徑比較，不是 Nextcloud 改用 volume 後的加速數據。** Docker Desktop 的掛載建議見 [WSL 最佳實務](https://docs.docker.com/desktop/features/wsl/#best-practices)。

要重跑這組 fio 測試，先在測試容器裝工具，再執行 [io.sh](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/diagnostics/io.sh)：

```bash
docker compose exec -T nextcloud sh -c \
  'apt-get update && apt-get install -y --no-install-recommends fio sysstat'
docker compose exec -T nextcloud sh /opt/diagnostics/io.sh
```

腳本只在 `.perf-io/bench.bin` 與 `./io-test/bench.bin` 寫入專用測試檔。確認 fio JSON 中的 job 為 `error=0` 才比較結果；不支援直接 I/O 時，要先處理錯誤。這是小檔案、短時間的儲存測試，不代表未暖機的大型資料集或 Nextcloud 整體請求的效能。

如果是上傳最後一步才慢，查 [分塊上傳與 504](/posts/99b26485/)；只有縮圖慢，查 [預覽生成與排程](/posts/aba6d71/)。

## 建立相同測試站

使用 [nextcloud-custom](https://github.com/hmes98318/nextcloud-custom) 的 `32.0.15` image，MariaDB 選 [Nextcloud 32 官方推薦的 10.11 系列](https://docs.nextcloud.com/server/32/admin_manual/installation/system_requirements.html)。

| 元件 | 本次實際版本／限制 |
| --- | --- |
| Nextcloud | 32.0.15；PHP 8.3.33、Nginx 1.30.5；2 CPU／2 GiB |
| MariaDB | 10.11.19；2 CPU／1 GiB；buffer pool 256 MiB |
| Redis | 8.0.3；容器 256 MiB、`maxmemory` 128 MiB、`noeviction` |
| 儲存與入口 | Docker named volume；`http://127.0.0.1:18180` |

PHP 設為 `memory_limit=512M`、OPcache 256 MiB。測試在 Windows Docker Desktop／WSL2 執行，指令以 Bash 為例。完整檔案：[Compose](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/compose.yaml)、[PHP-FPM](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/php-fpm/nextcloud.conf)、[Nginx](https://github.com/hmes98318/blog/blob/main/source/downloads/f6a24d91/nginx/nextcloud.conf)。

<details>
<summary>展開部署指令、MariaDB 安裝欄位與截圖</summary>

需要 Docker Compose v2、Git、curl、OpenSSL、Python 3，以及本機已有的 `ghcr.io/hmes98318/nextcloud-custom:32.0.15` image。

```bash
mkdir nextcloud-perf
cd nextcloud-perf
git clone https://github.com/hmes98318/nextcloud-custom.git repository
git -C repository checkout 6d7c02efbbf5d4b58dfd260c402c67d96afbc2c0

mkdir -p nginx php php-fpm fail2ban diagnostics results io-test
ASSET_URL=https://raw.githubusercontent.com/hmes98318/blog/main/source/downloads/f6a24d91
for file in compose.yaml nginx/nextcloud.conf nginx/real-ip.conf \
  php/zz-tuning.ini php-fpm/nextcloud.conf fail2ban/nextcloud.local \
  diagnostics/configure.sh diagnostics/opcache.php diagnostics/sample.php \
  diagnostics/db-metrics.sql diagnostics/io.sh bench.py; do
  curl -fsS "$ASSET_URL/$file" -o "$file"
done
cp repository/overlay/nginx/conf.d/nextcloud.inc nginx/nextcloud.inc
sed -i 's/"none"/"noindex, nofollow"/' nginx/nextcloud.inc

umask 077
{
  echo "MARIADB_ROOT_PASSWORD=$(openssl rand -hex 24)"
  echo "MARIADB_PASSWORD=$(openssl rand -hex 24)"
  echo "REDIS_PASSWORD=$(openssl rand -hex 24)"
  echo "NC_TEST_ADMIN_PASSWORD=$(openssl rand -hex 24)"
} > .env

docker compose config --quiet
docker compose up -d
docker compose exec -T nextcloud sh -c '
  install -d -o www-data -g www-data /var/www/html/nextclouddata
  chown www-data:www-data /var/www/html/config /var/www/html/custom_apps
'
```

`.env` 儲存密碼，不要提交。這個自訂 image 已有 Nextcloud 程式；只掛載 config、data 與 custom_apps，不把空目錄蓋到整個 `/var/www/html`。新的 config named volume 會保留 image 裡的 `CAN_INSTALL`。

開啟 `http://127.0.0.1:18180`，填入：

| 欄位 | 值 |
| --- | --- |
| 管理員 | `perfadmin`；密碼用 `.env` 的 `NC_TEST_ADMIN_PASSWORD` |
| 資料目錄 | `/var/www/html/nextclouddata` |
| 資料庫類型 | MySQL／MariaDB |
| 資料庫使用者／名稱 | 都是 `nextcloud` |
| 資料庫密碼 | `.env` 的 `MARIADB_PASSWORD` |
| 資料庫主機 | `db:3306` |

![Nextcloud 安裝時連線 MariaDB](/img/blogs/f6a24d91/installation-mariadb.jpg)

安裝後跳過推薦的應用程式，設定 Redis、APCu 與 Cron：

```bash
docker compose exec -T -u www-data nextcloud sh /opt/diagnostics/configure.sh

# 沒有安裝 Preview Generator，移除其排程，保留 cron.php。
docker compose exec -T nextcloud sh -c \
  "sed -i '/occ preview:pre-generate/d' /var/spool/cron/crontabs/www-data"
docker compose restart nextcloud

docker compose exec -T -u www-data nextcloud \
  php -d apc.enable_cli=1 -f /var/www/html/cron.php
docker compose exec -T -u www-data nextcloud php occ status
```

在「管理設定 → 基本設定」確認 Cron 與最近執行時間。

![背景工作使用 Cron](/img/blogs/f6a24d91/background-jobs.jpg)

Compose 已設定 MariaDB 的 `READ-COMMITTED`、`ROW` 與慢速查詢記錄；資料庫與 Redis 的連接埠未對應到主機。測試入口使用本機 HTTP，正式環境的 HTTPS 與備份設定另見 [部署教學](/posts/4e1d9a72/)。重新建立容器後，診斷工具與移除預覽排程的操作須重做。

</details>
