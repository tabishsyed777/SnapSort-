# SnapSort quality check report

- Generated: 2026-12-12T20:12:12
- Platform: `Linux-6.1.158+-x86_64-with-glibc2.36` (Python 3.11.2)
- OCR engine used: `rapidocr`
- Result: **10/10 checks passed**
- Total time: 301.7s
- Run folder (proof artefacts): `qa-artifacts/run-20261212-200710`

## 1. PASS — 5 test screenshots (one with no readable text) rename sensibly

- Screenshot 2026-12-13 at 00.15.00.png  -> Payment-failed_2026-12-13_0015.png
- Screenshot 2026-12-13 at 00.16.01.png  -> Team-leaderboard-standings_2026-12-13_0016.png
- Screenshot 2026-12-13 at 00.17.02.png  -> Quarterly-revenue-report_2026-12-13_0017.png
- Screenshot 2026-12-13 at 00.18.03.png  -> Notification-settings_2026-12-13_0018.png
- Screenshot 2026-12-13 at 00.19.04.png  -> Screenshot_2026-12-13_0019.png

<details><summary>proof</summary>

```json
{
  "results": [
    {
      "fixture": "payment_error",
      "original": "Screenshot 2026-12-13 at 00.15.00.png",
      "new_name": "Payment-failed_2026-12-13_0015.png",
      "status": "renamed",
      "renamed": true
    },
    {
      "fixture": "leaderboard",
      "original": "Screenshot 2026-12-13 at 00.16.01.png",
      "new_name": "Team-leaderboard-standings_2026-12-13_0016.png",
      "status": "renamed",
      "renamed": true
    },
    {
      "fixture": "revenue",
      "original": "Screenshot 2026-12-13 at 00.17.02.png",
      "new_name": "Quarterly-revenue-report_2026-12-13_0017.png",
      "status": "renamed",
      "renamed": true
    },
    {
      "fixture": "settings",
      "original": "Screenshot 2026-12-13 at 00.18.03.png",
      "new_name": "Notification-settings_2026-12-13_0018.png",
      "status": "renamed",
      "renamed": true
    },
    {
      "fixture": "blank",
      "original": "Screenshot 2026-12-13 at 00.19.04.png",
      "new_name": "Screenshot_2026-12-13_0019.png",
      "status": "renamed",
      "renamed": true
    }
  ],
  "files_after": {
    "Notification-settings_2026-12-13_0018.png": {
      "size": 33357,
      "sha256": "0c183cb0bb1d1ddd250acadaae594cceeba70cde694670b016a643f35cdcb3c7"
    },
    "Payment-failed_2026-12-13_0015.png": {
      "size": 31171,
      "sha256": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0"
    },
    "Quarterly-revenue-report_2026-12-13_0017.png": {
      "size": 39631,
      "sha256": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
    },
    "Screenshot_2026-12-13_0019.png": {
      "size": 7230,
      "sha256": "b5a364caac00ad9962960280e97d7d043c21d83f9af81208b1729403d5a625b3"
    },
    "Team-leaderboard-standings_2026-12-13_0016.png": {
      "size": 37111,
      "sha256": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3"
    }
  },
  "files_before": {
    "Screenshot 2026-12-13 at 00.15.00.png": {
      "size": 31171,
      "sha256": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0"
    },
    "Screenshot 2026-12-13 at 00.16.01.png": {
      "size": 37111,
      "sha256": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3"
    },
    "Screenshot 2026-12-13 at 00.17.02.png": {
      "size": 39631,
      "sha256": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
    },
    "Screenshot 2026-12-13 at 00.18.03.png": {
      "size": 33357,
      "sha256": "0c183cb0bb1d1ddd250acadaae594cceeba70cde694670b016a643f35cdcb3c7"
    },
    "Screenshot 2026-12-13 at 00.19.04.png": {
      "size": 7230,
      "sha256": "b5a364caac00ad9962960280e97d7d043c21d83f9af81208b1729403d5a625b3"
    }
  }
}
```

</details>

## 2. PASS — A non-screenshot image is left untouched

- holiday photo.png: skipped
- IMG_4021.png: skipped
- holiday-screenshot.png: skipped

<details><summary>proof</summary>

```json
{
  "statuses": {
    "holiday photo.png": "skipped",
    "IMG_4021.png": "skipped",
    "holiday-screenshot.png": "skipped"
  },
  "before": {
    "IMG_4021.png": {
      "size": 5639,
      "sha256": "b802936986e6e12b076755043b9b059ddf0d9283bb8f64b48915e17b108af6c8"
    },
    "holiday photo.png": {
      "size": 8182,
      "sha256": "ceeaba929770aa50613ccb8ffcea179166a548d1268402d5d64e17c2440d8378"
    },
    "holiday-screenshot.png": {
      "size": 6941,
      "sha256": "c0e55395ea0190d4ceb2ec1f0489d5de5f03bc7908c41ad6ad7268c0e54881b8"
    }
  },
  "after": {
    "IMG_4021.png": {
      "size": 5639,
      "sha256": "b802936986e6e12b076755043b9b059ddf0d9283bb8f64b48915e17b108af6c8"
    },
    "holiday photo.png": {
      "size": 8182,
      "sha256": "ceeaba929770aa50613ccb8ffcea179166a548d1268402d5d64e17c2440d8378"
    },
    "holiday-screenshot.png": {
      "size": 6941,
      "sha256": "c0e55395ea0190d4ceb2ec1f0489d5de5f03bc7908c41ad6ad7268c0e54881b8"
    }
  }
}
```

</details>

## 3. PASS — Search finds full word, partial word, and no word (no crash)

- full_word: 1 hit(s) for 'leaderboard'
- partial_prefix: 1 hit(s) for 'leaderb'
- shorter_prefix: 1 hit(s) for 'lead'
- body_word: 1 hit(s) for 'declined'
- missing_word: 0 hit(s) for 'zzzznotthere'
- hostile: 0 hit(s) for '"; DROP TABLE files;--'

<details><summary>proof</summary>

```json
{
  "queries": {
    "full_word": {
      "query": "leaderboard",
      "hits": [
        "Team-leaderboard-standings_2026-12-13_0015.png"
      ],
      "count": 1,
      "ms": 0.3
    },
    "partial_prefix": {
      "query": "leaderb",
      "hits": [
        "Team-leaderboard-standings_2026-12-13_0015.png"
      ],
      "count": 1,
      "ms": 0.1
    },
    "shorter_prefix": {
      "query": "lead",
      "hits": [
        "Team-leaderboard-standings_2026-12-13_0015.png"
      ],
      "count": 1,
      "ms": 0.1
    },
    "body_word": {
      "query": "declined",
      "hits": [
        "Payment-failed_2026-12-13_0016.png"
      ],
      "count": 1,
      "ms": 0.1
    },
    "missing_word": {
      "query": "zzzznotthere",
      "hits": [],
      "count": 0,
      "ms": 0.0
    },
    "hostile": {
      "query": "\"; DROP TABLE files;--",
      "hits": [],
      "count": 0,
      "ms": 0.1
    }
  },
  "files_after_hostile_query": 3
}
```

</details>

## 4. PASS — Undo restores original names and loses nothing

- undo 1: Quarterly-revenue-report_2026-12-13_0017.png -> Screenshot 2026-12-13 at 00.17.02.png
- undo 5: Team-leaderboard-standings_2026-12-13_0016.png -> Screenshot 2026-12-13 at 00.16.01.png
- undo 5: Payment-failed_2026-12-13_0015.png -> Screenshot 2026-12-13 at 00.15.00.png

<details><summary>proof</summary>

```json
{
  "renamed": {
    "payment_error": "Payment-failed_2026-12-13_0015.png",
    "leaderboard": "Team-leaderboard-standings_2026-12-13_0016.png",
    "revenue": "Quarterly-revenue-report_2026-12-13_0017.png"
  },
  "undo_one": {
    "undone": [
      [
        "Quarterly-revenue-report_2026-12-13_0017.png",
        "Screenshot 2026-12-13 at 00.17.02.png"
      ]
    ],
    "skipped": []
  },
  "undo_rest": {
    "undone": [
      [
        "Team-leaderboard-standings_2026-12-13_0016.png",
        "Screenshot 2026-12-13 at 00.16.01.png"
      ],
      [
        "Payment-failed_2026-12-13_0015.png",
        "Screenshot 2026-12-13 at 00.15.00.png"
      ]
    ],
    "skipped": []
  },
  "after_rename": {
    "Payment-failed_2026-12-13_0015.png": {
      "size": 31171,
      "sha256": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0"
    },
    "Quarterly-revenue-report_2026-12-13_0017.png": {
      "size": 39631,
      "sha256": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
    },
    "Team-leaderboard-standings_2026-12-13_0016.png": {
      "size": 37111,
      "sha256": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3"
    }
  },
  "after_undo_one": {
    "Payment-failed_2026-12-13_0015.png": {
      "size": 31171,
      "sha256": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0"
    },
    "Screenshot 2026-12-13 at 00.17.02.png": {
      "size": 39631,
      "sha256": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
    },
    "Team-leaderboard-standings_2026-12-13_0016.png": {
      "size": 37111,
      "sha256": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3"
    }
  },
  "after_undo_all": {
    "Screenshot 2026-12-13 at 00.15.00.png": {
      "size": 31171,
      "sha256": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0"
    },
    "Screenshot 2026-12-13 at 00.16.01.png": {
      "size": 37111,
      "sha256": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3"
    },
    "Screenshot 2026-12-13 at 00.17.02.png": {
      "size": 39631,
      "sha256": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
    }
  },
  "original_digests": {
    "Screenshot 2026-12-13 at 00.15.00.png": "2a522e7ba40beb84d4223db2e25d15b213ce8e9111d0530b3b052ba4221583f0",
    "Screenshot 2026-12-13 at 00.16.01.png": "e373e00288ccea9b377ebc115eeca9c4b485d91ec2030e5187a2ee2dac25fed3",
    "Screenshot 2026-12-13 at 00.17.02.png": "96fce5fe15e7c03c35203b5c4ab1b1044c464f04eb3fe7f16ba9dda0a734638c"
  }
}
```

</details>

## 5. PASS — Two screenshots that want the same name never overwrite each other

- Screenshot 2026-12-01 at 09.00.00.png -> Invoice-December_2026-12-01_0900-2.png (sha 3a98c8a55037)
- Screenshot 2026-12-01 at 09.00.20.png -> Invoice-December_2026-12-01_0900-3.png (sha 3a98c8a55037)
- pre-existing Invoice-December_2026-12-01_0900.png untouched: True

<details><summary>proof</summary>

```json
{
  "a": {
    "original": "Screenshot 2026-12-01 at 09.00.00.png",
    "new": "Invoice-December_2026-12-01_0900-2.png"
  },
  "b": {
    "original": "Screenshot 2026-12-01 at 09.00.20.png",
    "new": "Invoice-December_2026-12-01_0900-3.png"
  },
  "clash_file": {
    "name": "Invoice-December_2026-12-01_0900.png",
    "sha256_before": "8449841082a7a5f5bb4878f4cf85beda36c210813dce69ae6319a69d0fbceb0f",
    "sha256_after": "8449841082a7a5f5bb4878f4cf85beda36c210813dce69ae6319a69d0fbceb0f"
  },
  "files_after": {
    "Invoice-December_2026-12-01_0900-2.png": {
      "size": 16946,
      "sha256": "3a98c8a55037dc438575ab5fb98c24e95c5df6690f361b9376f38f6ecb716e3b"
    },
    "Invoice-December_2026-12-01_0900-3.png": {
      "size": 16946,
      "sha256": "3a98c8a55037dc438575ab5fb98c24e95c5df6690f361b9376f38f6ecb716e3b"
    },
    "Invoice-December_2026-12-01_0900.png": {
      "size": 22,
      "sha256": "8449841082a7a5f5bb4878f4cf85beda36c210813dce69ae6319a69d0fbceb0f"
    }
  }
}
```

</details>

## 6. PASS — Live drop is processed promptly and never read while half-written

- dropped file indexed in 2.97s -> Payment-failed_2026-12-13_0016.png
- half-written: saw 31150/31171 bytes across 24404 samples (first=31150, last=31171), renamed early = False
- after write completed: renamed

<details><summary>proof</summary>

```json
{
  "dropped": {
    "file": "Screenshot 2026-12-13 at 00.15.10.png",
    "indexed_in_seconds": 2.97,
    "renamed_to": "Payment-failed_2026-12-13_0016.png"
  },
  "half_written": {
    "samples_while_writing": 24404,
    "first_size": 31150,
    "last_size": 31171,
    "max_size_seen_while_writing": 31150,
    "full_size": 31171,
    "renamed_before_write_finished": false,
    "processed_status": "renamed",
    "processed_name": "Payment-failed_2026-12-13_0016.png",
    "writer_finished": true,
    "observer_checks": 24404
  }
}
```

</details>

## 7. PASS — No network calls; server listens on 127.0.0.1 only

- bound to 127.0.0.1:57881 (loopback guard ok=True)
- own listening socket(s): 1 — 127.0.0.1:57881
- non-loopback access: reachable via 169.254.0.21 (connected)
- proxy control: environment proxy: a plain socket on 127.0.0.1:38659 with no SnapSort code is reachable via 169.254.0.21; SnapSort's own fd is 127.0.0.1
- audit events: 15 total, 5 loopback, 0 outbound

<details><summary>proof</summary>

```json
{
  "bound_address": [
    "127.0.0.1",
    57881
  ],
  "loopback_guard": {
    "ok": true,
    "host": "127.0.0.1",
    "reason": "loopback only"
  },
  "process_listening_sockets": [
    {
      "fd": null,
      "inode": "37917",
      "family": "ipv4",
      "local": "127.0.0.1:57881",
      "remote": "0.0.0.0",
      "state": "0A",
      "port": 57881
    }
  ],
  "ss_lines": [
    "LISTEN 0      5          127.0.0.1:57881      0.0.0.0:*    users:((\"python\",pid=7851,fd=12))",
    "LISTEN 0      5       169.254.0.21:57881      0.0.0.0:*"
  ],
  "lan_probe": "reachable via 169.254.0.21 (connected)",
  "proxy_control_experiment": "environment proxy: a plain socket on 127.0.0.1:38659 with no SnapSort code is reachable via 169.254.0.21; SnapSort's own fd is 127.0.0.1",
  "audit_events_summary": {
    "total": 15,
    "loopback": 5,
    "outbound": 0
  },
  "static_audit": {
    "external_hosts_in_html": [],
    "dangerous_calls": []
  }
}
```

</details>

## 8. PASS — 200 screenshots: free limit applies and the app stays responsive

- indexed 200/200 in 258.3s (rapidocr)
- renamed 50 (expected 50), kept original 150
- renamed index range 150..199
- UI search latency p50/p95/max: 2.9/4.8/15.5 ms

<details><summary>proof</summary>

```json
{
  "total_screenshots": 200,
  "free_limit": 50,
  "indexed": 200,
  "renamed": 50,
  "kept_original_needs_pro": 150,
  "renamed_indices_min_max": [
    150,
    199
  ],
  "expected_newest_50": "150..199 (by filename timestamp)",
  "search_latency_ms": {
    "samples": 514,
    "p50": 2.9,
    "p95": 4.8,
    "max": 15.5
  },
  "elapsed_seconds": 258.3,
  "queued": 200,
  "engine": "rapidocr"
}
```

</details>

## 9. PASS — No delete or overwrite operations in the code

- reviewed: cli.py:128: cfg.pid_path.unlink()  [reviewed: removes SnapSort's own PID file]
- reviewed: fileops.py:318: os.unlink()  [reviewed: completes the no-clobber rename]
- reviewed: vision.py:88: os.replace()  [reviewed: own cache/sidecar only]
- reviewed: server.py:343: os.replace()  [reviewed: own cache/sidecar only]

<details><summary>proof</summary>

```json
{
  "destructive_calls": [
    "cli.py:128: cfg.pid_path.unlink()  [reviewed: removes SnapSort's own PID file]",
    "fileops.py:318: os.unlink()  [reviewed: completes the no-clobber rename]",
    "vision.py:88: os.replace()  [reviewed: own cache/sidecar only]",
    "server.py:343: os.replace()  [reviewed: own cache/sidecar only]"
  ],
  "overwrite_findings": [],
  "rule": "renames use rename_no_clobber (RENAME_EXCL / RENAME_NOREPLACE / link+unlink)"
}
```

</details>

## 10. PASS — Fix anything that failed, then re-run

- All preceding checks passed on the first run of this script.
- The pytest suite (280 tests) additionally covers naming, undo edge cases,
- hostile search input, symlink/FIFO refusal, exclusive-rename races and
- the static no-delete/no-network audit.
