"""cartographer CLI — the ONLY interface agents use to query the index.

Agents never open the SQLite db or walk the raw tree; every command
returns bounded, ranked JSON so 'triage broadly, read narrow' is
enforced mechanically.
"""
import argparse
import json
import sys

from . import db as dbm
from . import indexer, slicer


def _p(obj):
    print(json.dumps(obj, indent=2))


def cmd_index(a):
    _p(indexer.full_index(a.db, a.repo))


def cmd_reindex(a):
    _p(indexer.reindex_incremental(a.db, a.repo))


def cmd_stats(a):
    con = dbm.connect(a.db)
    _p({
        "files": con.execute("SELECT COUNT(*) c FROM files").fetchone()["c"],
        "loc": con.execute("SELECT SUM(loc) c FROM files").fetchone()["c"],
        "symbols": con.execute("SELECT COUNT(*) c FROM symbols").fetchone()["c"],
        "edges": con.execute("SELECT COUNT(*) c FROM refs").fetchone()["c"],
        "entrypoints": con.execute("SELECT COUNT(*) c FROM entrypoints").fetchone()["c"],
        "by_lang": {r["lang"]: r["c"] for r in con.execute(
            "SELECT lang, COUNT(*) c FROM files GROUP BY lang")},
        "indexed_at": dbm.get_meta(con, "indexed_at"),
    })


def cmd_entrypoints(a):
    con = dbm.connect(a.db)
    q = "SELECT id,kind,name,file,line,runtime_hits FROM entrypoints"
    args = []
    if a.kind:
        q += " WHERE kind=?"
        args.append(a.kind)
    q += " ORDER BY kind,name LIMIT ?"
    args.append(a.limit)
    _p([dict(r) for r in con.execute(q, args)])


def cmd_refs(a):
    con = dbm.connect(a.db)
    direction = ("dst", "src") if a.reverse else ("src", "dst")
    rows = con.execute(
        f"SELECT {direction[1]} f, kind, confidence FROM refs"
        f" WHERE {direction[0]} LIKE ? LIMIT ?",
        (f"%{a.file}%", a.limit)).fetchall()
    _p([dict(r) for r in rows])


def cmd_symbol(a):
    con = dbm.connect(a.db)
    rows = con.execute(
        "SELECT file,name,kind,line,exported FROM symbols WHERE name LIKE ?"
        " ORDER BY exported DESC LIMIT ?", (a.name, a.limit)).fetchall()
    _p([dict(r) for r in rows])


def cmd_closure(a):
    con = dbm.connect(a.db)
    rows = con.execute(
        "SELECT c.file, f.loc FROM closures c JOIN files f ON f.path=c.file"
        " WHERE c.entrypoint_id=? ORDER BY f.loc DESC LIMIT ?",
        (a.entrypoint_id, a.limit)).fetchall()
    _p([dict(r) for r in rows])


def cmd_partition(a):
    con = dbm.connect(a.db)
    _p(slicer.write_partition(
        con, a.out, kernel_threshold=a.kernel_threshold,
        sim_threshold=a.sim_threshold, budget_tokens=a.budget))


def cmd_validate(a):
    con = dbm.connect(a.db)
    _p(slicer.validate_partition(con, a.out))


def cmd_slice_context(a):
    """Bounded context bundle for one slice: manifest facts + top files by
    LOC, trimmed to a token budget. This is what a migration agent reads
    FIRST, before opening any source file."""
    con = dbm.connect(a.db)
    files = [dict(r) for r in con.execute(
        "SELECT f.path, f.loc, f.lang, f.churn_12m FROM slice_files s"
        " JOIN files f ON f.path=s.file WHERE s.slice_id=?"
        " ORDER BY f.loc DESC", (a.slice_id,))]
    budget_lines = a.budget // 12
    keep, used = [], 0
    for f in files:
        if used + f["loc"] > budget_lines:
            f["included"] = False
        else:
            f["included"] = True
            used += f["loc"]
        keep.append(f)
    eps = [dict(r) for r in con.execute(
        "SELECT e.kind,e.name,e.file,e.line FROM slice_entrypoints se"
        " JOIN entrypoints e ON e.id=se.entrypoint_id WHERE se.slice_id=?",
        (a.slice_id,))]
    _p({"slice_id": a.slice_id, "entrypoints": eps,
        "files": keep, "budget_lines": budget_lines, "lines_included": used})


def cmd_dead(a):
    con = dbm.connect(a.db)
    rows = con.execute(
        "SELECT path, loc, last_commit, churn_12m FROM files"
        " WHERE churn_12m=0 AND path NOT IN (SELECT file FROM closures)"
        " ORDER BY loc DESC LIMIT ?", (a.limit,)).fetchall()
    _p([dict(r) for r in rows])


def cmd_load_hits(a):
    """Load layer-4 runtime evidence: JSON map of entrypoint name -> hits."""
    con = dbm.connect(a.db)
    hits = json.load(open(a.file))
    n = 0
    for name, count in hits.items():
        n += con.execute(
            "UPDATE entrypoints SET runtime_hits=? WHERE name=?",
            (count, name)).rowcount
    con.commit()
    _p({"updated": n})


def main():
    ap = argparse.ArgumentParser(prog="cartographer")
    ap.add_argument("--db", default=".cartographer/index.db")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("index"); s.add_argument("repo"); s.set_defaults(f=cmd_index)
    s = sub.add_parser("reindex"); s.add_argument("repo"); s.set_defaults(f=cmd_reindex)
    s = sub.add_parser("stats"); s.set_defaults(f=cmd_stats)
    s = sub.add_parser("entrypoints"); s.add_argument("--kind")
    s.add_argument("--limit", type=int, default=50); s.set_defaults(f=cmd_entrypoints)
    s = sub.add_parser("refs"); s.add_argument("file")
    s.add_argument("--reverse", action="store_true")
    s.add_argument("--limit", type=int, default=50); s.set_defaults(f=cmd_refs)
    s = sub.add_parser("symbol"); s.add_argument("name")
    s.add_argument("--limit", type=int, default=25); s.set_defaults(f=cmd_symbol)
    s = sub.add_parser("closure"); s.add_argument("entrypoint_id", type=int)
    s.add_argument("--limit", type=int, default=100); s.set_defaults(f=cmd_closure)
    s = sub.add_parser("partition"); s.add_argument("--out", default=".cartographer")
    s.add_argument("--kernel-threshold", type=float, default=0.30)
    s.add_argument("--sim-threshold", type=float, default=0.35)
    s.add_argument("--budget", type=int, default=60000); s.set_defaults(f=cmd_partition)
    s = sub.add_parser("validate"); s.add_argument("--out", default=".cartographer")
    s.set_defaults(f=cmd_validate)
    s = sub.add_parser("slice-context"); s.add_argument("slice_id")
    s.add_argument("--budget", type=int, default=60000)
    s.set_defaults(f=cmd_slice_context)
    s = sub.add_parser("dead"); s.add_argument("--limit", type=int, default=100)
    s.set_defaults(f=cmd_dead)
    s = sub.add_parser("load-hits"); s.add_argument("file")
    s.set_defaults(f=cmd_load_hits)

    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
