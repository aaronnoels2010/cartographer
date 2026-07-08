"""Vertical slicing over the index.

Pipeline: closures -> kernel extraction -> closure clustering ->
data-seam detection -> sizing (split/merge advisories) -> manifests.
Deterministic; LLM agents only review the outputs.
"""
import json
import os
from collections import defaultdict
from pathlib import Path

from . import db as dbm

TOKENS_PER_LINE = 12  # rough prose+code average for context budgeting


# ------------------------------------------------------------- closures

def compute_closures(con):
    """BFS from each entrypoint file over the refs graph."""
    graph = defaultdict(set)
    for r in con.execute("SELECT src,dst FROM refs"):
        graph[r["src"]].add(r["dst"])
    con.execute("DELETE FROM closures")
    eps = con.execute("SELECT id,file FROM entrypoints").fetchall()
    closures = {}
    for ep in eps:
        seen, stack = {ep["file"]}, [ep["file"]]
        while stack:
            cur = stack.pop()
            for nxt in graph.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        closures[ep["id"]] = seen
        con.executemany("INSERT OR IGNORE INTO closures VALUES(?,?)",
                        [(ep["id"], f) for f in seen])
    con.commit()
    return closures


# ------------------------------------------------------------- kernel

def extract_kernel(con, threshold=0.30, min_spread=2, pkg_depth=1):
    """Kernel = shared infrastructure that belongs to no vertical slice.

    Definition (deterministic, no clustering dependence): a file is a
    kernel *seed* if the files that import it directly span at least
    `min_spread` distinct packages other than its own (package = first
    `pkg_depth` path components), and at least `threshold` of all
    packages when the repo has many. The kernel is the forward
    dependency closure of the seeds — a util used only by another
    kernel util still belongs to the kernel.
    """
    def pkg(p):
        return "/".join(p.replace("\\", "/").split("/")[:pkg_depth])

    files = [r["path"] for r in con.execute("SELECT path FROM files")]
    all_pkgs = {pkg(f) for f in files}
    need = max(min_spread, int(threshold * len(all_pkgs)))

    rev = defaultdict(set)
    fwd = defaultdict(set)
    for r in con.execute("SELECT src,dst FROM refs"):
        rev[r["dst"]].add(r["src"])
        fwd[r["src"]].add(r["dst"])

    seeds = set()
    for f in files:
        spread = {pkg(s) for s in rev.get(f, ()) if pkg(s) != pkg(f)}
        if len(spread) >= need:
            seeds.add(f)

    kernel, stack = set(seeds), list(seeds)
    while stack:
        cur = stack.pop()
        for nxt in fwd.get(cur, ()):
            if nxt not in kernel:
                kernel.add(nxt)
                stack.append(nxt)
    return kernel


# ------------------------------------------------------------- cluster

def jaccard(a, b):
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def cluster_entrypoints(closures, kernel, sim_threshold=0.35):
    """Union-find over pairs of entrypoints whose kernel-stripped
    closures overlap above the threshold."""
    ids = sorted(closures)
    stripped = {i: closures[i] - kernel for i in ids}
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = ids[i], ids[j]
            if jaccard(stripped[a], stripped[b]) >= sim_threshold:
                union(a, b)

    clusters = defaultdict(list)
    for i in ids:
        clusters[find(i)].append(i)
    # cluster -> (entrypoint ids, unique file set)
    out = []
    for members in clusters.values():
        files = set()
        for m in members:
            files |= stripped[m]
        out.append({"entrypoints": sorted(members), "files": files})
    out.sort(key=lambda c: -len(c["entrypoints"]))
    return out


# ------------------------------------------------------------- seams

def detect_seams(con, clusters):
    """Tables written by more than one cluster are seams requiring an
    explicit human decision before migration."""
    writes = defaultdict(set)  # table -> cluster indices
    file_writes = defaultdict(set)  # file -> tables written
    for r in con.execute("SELECT file, table_name FROM db_touch WHERE mode='write'"):
        file_writes[r["file"]].add(r["table_name"])
    for idx, c in enumerate(clusters):
        for f in c["files"]:
            for t in file_writes.get(f, ()):
                writes[t].add(idx)
    seams = {t: sorted(cs) for t, cs in writes.items() if len(cs) > 1}
    owned = {t: list(cs)[0] for t, cs in writes.items() if len(cs) == 1}
    return seams, owned


# ------------------------------------------------------------- sizing

def size_clusters(con, clusters, budget_tokens=60000):
    loc = {r["path"]: r["loc"] for r in con.execute("SELECT path,loc FROM files")}
    for c in clusters:
        c["loc"] = sum(loc.get(f, 0) for f in c["files"])
        c["token_estimate"] = c["loc"] * TOKENS_PER_LINE
        c["advisory"] = ("split" if c["token_estimate"] > budget_tokens
                         else "merge_candidate" if c["token_estimate"] < budget_tokens * 0.05
                         and len(c["entrypoints"]) <= 1
                         else "ok")
    return clusters


# ------------------------------------------------------------- ordering

def order_slices(con, clusters, kernel):
    """Leaf-first ordering by inter-cluster dependency count; runtime
    hits (layer 4, if loaded) break ties low-traffic-first for pilots."""
    file_to_cluster = {}
    for idx, c in enumerate(clusters):
        for f in c["files"]:
            file_to_cluster[f] = idx
    dep_out = defaultdict(set)
    for r in con.execute("SELECT src,dst FROM refs"):
        cs, cd = file_to_cluster.get(r["src"]), file_to_cluster.get(r["dst"])
        if cs is not None and cd is not None and cs != cd:
            dep_out[cs].add(cd)
    hits = {}
    for r in con.execute(
            "SELECT e.id, COALESCE(e.runtime_hits,0) h FROM entrypoints e"):
        hits[r["id"]] = r["h"]
    for idx, c in enumerate(clusters):
        c["depends_on"] = sorted(dep_out.get(idx, ()))
        c["runtime_hits"] = sum(hits.get(e, 0) for e in c["entrypoints"])
    return sorted(range(len(clusters)),
                  key=lambda i: (len(clusters[i]["depends_on"]),
                                 clusters[i]["runtime_hits"]))


# ------------------------------------------------------------- manifests

def write_partition(con, out_dir, kernel_threshold=0.30,
                    sim_threshold=0.35, budget_tokens=60000):
    out = Path(out_dir)
    (out / "slices").mkdir(parents=True, exist_ok=True)
    closures = compute_closures(con)
    kernel = extract_kernel(con, kernel_threshold)
    clusters = cluster_entrypoints(closures, kernel, sim_threshold)
    clusters = size_clusters(con, clusters, budget_tokens)
    seams, owned = detect_seams(con, clusters)
    order = order_slices(con, clusters, kernel)

    ep_meta = {r["id"]: dict(r) for r in con.execute(
        "SELECT id,kind,name,file,line FROM entrypoints")}
    hashes = {r["path"]: r["hash"] for r in con.execute("SELECT path,hash FROM files")}
    reads = defaultdict(set)
    for r in con.execute("SELECT file, table_name FROM db_touch WHERE mode='read'"):
        reads[r["file"]].add(r["table_name"])
    writes = defaultdict(set)
    for r in con.execute("SELECT file, table_name FROM db_touch WHERE mode='write'"):
        writes[r["file"]].add(r["table_name"])

    con.execute("DELETE FROM slices")
    con.execute("DELETE FROM slice_files")
    con.execute("DELETE FROM slice_entrypoints")

    manifests = []
    # foundation slice for the kernel
    if kernel:
        _record(con, "slice-000", "shared-kernel", "foundation", kernel, [], hashes)
        m = {
            "slice_id": "slice-000", "name": "shared-kernel",
            "kind": "foundation", "migration_order": 0,
            "entrypoints": [], "files": _filelist(kernel, hashes),
            "tables_owned": [], "tables_read": [],
            "seam_decisions_required": [],
            "depends_on": [],
            "token_estimate": sum(
                r["loc"] for r in con.execute("SELECT loc FROM files WHERE path IN (%s)"
                % ",".join("?" * len(kernel)), sorted(kernel))) * TOKENS_PER_LINE,
            "notes": "Migrate first as libraries with pinned, contract-tested APIs.",
        }
        _dump(out / "slices" / "slice-000.manifest.json", m)
        manifests.append(m)

    for rank, idx in enumerate(order, start=1):
        c = clusters[idx]
        sid = f"slice-{rank:03d}"
        eps = [ep_meta[e] for e in c["entrypoints"]]
        name = _slice_name(eps, sid)
        _record(con, sid, name, "vertical", c["files"], c["entrypoints"], hashes,
                c["token_estimate"])
        c_tables_owned = sorted(t for t, o in owned.items() if o == idx)
        c_tables_read = sorted({t for f in c["files"] for t in reads.get(f, ())})
        c_seams = sorted(t for t, cs in seams.items() if idx in cs)
        m = {
            "slice_id": sid, "name": name, "kind": "vertical",
            "migration_order": rank,
            "entrypoints": [{"kind": e["kind"], "name": e["name"],
                             "file": e["file"], "line": e["line"]} for e in eps],
            "files": _filelist(c["files"], hashes),
            "tables_owned": c_tables_owned,
            "tables_read": c_tables_read,
            "seam_decisions_required": c_seams,
            "depends_on": [f"slice-{order.index(d)+1:03d}"
                           for d in c["depends_on"] if d in order],
            "token_estimate": c["token_estimate"],
            "sizing_advisory": c["advisory"],
            "runtime_hits": c["runtime_hits"],
            "behavioral_inventory": None,  # generated just-in-time at migration
        }
        _dump(out / "slices" / f"{sid}.manifest.json", m)
        manifests.append(m)
    con.commit()

    reports = validate_partition(con, out)
    summary = {
        "kernel_files": len(kernel),
        "vertical_slices": len(clusters),
        "seams": seams,
        "coverage": reports["coverage"],
        "overlap_pairs": reports["overlap_pairs"],
    }
    _dump(out / "partition_summary.json", summary)
    return summary


def _slice_name(eps, fallback):
    prefixes = [e["name"].split()[-1].strip("/").split("/")[0]
                for e in eps if e["kind"] == "http_route" and " " in e["name"]]
    if prefixes:
        best = max(set(prefixes), key=prefixes.count)
        if best:
            return best
    if eps:
        return os.path.dirname(eps[0]["file"]).replace("/", "-") or fallback
    return fallback


def _filelist(files, hashes):
    return [{"path": f, "hash": hashes.get(f)} for f in sorted(files)]


def _record(con, sid, name, kind, files, eps, hashes, tokens=None):
    con.execute("INSERT INTO slices(id,name,kind,token_estimate) VALUES(?,?,?,?)",
                (sid, name, kind, tokens))
    con.executemany("INSERT OR IGNORE INTO slice_files VALUES(?,?)",
                    [(sid, f) for f in files])
    con.executemany("INSERT OR IGNORE INTO slice_entrypoints VALUES(?,?)",
                    [(sid, e) for e in eps])


def _dump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2))


# ------------------------------------------------------------- validate

def validate_partition(con, out_dir):
    all_files = {r["path"] for r in con.execute(
        "SELECT path FROM files WHERE status != 'excluded'")}
    assigned = defaultdict(list)
    for r in con.execute("SELECT slice_id, file FROM slice_files"):
        assigned[r["file"]].append(r["slice_id"])
    orphans = sorted(all_files - set(assigned))
    multi = {f: s for f, s in assigned.items() if len(s) > 1}

    overlap_pairs = defaultdict(int)
    for f, slices in multi.items():
        slices = sorted(slices)
        for i in range(len(slices)):
            for j in range(i + 1, len(slices)):
                overlap_pairs[f"{slices[i]}|{slices[j]}"] += 1

    report = {
        "coverage": {
            "total_files": len(all_files),
            "assigned": len(assigned),
            "orphans": orphans,
        },
        "overlap_pairs": dict(sorted(overlap_pairs.items(),
                                     key=lambda kv: -kv[1])),
        "shared_files": {f: sorted(s) for f, s in sorted(multi.items())},
    }
    _dump(Path(out_dir) / "validation_report.json", report)
    return report
