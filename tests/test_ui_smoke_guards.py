"""The render check's own guards, which exist because it once passed without looking.

`scripts/ui_smoke.py` drives a browser against a running instance and reports columns that
render blank for every row. Three times it reported a clean run for a sweep that examined
nothing: once because the instance served a different build, once because it had no token,
once because an empty token rendered the login page on every route. Each was fixed, and a
guard that is never exercised is the same claim as the check it protects.

Two of them are pure enough to test without a browser -- they only ask the instance two
questions -- so they are tested here rather than left to the afternoon somebody happens to
run the script. The third, "no row was rendered at all", is asserted on the run's own
summary in the CI job, where there are rows to count.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    """Import `scripts/ui_smoke.py` by path: it is a script, not a package module."""
    spec = importlib.util.spec_from_file_location("ui_smoke_under_test", ROOT / "scripts" / "ui_smoke.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stub_instance():
    """A server that answers the two questions the guards ask, and nothing else."""

    class Handler(BaseHTTPRequestHandler):
        seed_body = "seeding"
        token_ok = True

        def do_GET(self):
            if self.path.startswith("/assets/seed.html"):
                if Handler.seed_body is None:
                    self.send_error(404)
                    return
                self._send(200, Handler.seed_body)
            elif self.path == "/auth/me":
                if Handler.token_ok:
                    self._send(200, json.dumps({"username": "admin", "roleCode": "admin"}))
                else:
                    self._send(401, json.dumps({"detail": "缺少访问令牌"}))
            else:
                self.send_error(404)

        def _send(self, status: int, body: str) -> None:
            encoded = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, *args):  # keep the test output readable
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", Handler
    finally:
        server.shutdown()


def test_a_seed_page_that_is_served_passes(stub_instance) -> None:
    base_url, _handler = stub_instance
    assert _load_script().seed_is_the_build_just_written(f"{base_url}/assets/seed.html") == ""


def test_a_missing_seed_page_is_named(stub_instance) -> None:
    """The 404 that made sixteen routes render nothing.

    A server started with `ALETHEIA_FRONTEND_DIST` elsewhere serves its own copy of the
    build; the seed page this script writes is not in it, so every route lands on the login
    page and the report reads "0 tables, 0 rows" from top to bottom.
    """
    base_url, handler = stub_instance
    handler.seed_body = None
    reason = _load_script().seed_is_the_build_just_written(f"{base_url}/assets/seed.html")
    assert "not reachable" in reason
    assert "seed.html" in reason


def test_a_seed_page_from_another_build_is_named(stub_instance) -> None:
    base_url, handler = stub_instance
    handler.seed_body = "<!doctype html>some other page"
    reason = _load_script().seed_is_the_build_just_written(f"{base_url}/assets/seed.html")
    assert "different build" in reason
    assert "ALETHEIA_FRONTEND_DIST" in reason, "提示必须说出是哪一种配错，而不是只说拿不到"


def test_a_token_that_authenticates_reports_who(stub_instance) -> None:
    base_url, _handler = stub_instance
    assert _load_script().token_authenticates(base_url, "good") == "sweeping as admin (admin)"


def test_a_token_that_does_not_authenticate_is_refused(stub_instance) -> None:
    """The failure I produced myself, and did not notice for twenty-five routes.

    An empty token -- a password reset refused by the strength policy, with its output sent
    to /dev/null -- rendered the login page everywhere and the sweep still concluded "no
    wholly-empty columns found".
    """
    base_url, handler = stub_instance
    handler.token_ok = False
    reason = _load_script().token_authenticates(base_url, "bad")
    assert reason.startswith("the token does not authenticate")
    assert "nothing would be rendered" in reason


def test_an_unreachable_instance_is_refused() -> None:
    """A port nobody is listening on is not a clean sweep either."""
    reason = _load_script().token_authenticates("http://127.0.0.1:9", "whatever")
    assert reason.startswith("the token does not authenticate")


# -- The route list against the router --


def _app_routes() -> set[str]:
    """Every path the frontend router serves, ids normalised to `*`.

    Read from `App.tsx` because that is the only place the routes exist. A list kept beside
    it would be a second copy, which is how the sweep came to hold `/admin/backup` while the
    application served `/admin/data-backup`: a path that reads correct, is not a route, and
    renders nothing.

    **Every route is prefixed, including the ones written absolutely in `App.tsx`.** A
    `basename` on `<BrowserRouter>` is not a rule about how child paths are spelled; it is
    prepended to whatever they say. So `<Route path="/login">` renders at `/admin/login` in
    the production build, and `/login` is served by nothing at all -- the auth middleware
    answers it with `{"detail":"缺少访问令牌"}`.

    This function used to exempt the absolute one, on the reasoning that prefixing it would
    ask for a path the router does not serve. That reasoning was the defect, written down as a
    guard: it agreed with the sweep's `/login` entry, both of them passed, and the login page
    was never rendered by either. A checker that encodes the same wrong assumption as the code
    it checks is worse than no checker, because it is evidence.
    """
    source = (ROOT / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
    routes = set()
    for path in re.findall(r'<Route\s+path="([^"]+)"', source):
        # `*` is the not-found page and `/` is the layout itself, whose index redirects to the
        # workbench, swept under its own path.
        if path.strip("/") in ("*", ""):
            continue
        routes.add(f"/admin/{path.strip('/')}")
    # A detail path is compared by shape, not by parameter name: the router writes `:id` and
    # the sweep writes `{ontology}`, and neither spelling is the thing being asserted.
    return {re.sub(r"/:[A-Za-z_]+", "/*", path) for path in routes}


def _swept_routes() -> set[str]:
    """The sweep's routes as router paths: id placeholders to `*`, tabs dropped."""
    module = _load_script()
    paths = set()
    for route in list(module.ROUTES) + list(module.ID_ROUTES):
        path = route.split("?", 1)[0]
        path = re.sub(r"\{(ontology|source|object|instance)\}", "*", path)
        path = re.sub(r"/\d+(?=/|$)", "/*", path)
        paths.add(path)
    # `/admin/ontology/{ontology}?tab=objects` normalises to `/admin/ontology/*`, and so does
    # the router's `/admin/ontology/:id`.
    return {re.sub(r"/:[A-Za-z_]+", "/*", path) for path in paths}


def test_every_screen_the_router_serves_is_swept() -> None:
    """A screen nobody sweeps is a screen whose columns nobody has looked at.

    Checked against `App.tsx` rather than against a list beside it. `/admin/demo` and
    `/admin/model` had never been visited -- not misspelled, simply absent -- and nothing
    said so: a route list is only as complete as the memory of whoever last edited it.
    """
    missing = _app_routes() - _swept_routes()
    assert not missing, f"以下页面从未被渲染检查访问过：{sorted(missing)}"


def test_every_swept_route_is_a_screen_the_router_serves() -> None:
    """The other direction, which is the one that cost a table nobody had ever read.

    `/admin/backup` was in the list for as long as the list existed. It is the API's
    namespace, so a navigation to it is answered with a 401 body: the sweep printed
    `0 table(s), 0 row(s)` and moved on, while the real backup screen at `/admin/data-backup`
    -- a table with four columns -- was never loaded.
    """
    unknown = _swept_routes() - _app_routes()
    assert not unknown, f"渲染检查在扫这些路径，但它们不是前端路由：{sorted(unknown)}"


def test_a_page_that_failed_to_render_is_recognised() -> None:
    """A crashed screen and a tableless screen print the same line, unless this is read.

    `/admin/graph` has no table on purpose; a `/admin/graph` whose render throws has no table
    either. Both are `0 table(s), 0 row(s)`, and one of them is a defect -- so the sweep reads
    the text the application renders when a screen did not load, and reports it as its own
    finding rather than leaving it to the table count.
    """
    module = _load_script()
    assert module.failure_marker('<div class="ant-result-title">页面加载失败</div>') == "页面加载失败"
    assert module.failure_marker("<h1>页面不存在</h1>") == "页面不存在"
    assert module.failure_marker('<table class="ant-table"><th>备份名称</th></table>') == ""


def test_a_failed_page_is_not_reported_as_a_page_without_a_table() -> None:
    """The two findings overlap, and the order they are applied in decides which is printed.

    `NO TABLE` was applied last, so a crashed screen -- which renders no table either -- read
    as 「这个页面本来就没有表格」. Two ways that hurts: the line says the least about the
    failure that matters most, and it is the line that sends a maintainer to add the route to
    `NO_TABLE_ROUTES`, excusing the page that is broken. The stale-allowance check would not
    catch it afterwards: an excused route with no table is exactly what an allowance asserts.
    """
    module = _load_script()
    failed = module.route_detail("/admin/knowledge", tables_rendered=0, empty_columns=[], broken="页面加载失败")
    assert failed == "  PAGE FAILED: 页面加载失败", f"失败页被报成了：{failed!r}"

    assert module.route_detail("/admin/knowledge", tables_rendered=0, empty_columns=[], broken="") == "  NO TABLE"
    excused = module.route_detail("/admin/model", tables_rendered=0, empty_columns=[], broken="")
    assert excused.startswith("  NO TABLE: ") and "模型配置" in excused, excused
    assert module.route_detail("/admin/rules", tables_rendered=1, empty_columns=[], broken="") == ""
    assert module.route_detail("/admin/rules", tables_rendered=1, empty_columns=["说明"], broken="") == "  EMPTY: 说明"


def test_every_excused_route_is_one_the_sweep_visits() -> None:
    """A key that matches no route excuses nothing -- the route it was meant for fails as
    unexpected instead, and the reason written beside it describes a path that is not swept."""
    module = _load_script()

    def template(route: str) -> str:
        """Placeholders written the way the check matches them.

        The sweep fills a detail route with what the instance has and matches the allowance
        through `_normalise_route` (ids to `{id}`), while `ID_ROUTES` is written with names
        (`{source}`, `{ontology}`). Both spellings mean the same route, and comparing them raw
        would report a correct entry as unknown.
        """
        return re.sub(r"\{(ontology|source|object|instance)\}", "{id}", route)

    unknown = {template(route) for route in module.NO_TABLE_ROUTES} - {
        template(route) for route in (*module.ROUTES, *module.ID_ROUTES)
    }
    assert not unknown, f"NO_TABLE_ROUTES 里这些键不对应任何被扫的路由：{sorted(unknown)}"


def test_a_route_carrying_its_own_query_survives_the_seed_page() -> None:
    """`to` is one parameter, so a route with two of its own has to be encoded.

    `?to=/admin/semantic?tab=explain&object=contract&instance=1` reaches the page as
    `to=/admin/semantic?tab=explain` plus a stray `object`, and the browser loads a screen
    nobody asked for. That is the shape of failure this whole script keeps producing: the
    line it prints reads the same either way.
    """
    module = _load_script()
    route = "/admin/semantic?tab=explain&object=contract&instance=1&ontology=1"
    query = dict(urllib.parse.parse_qsl(module.seeded_url("http://host/assets/seed.html", route).split("?", 1)[1]))
    assert query["to"] == route


def test_a_description_list_is_not_counted_as_a_table() -> None:
    """antd renders `Descriptions` as a `<table>`, and only the wrapper says which it is.

    Counting description lists inflated the per-route table count -- and let a page of labels
    and values pass as one that renders a table, which is precisely the claim
    `NO_TABLE_ROUTES` is checked against. The instance drawer is where this showed up: its
    "本体 / 业务对象 / 来源表 / 主键" block is a description list, and the report called it a
    table with no rows.
    """
    module = _load_script()
    description = (
        '<div class="ant-descriptions-view"><table><tbody>'
        '<tr class="ant-descriptions-row"><th>本体</th><td>合同管理本体</td></tr>'
        "</tbody></table></div>"
    )
    data = (
        '<div class="ant-table-content"><table><thead><tr><th>备份名称</th></tr></thead>'
        '<tbody><tr class="ant-table-row"><td>smoke</td></tr></tbody></table></div>'
    )
    assert module.tables(description) == []
    assert len(module.tables(data)) == 1


def test_a_response_that_is_not_the_app_is_recognised() -> None:
    """The check `/login` needed and nothing had.

    The sweep knew how to read a *failed* page -- the error boundary's text. It could not
    tell that the server had answered a route with something that is not a page at all: the
    auth middleware's `{"detail":"缺少访问令牌"}`, which Chrome renders as a `<pre>` inside its
    JSON viewer. No table, no empty column, no failure marker, so `/login` was reported as a
    clean route with no table for as long as the script existed -- and the login screen, the
    one a deployment cannot be entered without, was never rendered by it.

    The mount point is the test. Every document the application produces has `<div id="root">`;
    a document without it came from somewhere else, whatever it says.
    """
    module = _load_script()
    app = '<html><body><div id="root"><div class="ant-layout"></div></div></body></html>'
    assert module.not_the_app(app) == ""

    unauthorised = (
        '<html><head><meta charset="utf-8"></head><body><pre>{"detail":"缺少访问令牌",'
        '"code":"unauthenticated"}</pre><div class="json-formatter-container"></div></body></html>'
    )
    assert "JSON" in module.not_the_app(unauthorised), module.not_the_app(unauthorised)

    # Some other document that is not the app either, and that this cannot explain further.
    assert module.not_the_app("<html><body><h1>502 Bad Gateway</h1></body></html>") != ""


def test_the_fresh_install_pass_asks_a_different_question() -> None:
    """`--expect-empty` walks the same routes and must not inherit the seeded pass's rules.

    A table with no rows checks nothing, so the main sweep fails when nothing rendered -- and an
    empty instance renders nothing *on purpose*, on every screen. Running the two sets of rules
    together would fail the fresh-install pass on every route, and "the new instance has no
    data" is the one thing that pass already knows.

    What it must keep is the two checks that do mean something there: a page that crashed, and a
    response that is not the application. Those are what a new deployment can genuinely get
    wrong, and they are the reason the pass exists.
    """
    source = (ROOT / "scripts" / "ui_smoke.py").read_text(encoding="utf-8")

    # The flag exists, and the two data-shaped checks are switched off by it.
    assert "--expect-empty" in source
    assert "if page_tables and not args.expect_empty" in source or "[] if args.expect_empty else page_tables" in source
    assert "if not page_tables and not args.expect_empty" in source
    assert "if args.expect_empty" in source

    # The crash checks are not conditional on it: they run in both passes.
    assert "broken = failure_marker(html) or not_the_app(html)" in source
    # And the pass reports what it skipped rather than passing silently.
    assert "新装实例" in source


# -- What counts as an empty column --


def test_a_column_of_dashes_is_reported_as_empty() -> None:
    """The half that was missing, and the reason it matters.

    `render: (domain) => domain || '-'` draws a dash in every row after a field rename. The cell
    has text, so this sweep reported nothing -- and so did the component test, which was found by
    planting a rename on the ontology list's domain column and watching both stay green. A column
    of dashes carries exactly as much information as a column of blanks.
    """
    empty_columns = _load_script().empty_columns

    assert empty_columns(["名称", "业务领域"], [["甲", "-"], ["乙", "—"]]) == ["业务领域"]


def test_a_column_with_any_real_value_is_not_reported() -> None:
    """The other half, so the change cannot turn a sparse column into a standing finding."""
    empty_columns = _load_script().empty_columns

    assert empty_columns(["名称", "业务领域"], [["甲", "-"], ["乙", "合同管理"]]) == []
    # One row with text is enough, in a table of any size.
    assert empty_columns(["a"], [["-"], ["-"], ["值"], ["-"]]) == []


def test_a_genuinely_blank_column_is_still_reported() -> None:
    """The rule it started with, unchanged: an empty column is the defect this looks for."""
    empty_columns = _load_script().empty_columns

    assert empty_columns(["名称", "描述"], [["甲", ""], ["乙", "   "]]) == ["描述"]
