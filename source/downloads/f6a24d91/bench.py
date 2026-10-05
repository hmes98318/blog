#!/usr/bin/env python3
"""Create a disposable WebDAV workload or measure directory-listing latency."""

import argparse
import base64
import csv
import getpass
import json
import math
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--user', required=True)
    parser.add_argument('--folder', default='PerfLab')
    parser.add_argument('--seed', action='store_true')
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--requests', type=int, default=48)
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--out', default='webdav-results.csv')
    args = parser.parse_args()

    if min(args.workers, args.requests, args.runs) < 1:
        parser.error('workers, requests and runs must be positive')

    password = os.environ.get('NC_BENCH_PASSWORD') or getpass.getpass(
        'App password: '
    )
    token = base64.b64encode(f'{args.user}:{password}'.encode()).decode()
    folder_url = (
        args.url.rstrip('/')
        + '/remote.php/dav/files/'
        + quote(args.user, safe='')
        + '/'
        + quote(args.folder, safe='')
        + '/'
    )

    def request(method, url, data=None):
        headers = {'Authorization': 'Basic ' + token}
        if method == 'PROPFIND':
            headers.update({'Depth': '1', 'Content-Type': 'application/xml'})

        req = Request(url, data=data, headers=headers, method=method)
        started = time.perf_counter()

        try:
            with urlopen(req, timeout=60) as response:
                body = response.read()
                return (
                    response.status,
                    (time.perf_counter() - started) * 1000,
                    len(body),
                )
        except HTTPError as error:
            return error.code, (time.perf_counter() - started) * 1000, 0
        except (OSError, TimeoutError):
            return 0, (time.perf_counter() - started) * 1000, 0

    if args.seed:
        status, _, _ = request('MKCOL', folder_url)
        if status != 201:
            raise SystemExit(
                f'MKCOL returned {status}; use a new, empty test folder'
            )

        def upload(index):
            return request(
                'PUT',
                folder_url + f'sample-{index:04d}.txt',
                b'N' * 4096,
            )

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            uploads = list(pool.map(upload, range(1000)))
        failures = [status for status, _, _ in uploads if status != 201]
        print(
            json.dumps({'created': 1000 - len(failures), 'failures': failures})
        )

        if failures:
            raise SystemExit(1)
        return

    propfind = (
        b'<?xml version="1.0"?>'
        b'<d:propfind xmlns:d="DAV:"><d:prop>'
        b'<d:getcontentlength/><d:getlastmodified/>'
        b'</d:prop></d:propfind>'
    )

    def listing(_):
        return request('PROPFIND', folder_url, propfind)

    for _ in range(6):
        status, _, _ = listing(0)
        if status != 207:
            raise SystemExit(
                f'Warm-up returned {status}; check URL and credentials'
            )

    rows = []
    for run in range(1, args.runs + 1):
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(listing, range(args.requests)))

        elapsed = time.perf_counter() - started
        times = sorted(duration for _, duration, _ in results)
        row = {
            'run': run,
            'concurrency': args.workers,
            'requests': args.requests,
            'success_207': sum(status == 207 for status, _, _ in results),
            'failed': sum(status != 207 for status, _, _ in results),
            'elapsed_s': round(elapsed, 3),
            'requests_per_s': round(args.requests / elapsed, 2),
            'mean_ms': round(statistics.mean(times), 2),
            'p50_ms': round(statistics.median(times), 2),
            'p95_ms': round(
                times[math.ceil(len(times) * 0.95) - 1],
                2,
            ),
            'bytes_per_response': results[0][2],
        }
        rows.append(row)
        print(json.dumps(row), flush=True)

    with open(args.out, 'w', newline='', encoding='utf-8') as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    if any(row['failed'] for row in rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
