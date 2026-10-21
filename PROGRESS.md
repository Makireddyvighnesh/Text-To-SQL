# Progress log

## 2026-10-21
- Created repo, `.gitignore` keeps all data out of git.
- Downloaded BIRD dev (dev_20240627): 1,534 questions (925 simple, 464 moderate, 145 challenging), 11 SQLite DBs, 1.4 GB.
- Verified: `PRAGMA quick_check` ok on all 11 DBs; all 1,534 gold SQL queries execute (148 s total, sequential).
- Train set (8.5 GB zip) not yet downloaded; 114 GB free on C:.
- Next: agree on RL environment design (observation / action / reward), then build it.
