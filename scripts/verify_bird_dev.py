import json, sqlite3, sys, os, collections, time, pathlib
ro = lambda p: sqlite3.connect(pathlib.Path(p).resolve().as_uri() + "?mode=ro", uri=True)
root = sys.argv[1]
dev = json.load(open(os.path.join(root, "dev.json"), encoding="utf-8"))
tables = json.load(open(os.path.join(root, "dev_tables.json"), encoding="utf-8"))
print("questions:", len(dev), "keys:", sorted(dev[0].keys()))
print("difficulty:", dict(collections.Counter(d.get("difficulty") for d in dev)))
print("schemas in dev_tables.json:", len(tables))
dbdir = os.path.join(root, "dev_databases")
for db in sorted(x for x in os.listdir(dbdir) if os.path.isdir(os.path.join(dbdir, x)) and not x.startswith((".", "__"))):
    p = os.path.join(dbdir, db, db + ".sqlite")
    con = ro(p)
    ok = con.execute("PRAGMA quick_check").fetchone()[0]
    nt = con.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
    print(f"  {db}: {os.path.getsize(p)//2**20} MB, {nt} tables, {ok}, desc csvs: {len(os.listdir(os.path.join(dbdir, db, 'database_description')))}")
    con.close()
fail = 0; t0 = time.time()
for d in dev:
    con = ro(os.path.join(dbdir, d['db_id'], d['db_id'] + '.sqlite'))
    try: con.execute(d["SQL"]).fetchall()
    except Exception as e: fail += 1; print("FAIL", d["question_id"], e)
    con.close()
print(f"gold SQL executed: {len(dev)-fail}/{len(dev)} ok in {time.time()-t0:.0f}s")
print("sample:", json.dumps(dev[0], ensure_ascii=False)[:500])
