"""The code graph: how the files, functions, routes and tests of a repo connect.

Built by code, never by AI (free, exact, always current), on top of the
CodeIndex file cache, and rebuilt per file when the file changes:

  nodes   files, functions / classes, API routes ("POST /api/login"), tests
  links   imports      auth.py imports db.py
          calls        login() calls check_password()        (Python)
          handles      POST /api/login is handled by login()
          requests     LoginForm.tsx calls /api/login          (frontend -> backend)
          tested by    auth.py is tested by tests/test_auth.py

Links that can't be known exactly (a URL built from a template string, a test
matched only by its name) are marked "maybe".

Used by:
  - agents, through the memory tools: related, impact, tests_for (and
    find_code also lists who calls a function)
  - the planner: a short block of facts about the code a request touches,
    and per-file signals (size, how many files depend on it, has tests) that
    set a difficulty floor
"""

from __future__ import annotations

import ast
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from aihub.brain.digest import list_files
from aihub.models import KnowledgeEdge, KnowledgeGraph, KnowledgeNode

PY_EXTS = (".py",)
JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "route", "websocket", "api_route")
TEST_NAME = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(test|spec)\.[jt]sx?)$")
TEST_DIR = re.compile(r"(^|/)(tests?|__tests__)/")
STOP = set("""the and for with from into this that add make use fix change update remove delete new old all
some more less code file files page step steps when should can will need want also then them they there
which what where how why not but its your our about after before per display show""".split())

_JS_IMPORT = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\s*\(\s*|^\s*import\s*)['"]([^'"]+)['"]""", re.M)
_JS_ROUTE = re.compile(r"""\b(?:app|router|server|api)\.(get|post|put|patch|delete)\s*\(\s*['"`]([^'"`]+)['"`]""", re.I)
_URL_LITERAL = re.compile(r"""(['"`])(/api/[^'"`\s?#]*)""")
_TEMPLATE_PART = re.compile(r"\$\{[^}]*\}")


@dataclass
class FileFacts:
    lines: int = 0
    imports: list[str] = field(default_factory=list)            # raw module specs / paths
    from_names: list[tuple[str, list[str]]] = field(default_factory=list)  # "from pkg import a, b": a, b may be modules
    calls: dict[str, set[str]] = field(default_factory=dict)    # function -> names it calls
    imported_names: dict[str, str] = field(default_factory=dict)  # local name -> module spec
    routes: list[tuple[str, str, str]] = field(default_factory=list)  # (method, path, handler)
    requests: list[tuple[str, bool]] = field(default_factory=list)    # (url, maybe)
    defs: list[str] = field(default_factory=list)                # top-level and nested names


def is_test_file(path: str) -> bool:
    return bool(TEST_NAME.search(path) or TEST_DIR.search(path))


def _py_facts(text: str) -> FileFacts:
    facts = FileFacts(lines=text.count("\n") + 1)
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return facts
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                facts.imports.append(a.name)
                facts.imported_names[(a.asname or a.name).split(".")[0]] = a.name
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            facts.from_names.append((base, [a.name for a in node.names if a.name != "*"]))
            for a in node.names:
                if a.name != "*":
                    facts.imported_names[a.asname or a.name] = f"{base}.{a.name}" if node.module else f"{base}{a.name}"
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            facts.defs.append(node.name)
            if not isinstance(node, ast.ClassDef):
                called = set()
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        f = sub.func
                        if isinstance(f, ast.Name):
                            called.add(f.id)
                        elif isinstance(f, ast.Attribute):
                            called.add(f.attr)
                            if isinstance(f.value, ast.Name):
                                called.add(f"{f.value.id}.{f.attr}")
                called.discard(node.name)
                facts.calls[node.name] = called
                for dec in node.decorator_list:
                    route = _py_route(dec)
                    if route:
                        facts.routes.append((route[0], route[1], node.name))
    return facts


def _py_route(dec: ast.expr) -> tuple[str, str] | None:
    """@app.get("/x"), @router.post("/x"), @app.route("/x", methods=["POST"]) -> (METHOD, path)."""
    if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.args):
        return None
    method = dec.func.attr.lower()
    first = dec.args[0]
    if method not in HTTP_METHODS or not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
        return None
    path = first.value
    if not path.startswith("/"):
        return None
    if method in ("route", "api_route"):
        verbs = []
        for kw in dec.keywords:
            if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                verbs = [e.value for e in kw.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        method = (verbs[0] if verbs else "GET").lower()
    if method == "websocket":
        return "WS", path
    return method.upper(), path


def _js_facts(text: str) -> FileFacts:
    facts = FileFacts(lines=text.count("\n") + 1)
    facts.imports = [m.group(1) for m in _JS_IMPORT.finditer(text)]
    for m in _JS_ROUTE.finditer(text):
        facts.routes.append((m.group(1).upper(), m.group(2), ""))
    for m in _URL_LITERAL.finditer(text):
        url = m.group(2)
        maybe = m.group(1) == "`" and "${" in url
        facts.requests.append((_TEMPLATE_PART.sub("*", url), maybe))
    return facts


def _rank_routes(routes: list[tuple[str, str, str]], words: list[str]) -> list[tuple[str, str, str]]:
    """Routes whose path or handler matches the words first (keeps the original order otherwise)."""
    def hits(r):
        text = f"{r[1]} {r[2]}".lower()
        return -sum(w in text for w in words)
    return sorted(routes, key=hits)


def _route_pattern(path: str) -> re.Pattern:
    """/api/runs/{run_id}/files, /api/users/:id, /api/x/* -> a regex matching concrete URLs."""
    parts = []
    for seg in path.strip("/").split("/"):
        if re.fullmatch(r"\{[^}]+\}|:[\w]+|\*|<[^>]+>", seg):
            parts.append(r"[^/]+")
        else:
            parts.append(re.escape(seg).replace(r"\*", "[^/]*"))
    return re.compile("^/" + "/".join(parts) + "/?$")


@dataclass
class Graph:
    files: dict[str, FileFacts]
    imports: dict[str, set[str]]       # file -> files it imports
    imported_by: dict[str, set[str]]
    tests: dict[str, set[str]]         # file -> test files that test it
    tests_maybe: dict[str, set[str]]
    routes: list[tuple[str, str, str, str]]   # (method, path, handler, file)
    requests: dict[str, list[tuple[str, str, bool]]]   # route key -> [(caller file, url, maybe)]
    callers: dict[tuple[str, str], set[tuple[str, str]]]   # (file, func) -> {(file, func)} that call it
    defs: dict[str, list[str]]         # name -> files defining it

    def export(self) -> KnowledgeGraph:
        nodes = {}
        edges = {}

        def node(kind, path, label, name=""):
            key = f"{kind}:{path}:{name}"
            nodes[key] = KnowledgeNode(id=key, label=label, kind=kind, path=path)
            return key

        def edge(source, target, kind, tentative=False):
            key = (source, target, kind)
            if key not in edges or not tentative:
                edges[key] = KnowledgeEdge(source=source, target=target, kind=kind, tentative=tentative)

        files = {path: node("test" if is_test_file(path) else "file", path, posixpath.basename(path))
                 for path in sorted(self.files)}
        symbols = {(path, name): node("symbol", path, name, name)
                   for name, paths in sorted(self.defs.items()) for path in sorted(paths)}
        for (path, _), symbol in symbols.items():
            edge(files[path], symbol, "defines")
        for (path, name), callers in sorted(self.callers.items()):
            for caller in sorted(callers):
                edge(symbols[caller], symbols[path, name], "calls")
        for path, targets in sorted(self.imports.items()):
            for target in sorted(targets):
                edge(files[path], files[target], "imports")
        for tentative, tests in ((False, self.tests), (True, self.tests_maybe)):
            for path, targets in sorted(tests.items()):
                for target in sorted(targets):
                    edge(files[path], files[target], "tested by", tentative)
        for method, url, handler, path in sorted(self.routes):
            label = f"{method} {url}"
            route = node("route", path, label, f"{label}:{handler}")
            edge(route, symbols.get((path, handler), files[path]), "handles")
            for caller, _, tentative in self.requests.get(label, ()):
                edge(files[caller], route, "requests", tentative)
        return KnowledgeGraph(nodes=list(nodes.values()), edges=list(edges.values()))


class CodeGraph:
    """Builds and caches the graph per folder; files are re-read only when they change."""

    def __init__(self, index) -> None:
        self.index = index                       # memory.CodeIndex (shares its file cache)
        self._facts: dict[str, dict[str, tuple[float, FileFacts]]] = {}
        self._graphs: dict[str, tuple[tuple, Graph]] = {}

    # ---------- building ----------

    def build(self, folder: Path, file_paths: list[str] | None = None) -> Graph:
        cache = self.index._load(folder, file_paths)
        facts_cache = self._facts.setdefault(str(folder), {})
        for gone in set(facts_cache) - set(cache):
            del facts_cache[gone]
        for rel, (mtime, symbols, text) in cache.items():
            if rel in facts_cache and facts_cache[rel][0] == mtime:
                continue
            facts = _py_facts(text) if rel.endswith(PY_EXTS) else _js_facts(text) if rel.endswith(JS_EXTS) else FileFacts()
            if rel.endswith(JS_EXTS):
                facts.defs = [symbol.name for symbol in symbols]
            facts_cache[rel] = (mtime, facts)
        key = tuple(sorted((rel, m) for rel, (m, _) in facts_cache.items()))
        known = self._graphs.get(str(folder))
        if known and known[0] == key:
            return known[1]
        graph = self._link({rel: f for rel, (_, f) in facts_cache.items()}, folder)
        self._graphs[str(folder)] = (key, graph)
        return graph

    def _link(self, files: dict[str, FileFacts], folder: Path) -> Graph:
        all_files = set(files)
        # every path in the repo, also non-code files (for JS imports of .css etc. we just skip them)
        py_modules: dict[str, list[str]] = defaultdict(list)   # dotted tail -> files
        for rel in all_files:
            if rel.endswith(".py"):
                mod = rel[:-3].replace("/", ".")
                if mod.endswith(".__init__"):
                    mod = mod[: -len(".__init__")]
                parts = mod.split(".")
                for i in range(len(parts)):
                    py_modules[".".join(parts[i:])].append(rel)

        imports: dict[str, set[str]] = defaultdict(set)
        for rel, facts in files.items():
            for spec in facts.imports:
                target = (self._resolve_py(rel, spec, py_modules, all_files) if rel.endswith(".py")
                          else self._resolve_js(rel, spec, all_files))
                if target and target != rel:
                    imports[rel].add(target)
            for base, names in facts.from_names:
                # "from aihub.brain import router, learning": each name may be a module of its own
                package_needed = not names
                for name in names:
                    spec = f"{base}{name}" if base.endswith(".") else f"{base}.{name}"
                    target = self._resolve_py(rel, spec, py_modules, all_files, exact=True)
                    if target and target != rel:
                        imports[rel].add(target)
                    else:
                        package_needed = True
                if package_needed:
                    target = self._resolve_py(rel, base, py_modules, all_files)
                    if target and target != rel:
                        imports[rel].add(target)
        imported_by: dict[str, set[str]] = defaultdict(set)
        for src, targets in imports.items():
            for t in targets:
                imported_by[t].add(src)

        # tests: a test file tests what it imports; by name only = maybe
        tests: dict[str, set[str]] = defaultdict(set)
        tests_maybe: dict[str, set[str]] = defaultdict(set)
        by_stem: dict[str, list[str]] = defaultdict(list)
        for rel in all_files:
            if not is_test_file(rel):
                by_stem[posixpath.basename(rel).split(".")[0]].append(rel)
        for rel in all_files:
            if not is_test_file(rel):
                continue
            for t in imports.get(rel, ()):
                if not is_test_file(t):
                    tests[t].add(rel)
            name = posixpath.basename(rel)
            stem = re.sub(r"^test_|_test$|\.(test|spec)$", "", name.rsplit(".", 1)[0] if name.endswith(".py")
                          else name.split(".")[0])
            for src in by_stem.get(stem, []):
                if rel not in tests[src]:
                    tests_maybe[src].add(rel)

        # routes and the frontend files that call them
        routes = [(m, p, h, rel) for rel, f in files.items() for (m, p, h) in f.routes]
        patterns = [(_route_pattern(p), f"{m} {p}") for (m, p, _, _) in routes]
        requests: dict[str, list[tuple[str, str, bool]]] = defaultdict(list)
        for rel, f in files.items():
            for url, maybe in f.requests:
                hits = [key for pat, key in patterns if pat.match(url.replace("*", "x"))]
                for key in hits:
                    if (rel, url, maybe) not in requests[key]:
                        requests[key].append((rel, url, maybe or len(hits) > 1))

        # calls between Python functions (only when the target is known: same file or imported)
        defs: dict[str, list[str]] = defaultdict(list)
        for rel, f in files.items():
            for name in dict.fromkeys(f.defs):
                defs[name].append(rel)
        callers: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for rel, f in files.items():
            if not rel.endswith(".py"):
                continue
            reach = {rel, *imports.get(rel, ())}
            for func, called in f.calls.items():
                for name in called:
                    short = name.split(".")[-1]
                    for target in defs.get(short, ()):
                        if target in reach and not (target == rel and short == func):
                            callers[(target, short)].add((rel, func))
        return Graph(files=files, imports=imports, imported_by=imported_by, tests=tests, tests_maybe=tests_maybe,
                     routes=routes, requests=requests, callers=callers, defs=defs)

    @staticmethod
    def _resolve_py(src: str, spec: str, modules: dict[str, list[str]], all_files: set[str],
                    exact: bool = False) -> str | None:
        if spec.startswith("."):
            level = len(spec) - len(spec.lstrip("."))
            base = posixpath.dirname(src)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            rest = spec.lstrip(".").replace(".", "/")
            stem = posixpath.join(base, rest) if rest else base
            for cand in (f"{stem}.py", f"{stem}/__init__.py"):
                if cand in all_files:
                    return cand
            # "from .pkg.mod import name" where name is a function: drop the last part
            return None
        hits = modules.get(spec)
        while not hits and "." in spec and not exact:   # "aihub.brain.router.route" -> "aihub.brain.router"
            spec = spec.rsplit(".", 1)[0]
            hits = modules.get(spec)
        if not hits:
            return None
        if len(hits) == 1:
            return hits[0]
        # several files end the same way: prefer the one sharing the most folders with the importer
        src_parts = src.split("/")
        return max(hits, key=lambda h: (len(posixpath.commonprefix([src_parts, h.split("/")])), -len(h)))

    @staticmethod
    def _resolve_js(src: str, spec: str, all_files: set[str]) -> str | None:
        if spec.startswith("@/"):
            roots = [r for r in ("src", "frontend/src", "app", "client/src") if any(f.startswith(r + "/") for f in all_files)]
            base_candidates = [posixpath.join(r, spec[2:]) for r in roots]
        elif spec.startswith("."):
            base_candidates = [posixpath.normpath(posixpath.join(posixpath.dirname(src), spec))]
        else:
            return None   # a package from node_modules
        for base in base_candidates:
            for cand in (base, *(base + e for e in JS_EXTS), *(f"{base}/index{e}" for e in JS_EXTS)):
                if cand in all_files:
                    return cand
        return None

    # ---------- questions agents and the planner ask ----------

    def related(self, folder: Path, query: str, limit: int = 14) -> str:
        g = self.build(folder)
        seeds = self._seeds(g, query)
        if not seeds:
            return f"Nothing in the code graph matches '{query}'. Try a file name, a function name or a URL path."
        lines = []
        shown: set[str] = set()
        for rel, why in seeds[:6]:
            shown.add(rel)
            lines.append(f"{rel}  ({why}; {g.files[rel].lines} lines)")
            for label, items in self._neighbours(g, rel, self._words(query)):
                items = [i for i in items if i not in shown][:6]
                if items:
                    lines.append(f"  {label}: {', '.join(items)}")
            if len(lines) > limit * 3:
                break
        return "\n".join(lines)

    def impact(self, folder: Path, path: str) -> str:
        g = self.build(folder)
        rel = self._match_file(g, path)
        if not rel:
            return f"No code file '{path}' in this repo."
        direct = sorted(g.imported_by.get(rel, ()))
        second = sorted({x for d in direct for x in g.imported_by.get(d, ())} - set(direct) - {rel})
        lines = [f"{rel} ({g.files[rel].lines} lines)",
                 f"Imported by {len(direct)} file{'s' if len(direct) != 1 else ''}" + (f": {', '.join(direct[:12])}" if direct else "")]
        if second:
            lines.append(f"…and through those, {len(second)} more: {', '.join(second[:10])}")
        my_routes = [(m, p) for (m, p, _, f) in g.routes if f == rel]
        for m, p in my_routes[:10]:
            found = g.requests.get(f"{m} {p}", [])
            sure = {c for c, _, mb in found if not mb}
            who = ", ".join(sorted(sure | {f"{c} (maybe)" for c, _, mb in found if mb and c not in sure})) \
                or "no frontend caller found"
            lines.append(f"Route {m} {p} ← {who}")
        lines.append(self.tests_for(folder, rel))
        return "\n".join(lines)

    def tests_for(self, folder: Path, path: str) -> str:
        g = self.build(folder)
        rel = self._match_file(g, path)
        if not rel:
            return f"No code file '{path}' in this repo."
        sure, maybe = sorted(g.tests.get(rel, ())), sorted(g.tests_maybe.get(rel, ()))
        if not sure and not maybe:
            return f"No tests found for {rel}."
        out = f"Tests for {rel}: {', '.join(sure)}" if sure else f"Tests for {rel}:"
        if maybe:
            out += f"{' ' if sure else ' '}maybe (matched by name): {', '.join(maybe)}"
        return out

    def callers_of(self, folder: Path, name: str, limit: int = 12) -> list[str]:
        g = self.build(folder)
        out = []
        for target in g.defs.get(name, ()):
            for src, func in sorted(g.callers.get((target, name), ())):
                out.append(f"{src}: {func}()")
        return out[:limit]

    def signals(self, folder: Path, paths: list[str]) -> dict[str, dict]:
        """Per planned path: does it exist, lines, how many files depend on it, has tests.
        A folder counts every code file under it."""
        file_paths = list_files(folder)
        g = self.build(folder, file_paths)
        all_paths = set(file_paths)
        out = {}
        pending = list(dict.fromkeys(p.strip().strip("/") for p in paths))
        for p in pending:
            under = [f for f in g.files if f.startswith(p + "/")]
            if p in g.files:
                targets = [p]
            elif under:
                targets = under
            else:
                exists = p in all_paths or any(f.startswith(p + "/") for f in all_paths)
                out[p] = {"exists": exists, "is_file": p in all_paths, "lines": 0,
                          "fan_in": 0, "tests": False, "files": 0}
                if not exists:   # a wrong path to a real file? ("backend/router.py" for "backend/app/router.py")
                    name = posixpath.basename(p)
                    same = [f for f in all_paths if f.endswith("/" + p) or posixpath.basename(f) == name]
                    if len(same) == 1 and "." in name and name not in ("__init__.py", "index.ts", "index.tsx", "index.js"):
                        out[p]["suggest"] = same[0]
                        if same[0] not in pending:
                            pending.append(same[0])
                continue
            out[p] = {"exists": True, "is_file": p in all_paths, "files": len(targets),
                      "lines": sum(g.files[t].lines for t in targets),
                      "fan_in": max((sum(not is_test_file(x) for x in g.imported_by.get(t, ())) for t in targets),
                                    default=0),
                      "tests": any(g.tests.get(t) or g.tests_maybe.get(t) for t in targets)}
        return out

    def planner_facts(self, folder: Path, request: str, max_files: int = 8, max_chars: int = 3200, *,
                      file_paths: list[str] | None = None) -> str:
        """Short facts about the code a request seems to touch, for the planner."""
        g = self.build(folder, file_paths)
        seeds = self._seeds(g, request)[:max_files]
        if not seeds:
            return ""
        lines = []
        for rel, why in seeds:
            f = g.files[rel]
            used = len(g.imported_by.get(rel, ()))
            tests = sorted(g.tests.get(rel, ())) or sorted(g.tests_maybe.get(rel, ()))
            names = ", ".join([d for d in dict.fromkeys(f.defs) if not d.startswith("_")][:6])
            routes = ", ".join(f"{m} {p}" for m, p, _ in _rank_routes(f.routes, self._words(request))[:4])
            parts = [f"{f.lines} lines", f"used by {used} file{'s' if used != 1 else ''}",
                     f"tests: {', '.join(tests[:2])}" if tests else "no tests found"]
            line = f"- {rel} ({why}): " + "; ".join(parts)
            if names:
                line += f"\n    defines: {names}"
            if routes:
                line += f"\n    routes: {routes}"
            lines.append(line)
        text = "\n".join(lines)
        return text[:max_chars]

    # ---------- helpers ----------

    @staticmethod
    def _words(text: str) -> list[str]:
        raw = re.findall(r"[A-Za-z][A-Za-z0-9_]{2,}", text)
        out = []
        for w in raw:
            for part in re.split(r"_|(?<=[a-z])(?=[A-Z])", w):
                part = part.lower()
                if len(part) >= 3 and part not in STOP:
                    out.append(part)
        return list(dict.fromkeys(out))

    def _seeds(self, g: Graph, query: str) -> list[tuple[str, str]]:
        """Files that match the query, best first, with why."""
        q = query.strip()
        exact = self._match_file(g, q) if q and " " not in q else None
        words = self._words(query)
        n = max(len(g.files), 1)
        # a word in almost every path ("backend", "src") says nothing about which files matter
        words = [w for w in words if sum(w in f.lower() for f in g.files) <= max(3, n // 4)] or words[:0]
        score: dict[str, float] = defaultdict(float)
        why: dict[str, str] = {}
        if exact:
            score[exact] += 100
            why[exact] = "the file you named"
        for rel, f in g.files.items():
            low = rel.lower()
            hit_path = [w for w in words if w in low]
            if hit_path:
                score[rel] += 3 * len(hit_path)
                why.setdefault(rel, f"path matches {', '.join(hit_path[:2])}")
            hit_def = [w for w in words if any(w in d.lower() for d in f.defs)]
            if hit_def:
                score[rel] += 2 * len(hit_def)
                why.setdefault(rel, f"defines {', '.join(hit_def[:2])}…")
            hit_route = [w for w in words if any(w in p.lower() for _, p, _ in f.routes)]
            if hit_route:
                score[rel] += 3 * len(hit_route)
                why.setdefault(rel, f"route matches {', '.join(hit_route[:2])}")
        for rel in list(score):
            if is_test_file(rel):
                score[rel] *= 0.5        # tests show up as neighbours anyway
            score[rel] += min(len(g.imported_by.get(rel, ())), 10) * 0.05   # central files first on ties
        ranked = sorted(score, key=lambda r: (-score[r], r))
        return [(r, why.get(r, "matches")) for r in ranked if score[r] >= 2]

    @staticmethod
    def _match_file(g: Graph, path: str) -> str | None:
        p = path.strip().strip("`").replace("\\", "/").lstrip("./")
        if p in g.files:
            return p
        ends = [f for f in g.files if f.endswith("/" + p)]
        return min(ends, key=len) if ends else None

    @staticmethod
    def _neighbours(g: Graph, rel: str, words: list[str] | None = None) -> list[tuple[str, list[str]]]:
        out = [("imports", sorted(g.imports.get(rel, ()))),
               ("used by", sorted(g.imported_by.get(rel, ())))]
        routes = _rank_routes([(m, p, h) for (m, p, h, f) in g.routes if f == rel], words or [])
        if routes:
            out.append(("routes", [f"{m} {p}" + (f" → {h}()" if h else "") for m, p, h in routes]))
            found = [(c, mb) for m, p, _ in routes for c, _, mb in g.requests.get(f"{m} {p}", [])]
            sure = {c for c, mb in found if not mb}
            callers = sorted(sure | {f"{c} (maybe)" for c, mb in found if mb and c not in sure})
            out.append(("called from the frontend by", callers))
        calls_out = sorted({k for k, reqs in g.requests.items() for c, _, _ in reqs if c == rel})
        if calls_out:
            out.append(("calls the API", calls_out))
        out.append(("tested by", sorted(g.tests.get(rel, ()))))
        out.append(("maybe tested by", sorted(set(g.tests_maybe.get(rel, ())) - set(g.tests.get(rel, ())))))
        return out
