"""Deterministic index layers 0-3. No LLM involvement.

Layer 0: file inventory + git metadata
Layer 1: symbols and imports (regex-based, per-language; marked confidence)
Layer 2: dependency graph (import resolution) + SQL table touch detection
Layer 3: entry point enumeration (framework heuristics)
"""
import hashlib
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from . import db as dbm

LANG_BY_EXT = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".mjs": "javascript",
    ".java": "java", ".kt": "kotlin", ".cs": "csharp", ".go": "go",
    ".rb": "ruby", ".php": "php", ".sql": "sql", ".vue": "javascript",
    ".cshtml": "razor", ".aspx": "webforms", ".ascx": "webforms",
    ".master": "webforms", ".asax": "webforms", ".csproj": "msbuild",
    ".config": "dotnet_config",
}
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "target",
             "__pycache__", ".venv", "venv", ".idea", ".vscode", "bin", "obj"}

# ---------------------------------------------------------------- layer 0

def _git(repo, *args):
    try:
        out = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                             text=True, timeout=600)
        return out.stdout if out.returncode == 0 else ""
    except Exception:
        return ""


def layer0_inventory(con, repo: str):
    repo = os.path.abspath(repo)
    files = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            ext = os.path.splitext(n)[1].lower()
            if ext not in LANG_BY_EXT:
                continue
            p = os.path.join(root, n)
            rel = os.path.relpath(p, repo)
            try:
                data = open(p, "rb").read()
            except OSError:
                continue
            status = ("excluded" if LANG_BY_EXT[ext] in
                      ("msbuild", "dotnet_config") else "active")
            files.append((
                rel, LANG_BY_EXT[ext], status,
                data.count(b"\n") + 1, len(data),
                hashlib.sha1(data).hexdigest(),
            ))
    con.executemany(
        "INSERT INTO files(path,lang,status,loc,bytes,hash) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(path) DO UPDATE SET lang=excluded.lang, loc=excluded.loc,"
        " bytes=excluded.bytes, hash=excluded.hash, status=excluded.status", files)

    # git churn + last commit + top author, single log pass
    since = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
    log = _git(repo, "log", f"--since={since}", "--name-only",
               "--pretty=format:@@%an")
    churn, authors = Counter(), defaultdict(Counter)
    author = None
    for line in log.splitlines():
        if line.startswith("@@"):
            author = line[2:]
        elif line.strip():
            churn[line.strip()] += 1
            if author:
                authors[line.strip()][author] += 1
    for path, n in churn.items():
        top = authors[path].most_common(1)
        con.execute("UPDATE files SET churn_12m=?, top_author=? WHERE path=?",
                    (n, top[0][0] if top else None, path))
    last = _git(repo, "log", "--name-only", "--pretty=format:@@%cs")
    date = None
    seen = set()
    for line in last.splitlines():
        if line.startswith("@@"):
            date = line[2:]
        elif line.strip() and line.strip() not in seen:
            seen.add(line.strip())
            con.execute("UPDATE files SET last_commit=? WHERE path=?",
                        (date, line.strip()))
    dbm.set_meta(con, "repo_root", repo)
    con.commit()
    return len(files)

# ---------------------------------------------------------------- layer 1

IMPORT_PATTERNS = {
    "python": [re.compile(r"^\s*from\s+([\w.]+)\s+import", re.M),
               re.compile(r"^\s*import\s+([\w.]+)", re.M)],
    "javascript": [re.compile(r"""(?:import[^'"]*|require\s*\(\s*)['"]([^'"]+)['"]""")],
    "typescript": [re.compile(r"""(?:import[^'"]*|require\s*\(\s*)['"]([^'"]+)['"]""")],
    "java": [re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+);", re.M)],
    "kotlin": [re.compile(r"^\s*import\s+([\w.]+)", re.M)],
    "csharp": [re.compile(r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;", re.M)],
    "razor": [re.compile(r"@(?:using|model|inherits)\s+([\w.<>]+)", re.M)],
    "webforms": [re.compile(r'(?:Inherits|CodeBehind|CodeFile|Src)\s*=\s*"([^"]+)"')],
    "msbuild": [re.compile(r'<ProjectReference\s+Include="([^"]+)"')],
    "go": [re.compile(r'"([\w./-]+)"')],
}
SYMBOL_PATTERNS = {
    "python": re.compile(r"^(?:class|def|async def)\s+(\w+)", re.M),
    "javascript": re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:class|function|const|let)\s+(\w+)", re.M),
    "typescript": re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?"
        r"(?:class|interface|function|const|enum|type)\s+(\w+)", re.M),
    "java": re.compile(r"(?:class|interface|enum|record)\s+(\w+)"),
    "kotlin": re.compile(r"(?:class|interface|object|fun)\s+(\w+)"),
    "csharp": re.compile(r"(?:class|interface|struct|record|enum)\s+(\w+)"),
    "go": re.compile(r"^func\s+(?:\([^)]+\)\s+)?(\w+)|^type\s+(\w+)", re.M),
}


def _read(repo, rel):
    try:
        return open(os.path.join(repo, rel), errors="replace").read()
    except OSError:
        return ""


def layer1_symbols(con):
    repo = dbm.get_meta(con, "repo_root")
    con.execute("DELETE FROM symbols")
    rows = con.execute("SELECT path, lang FROM files").fetchall()
    imports = {}  # path -> [import strings]
    for r in rows:
        text = _read(repo, r["path"])
        pat = SYMBOL_PATTERNS.get(r["lang"])
        if pat:
            for m in pat.finditer(text):
                name = next(g for g in m.groups() if g)
                line = text[: m.start()].count("\n") + 1
                exported = 1 if ("export" in m.group(0) or r["lang"] == "python"
                                 or name[:1].isupper()) else 0
                con.execute(
                    "INSERT INTO symbols(file,name,kind,line,exported)"
                    " VALUES(?,?,?,?,?)",
                    (r["path"], name, "symbol", line, exported))
        imps = []
        for p in IMPORT_PATTERNS.get(r["lang"], []):
            imps += p.findall(text)
        imports[r["path"]] = imps
    con.commit()
    return imports

# ---------------------------------------------------------------- layer 2

def _resolution_maps(paths):
    """Build lookup maps from module-ish strings to file paths."""
    by_stem, by_dotted = defaultdict(list), defaultdict(list)
    for p in paths:
        noext = os.path.splitext(p)[0]
        by_stem[os.path.basename(noext)].append(p)
        by_dotted[noext.replace("/", ".").replace("\\", ".")].append(p)
        # also index shorter dotted suffixes (java packages, python modules)
        parts = noext.replace("\\", "/").split("/")
        for i in range(1, len(parts)):
            by_dotted[".".join(parts[i:])].append(p)
    return by_stem, by_dotted


def layer2_graph(con, imports):
    con.execute("DELETE FROM refs")
    paths = [r["path"] for r in con.execute("SELECT path FROM files")]
    pathset = set(paths)
    by_stem, by_dotted = _resolution_maps(paths)

    def resolve(src, imp):
        imp = imp.replace("\\", "/")
        # file-like reference (msbuild ProjectReference, webforms CodeBehind)
        if "." in os.path.basename(imp) and os.path.splitext(imp)[1].lower() in (
                ".csproj", ".cs", ".aspx", ".ascx", ".cshtml", ".master", ".vb"):
            for base in (os.path.dirname(src), ""):
                p = os.path.normpath(os.path.join(base, imp)).replace("\\", "/")
                if p in pathset:
                    return p, "exact"
            stem_hits = by_stem.get(os.path.splitext(os.path.basename(imp))[0], [])
            if len(stem_hits) == 1:
                return stem_hits[0], "resolved"
            return None, None
        # relative import (js/ts style)
        if imp.startswith("."):
            base = os.path.normpath(os.path.join(os.path.dirname(src), imp))
            for cand in (base, base + "/index"):
                for ext in ("", ".ts", ".tsx", ".js", ".jsx", ".py"):
                    p = (cand + ext).replace("\\", "/")
                    if p in pathset:
                        return p, "exact"
            return None, None
        key = imp.replace("/", ".")
        hits = by_dotted.get(key) or by_dotted.get(key.rsplit(".", 1)[0], [])
        if len(hits) >= 1:
            return hits[0], "resolved" if len(hits) == 1 else "grep"
        stem = imp.rsplit(".", 1)[-1].rsplit("/", 1)[-1]
        hits = by_stem.get(stem, [])
        if len(hits) == 1:
            return hits[0], "resolved"
        return None, None

    edges = set()
    for src, imps in imports.items():
        for imp in imps:
            dst, conf = resolve(src, imp)
            if dst and dst != src:
                edges.add((src, dst, "import", conf))
    con.executemany(
        "INSERT OR IGNORE INTO refs(src,dst,kind,confidence) VALUES(?,?,?,?)",
        edges)
    # ASP.NET MVC convention edges: controller -> its views folder
    import re as _re
    ctrl_pat = _re.compile(r"Controllers/(\w+)Controller\.cs$")
    views = [p for p in paths if "/Views/" in p and p.endswith((".cshtml", ".aspx"))]
    conv = set()
    for src in paths:
        m = ctrl_pat.search(src)
        if not m:
            continue
        needle = f"/Views/{m.group(1)}/"
        for v in views:
            if needle in v:
                conv.add((src, v, "convention", "resolved"))
    con.executemany(
        "INSERT OR IGNORE INTO refs(src,dst,kind,confidence) VALUES(?,?,?,?)",
        conv)

    # SQL table touches — scan string literals only, so language keywords
    # like python's `from x import y` never register as table reads.
    repo = dbm.get_meta(con, "repo_root")
    string_pat = re.compile(r"\"\"\"(.*?)\"\"\"|'''(.*?)'''|\"([^\"\n]*)\"|'([^'\n]*)'", re.S)
    read_pat = re.compile(r"\b(?:FROM|JOIN)\s+[`\"']?(\w+)", re.I)
    write_pat = re.compile(
        r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO)\s+[`\"']?(\w+)", re.I)
    sql_hint = re.compile(r"\b(SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE)\b", re.I)
    con.execute("DELETE FROM db_touch")
    for r in con.execute("SELECT path, lang FROM files").fetchall():
        text = _read(repo, r["path"])
        chunks = ([text] if r["lang"] == "sql" else
                  ["".join(g for g in m.groups() if g)
                   for m in string_pat.finditer(text)])
        for chunk in chunks:
            if not sql_hint.search(chunk):
                continue
            for t in set(read_pat.findall(chunk)):
                con.execute("INSERT OR IGNORE INTO db_touch VALUES(?,?,?)",
                            (r["path"], t.lower(), "read"))
            for t in set(write_pat.findall(chunk)):
                con.execute("INSERT OR IGNORE INTO db_touch VALUES(?,?,?)",
                            (r["path"], t.lower(), "write"))
    con.commit()
    return len(edges)

# --- .NET Framework specific extraction (convention over attributes) ------

CS_CONTROLLER_PAT = re.compile(
    r"(?:public\s+)?(?:partial\s+)?class\s+(\w+)Controller\s*"
    r"(?::\s*[\w.<>,\s]*\b(?:Controller|ApiController|ControllerBase)\b)?")
CS_ACTION_PAT = re.compile(
    r"public\s+(?:virtual\s+)?(?:async\s+)?(?:Task<\s*)?"
    r"(?:ActionResult|IActionResult|IHttpActionResult|JsonResult|ViewResult|"
    r"PartialViewResult|FileResult|FileContentResult|ContentResult|"
    r"RedirectResult|RedirectToRouteResult|HttpResponseMessage|"
    r"ViewResultBase|EmptyResult)\s*>?\s+(\w+)\s*\(")
CS_HTTP_VERB_PAT = re.compile(r"\[\s*Http(Get|Post|Put|Patch|Delete|Head)\s*[\](]")
CS_NONACTION_PAT = re.compile(r"\[\s*(NonAction|ChildActionOnly)\s*\]")
CS_ROUTECONF_PAT = re.compile(
    r"routes\.Map(?:Http)?Route\s*\(\s*(?:name:\s*)?\"([^\"]+)\"")
CS_GLOBAL_ASAX_PAT = re.compile(
    r"protected\s+void\s+(Application_\w+|Session_\w+)\s*\(")
CS_OWIN_PAT = re.compile(r"public\s+void\s+Configuration\s*\(\s*IAppBuilder")
CS_SVC_PAT = re.compile(r"\[\s*(?:ServiceContract|WebMethod)")


def _dotnet_entrypoints(con, path, text, lang):
    """Entry points for .NET Framework: convention-routed MVC actions,
    WebForms pages, Global.asax lifecycle, OWIN startup, WCF/asmx.

    Classic MVC rarely uses route attributes; the convention is
    {controller}/{action}. Confidence 'resolved' because the effective URL
    depends on RouteConfig, which we record but don't fully evaluate."""
    n = 0
    if lang == "csharp":
        # split per controller class so actions attach to the right one
        matches = list(CS_CONTROLLER_PAT.finditer(text))
        for i, cm in enumerate(matches):
            start = cm.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body, ctrl = text[start:end], cm.group(1)
            for am in CS_ACTION_PAT.finditer(body):
                # attributes live between the previous member's closing brace
                # and this signature; bound the lookback there so one method's
                # [NonAction]/[HttpX] never bleeds into the next
                back = body[max(0, am.start() - 300): am.start()]
                back = back[back.rfind("}") + 1:]
                if CS_NONACTION_PAT.search(back):
                    continue
                verb_m = CS_HTTP_VERB_PAT.search(back)
                verb = verb_m.group(1).upper() if verb_m else "GET"
                line = text[: start + am.start()].count("\n") + 1
                con.execute(
                    "INSERT OR IGNORE INTO entrypoints"
                    "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
                    ("http_route", f"{verb} /{ctrl}/{am.group(1)}",
                     path, line, "resolved"))
                n += 1
        for m in CS_ROUTECONF_PAT.finditer(text):
            line = text[: m.start()].count("\n") + 1
            con.execute(
                "INSERT OR IGNORE INTO entrypoints"
                "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
                ("handler", f"route-config {m.group(1)}", path, line, "exact"))
            n += 1
        for m in CS_GLOBAL_ASAX_PAT.finditer(text):
            line = text[: m.start()].count("\n") + 1
            con.execute(
                "INSERT OR IGNORE INTO entrypoints"
                "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
                ("handler", m.group(1), path, line, "exact"))
            n += 1
        if CS_OWIN_PAT.search(text):
            con.execute(
                "INSERT OR IGNORE INTO entrypoints"
                "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
                ("handler", "owin-startup", path, 1, "exact"))
            n += 1
        if CS_SVC_PAT.search(text):
            con.execute(
                "INSERT OR IGNORE INTO entrypoints"
                "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
                ("http_route", f"SVC {os.path.splitext(os.path.basename(path))[0]}",
                 path, 1, "resolved"))
            n += 1
    elif lang == "webforms" and path.lower().endswith((".aspx", ".master")):
        con.execute(
            "INSERT OR IGNORE INTO entrypoints"
            "(kind,name,file,line,confidence) VALUES(?,?,?,?,?)",
            ("http_route", f"GET /{path}", path, 1, "exact"))
        n += 1
    return n



EP_PATTERNS = [
    # (kind, regex, name_template) — name groups: method/path or name
    ("http_route", re.compile(
        r"@(?:app|router|blueprint|bp)\.(get|post|put|patch|delete|route)\(\s*['\"]([^'\"]+)"), "{0} {1}"),
    ("http_route", re.compile(
        r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]+)"), "{0} {1}"),
    ("http_route", re.compile(
        r"@(Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*)?['\"]?([^'\")\s]*)"), "{0} {1}"),
    ("http_route", re.compile(
        r"@(Get|Post|Put|Patch|Delete)\(\s*['\"]?([^'\")\s]*)"), "{0} {1}"),
    ("consumer", re.compile(
        r"@(?:Kafka|Rabbit|Sqs|Jms)Listener\(\s*(?:topics\s*=\s*)?['\"]?([^'\")\s]+)"), "consume {0}"),
    ("consumer", re.compile(
        r"\.(?:subscribe|consume)\(\s*['\"]([^'\"]+)"), "consume {0}"),
    ("job", re.compile(r"@Scheduled\(([^)]*)"), "scheduled {0}"),
    ("job", re.compile(r"@(?:celery\.)?(?:shared_)?task\b"), "task"),
    ("job", re.compile(r"\bcron\.schedule\(\s*['\"]([^'\"]+)"), "cron {0}"),
    ("cli", re.compile(r"@(?:click\.command|app\.command)\(\s*['\"]?(\w*)"), "cmd {0}"),
    ("main", re.compile(r'if\s+__name__\s*==\s*[\'"]__main__[\'"]'), "main"),
    ("main", re.compile(r"(?:public\s+)?static\s+void\s+main\s*\("), "main"),
    ("main", re.compile(r"^func\s+main\s*\(", re.M), "main"),
]


def layer3_entrypoints(con):
    repo = dbm.get_meta(con, "repo_root")
    con.execute("DELETE FROM entrypoints")
    n = 0
    for r in con.execute("SELECT path, lang FROM files").fetchall():
        text = _read(repo, r["path"])
        n += _dotnet_entrypoints(con, r["path"], text, r["lang"])
        if r["lang"] in ("csharp", "webforms", "razor", "msbuild"):
            continue  # handled above; generic patterns misfire on C#
        for kind, pat, tmpl in EP_PATTERNS:
            for m in pat.finditer(text):
                groups = [g for g in (m.groups() or []) if g] or []
                name = tmpl.format(*(groups + ["", ""])).strip() or kind
                if kind == "http_route" and groups:
                    name = f"{groups[0].upper()} {groups[1] if len(groups) > 1 else ''}".strip()
                line = text[: m.start()].count("\n") + 1
                con.execute(
                    "INSERT OR IGNORE INTO entrypoints(kind,name,file,line)"
                    " VALUES(?,?,?,?)", (kind, name, r["path"], line))
                n += 1
    con.commit()
    return n

# ---------------------------------------------------------------- driver

def full_index(db_path, repo):
    con = dbm.connect(db_path)
    nfiles = layer0_inventory(con, repo)
    imports = layer1_symbols(con)
    nedges = layer2_graph(con, imports)
    neps = layer3_entrypoints(con)
    dbm.set_meta(con, "indexed_at", datetime.now().isoformat())
    con.commit()
    return {"files": nfiles, "edges": nedges, "entrypoints": neps}


def reindex_incremental(db_path, repo):
    """Diff hashes; full relayer for now on changed set (simple + correct).

    Layers 1-3 are cheap enough to re-run fully; layer 0 diff tells the
    orchestrator which slices drifted.
    """
    con = dbm.connect(db_path)
    old = {r["path"]: r["hash"] for r in con.execute("SELECT path,hash FROM files")}
    layer0_inventory(con, repo)
    new = {r["path"]: r["hash"] for r in con.execute("SELECT path,hash FROM files")}
    changed = sorted(p for p in new if old.get(p) != new[p])
    removed = sorted(p for p in old if p not in new)
    for p in removed:
        con.execute("DELETE FROM files WHERE path=?", (p,))
    imports = layer1_symbols(con)
    layer2_graph(con, imports)
    layer3_entrypoints(con)
    # invalidate stale annotations
    con.execute("DELETE FROM annotations WHERE file IN (SELECT a.file FROM"
                " annotations a JOIN files f ON f.path=a.file"
                " WHERE a.hash != f.hash)")
    con.commit()
    drifted = drifted_slices(con, changed + removed)
    return {"changed": changed, "removed": removed, "drifted_slices": drifted}


def drifted_slices(con, changed_files):
    if not changed_files:
        return []
    q = ",".join("?" * len(changed_files))
    rows = con.execute(
        f"SELECT DISTINCT slice_id FROM slice_files WHERE file IN ({q})",
        changed_files).fetchall()
    return sorted(r["slice_id"] for r in rows)
