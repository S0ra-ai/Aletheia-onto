"""The `aletheia` command line.

ROADMAP stage F. What is being tested is not argument parsing -- it is the two
properties that make a CLI safe to hand to an operator:

- **The governance gate is not bypassable by convenience.** `publish` without `--force`
  must refuse and say why. A CLI flag that skipped the release gate would make the gate
  advisory, which is the same failure as ADR-0002's "skip on error".
- **A CLI-initialised database is not missing tables.** If `init` created fewer schemas
  than the HTTP startup does, the difference surfaces much later as "this feature
  returns nothing", which reads as a bug rather than as a setup gap.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from ontology_platform.cli import build_parser, main


def _run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _json(capsys, *argv: str) -> dict:
    code, out, _ = _run(capsys, *argv)
    assert code == 0, out
    # Some commands print more than one document (demo runs init first); take the last.
    documents = [chunk for chunk in out.split("\n{") if chunk.strip()]
    payload = documents[-1]
    if not payload.lstrip().startswith("{"):
        payload = "{" + payload
    return json.loads(payload)


@pytest.fixture
def platform_db(tmp_path: Path) -> Path:
    return tmp_path / "platform.sqlite3"


@pytest.fixture
def source_db(tmp_path: Path) -> Path:
    path = tmp_path / "business.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        create table customers (id integer primary key, name text not null, credit_status text not null);
        create table contracts (
            id integer primary key,
            customer_id integer not null references customers(id),
            amount numeric not null,
            status text not null,
            signed_date text
        );
        insert into customers values (1, '甲公司', 'normal');
        insert into contracts values (1, 1, 500, 'effective', '2026-01-01');
        """
    )
    conn.commit()
    conn.close()
    return path


# -- Surface --


def test_every_subcommand_is_reachable() -> None:
    """A subcommand with no handler wired up fails only when someone runs it."""
    parser = build_parser()
    actions = [action for action in parser._actions if action.dest == "command"]
    assert actions, "未找到子命令分组"
    for name, subparser in actions[0].choices.items():
        assert subparser.get_default("func") is not None, f"{name} 未绑定处理函数"


def test_expected_commands_exist() -> None:
    parser = build_parser()
    choices = next(action for action in parser._actions if action.dest == "command").choices
    assert {"init", "connect", "model", "assess", "publish", "demo", "serve", "doctor"} <= set(choices)


def test_a_command_is_required() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


# -- init --


def test_init_creates_the_platform_database_and_reports_where(capsys, platform_db) -> None:
    """A CLI that silently defaults elsewhere produces work that cannot be found."""
    payload = _json(capsys, "--platform-db", str(platform_db), "init")
    assert payload["platformDb"] == str(platform_db)
    assert platform_db.exists()


def test_init_creates_every_schema_the_server_would(capsys, platform_db) -> None:
    """Otherwise a missing table surfaces later as "this feature returns nothing"."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    with sqlite3.connect(platform_db) as conn:
        tables = {row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
    # One representative table per optional feature schema.
    expected = {
        "business_object",
        "business_rule",
        "platform_user",
        "workflow_definition",
        "agent_role",
        "knowledge_document",
        "cross_object_aggregate",
        "business_event",
        "conversation",
    }
    assert expected <= tables, f"缺少表: {sorted(expected - tables)}"


def test_init_is_idempotent(capsys, platform_db) -> None:
    _json(capsys, "--platform-db", str(platform_db), "init")
    payload = _json(capsys, "--platform-db", str(platform_db), "init")
    # The bootstrap admin already exists, so no new credentials are minted.
    assert payload["bootstrapAdmin"] is None


# -- The loop --


def test_connect_scans_and_points_at_the_next_step(capsys, platform_db, source_db) -> None:
    _json(capsys, "--platform-db", str(platform_db), "init")
    payload = _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    assert payload["dataSourceId"] == 1
    assert "model 1" in payload["next"]


def test_model_generates_a_draft_that_is_not_published(capsys, platform_db, source_db) -> None:
    """A draft whose mappings are unreviewed must not be publishable by accident."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    payload = _json(capsys, "--platform-db", str(platform_db), "model", "1")
    assert payload["status"] == "draft"
    assert payload["objects"]


def test_assess_leads_with_the_verdict(capsys, platform_db, source_db) -> None:
    """Printing all the evidence by default would bury the answer."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    payload = _json(capsys, "--platform-db", str(platform_db), "assess", "1", "contract", "1")
    assert payload["decision"] in {"approved", "review", "blocked"}
    assert "failedRules" in payload
    assert "record" not in payload


def test_verbose_assess_carries_the_full_evidence(capsys, platform_db, source_db) -> None:
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    payload = _json(capsys, "--platform-db", str(platform_db), "assess", "1", "contract", "1", "--verbose")
    assert "ruleResults" in payload


# -- The gate --


def test_publish_refuses_when_the_gate_finds_a_blocker(capsys, platform_db, source_db) -> None:
    """The property that matters most here. A convenience flag that skipped the gate
    would make the gate advisory."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    code, _, _ = _run(capsys, "--platform-db", str(platform_db), "publish", "1")
    assert code == 1


def test_the_refusal_says_what_to_do_about_it(capsys, platform_db, source_db) -> None:
    """A refusal names the obstacle -- and offers `--force` only where `--force` applies.

    The mapping review this deployment has not done is a precondition, not a gate finding:
    `force` cannot skip it (see the note in `test_force_publish_is_audited`). The CLI offered
    it anyway, for this and for every other refusal including a missing ontology, which sends
    the reader to a flag that cannot help them. That is the same defect as an error naming the
    wrong cause, one step further on.
    """
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")

    _, _, error = _run(capsys, "--platform-db", str(platform_db), "publish", "1")
    assert "审核" in error, error
    assert "--force" not in error, f"强制发布对未审核映射无效，不应作为建议: {error}"


def test_a_missing_ontology_is_not_offered_the_force_flag(capsys, platform_db) -> None:
    """Nothing `force` does can create the ontology the caller asked for."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    code, _, error = _run(capsys, "--platform-db", str(platform_db), "publish", "999")
    assert code == 1
    assert "不存在" in error, error
    assert "--force" not in error, error


def test_force_publish_is_audited(capsys, platform_db, source_db) -> None:
    """An override that left no trace would be indistinguishable from a clean release.

    Note what `--force` does *not* cover: unreviewed mappings are a hard precondition,
    not a gate finding, so force cannot skip them. That distinction is deliberate --
    publishing an ontology whose mappings nobody looked at would make every verdict
    derived from it unaccountable, and no flag should be able to authorise that.
    """
    from ontology_platform.governance import list_semantic_mappings, review_semantic_mapping

    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    for mapping in list_semantic_mappings(platform_db, 1)["items"]:
        review_semantic_mapping(platform_db, mapping["id"], "confirmed", "reviewer", "")
    _json(capsys, "--platform-db", str(platform_db), "publish", "1", "--force", "--actor", "tester")
    with sqlite3.connect(platform_db) as conn:
        rows = conn.execute("select actor, detail from audit_log where action like '%publish%'").fetchall()
    assert rows, "强制发布未写入审计"
    assert any(row[0] == "tester" for row in rows)


def test_force_cannot_skip_unreviewed_mappings(capsys, platform_db, source_db) -> None:
    """Publishing an ontology whose mappings nobody reviewed would make every verdict
    derived from it unaccountable. No flag authorises that."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    code, _, error = _run(capsys, "--platform-db", str(platform_db), "publish", "1", "--force")
    assert code == 1
    assert "待审核" in error


# -- demo and doctor --


def test_demo_runs_the_whole_loop(capsys, tmp_path) -> None:
    payload = _json(
        capsys,
        "--platform-db",
        str(tmp_path / "demo.sqlite3"),
        "demo",
        "--sample-db",
        str(tmp_path / "sample.sqlite3"),
    )
    assert payload["decision"] in {"approved", "review", "blocked"}
    assert payload["objectCode"], "样例对象编码应从蓝图词汇中发现，而不是硬编码"


def test_quiet_demo_emits_exactly_one_document(capsys, tmp_path) -> None:
    """A caller parsing the output wants one document, not a concatenated stream --
    splitting one is fiddly enough that everyone gets it slightly wrong."""
    code, out, _ = _run(
        capsys,
        "--platform-db",
        str(tmp_path / "demo.sqlite3"),
        "demo",
        "--quiet",
        "--sample-db",
        str(tmp_path / "sample.sqlite3"),
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["decision"] in {"approved", "review", "blocked"}


def test_doctor_reports_configuration_and_extension_points(capsys, platform_db) -> None:
    """The three things that account for most "it does nothing" reports."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    payload = _json(capsys, "--platform-db", str(platform_db), "doctor")
    assert payload["initialised"] is True
    assert payload["sourceTypes"]
    assert payload["resolverKinds"]
    assert payload["ruleFunctions"]
    assert set(payload["extras"]) == {"web", "postgresql", "mysql", "documents"}


def test_doctor_says_which_driver_an_inactive_source_needs(capsys, platform_db) -> None:
    """ "Why is Oracle not in the list" is the most common question here, so it is answered
    rather than requiring someone to read the source."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    payload = _json(capsys, "--platform-db", str(platform_db), "doctor")
    declared = {item["sourceType"]: item for item in payload["declaredSqlSources"]}
    assert {"oracle", "sqlserver", "dameng", "kingbase"} <= set(declared)
    for item in declared.values():
        # Either it works, or it names the package to install.
        assert item["available"] or item["hint"], item
    assert payload["writebackSchemes"], "写回通道应可见"
    assert "csv" in payload["sourceTypes"], "CSV 无需驱动，应默认可用"


def test_assess_can_target_a_past_moment(capsys, platform_db, source_db) -> None:
    """A past-tense verdict must echo the moment, or it is indistinguishable from one about
    the present."""
    from ontology_platform.temporal import record_attribute_version

    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    record_attribute_version(platform_db, 1, "contract", "1", "amount", 99999, valid_from="2026-01-01")
    payload = _json(capsys, "--platform-db", str(platform_db), "assess", "1", "contract", "1", "--as-of", "2026-02-01")
    assert payload["asOf"] == "2026-02-01 00:00:00"


def test_an_unparseable_as_of_is_refused(capsys, platform_db, source_db) -> None:
    """Silently ignoring it would return a present-tense verdict to a caller who asked for a
    past one."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    _json(capsys, "--platform-db", str(platform_db), "connect", str(source_db), "--domain", "合同管理")
    _json(capsys, "--platform-db", str(platform_db), "model", "1")
    code, _, error = _run(capsys, "--platform-db", str(platform_db), "assess", "1", "contract", "1", "--as-of", "去年")
    assert code == 1
    assert "Traceback" not in error


def test_doctor_says_what_to_do_when_uninitialised(capsys, tmp_path) -> None:
    payload = _json(capsys, "--platform-db", str(tmp_path / "absent.sqlite3"), "doctor")
    # An empty SQLite file is created on connect, so "initialised" may be true while the
    # schema is absent; either way doctor must not raise.
    assert "platformDb" in payload


def test_an_error_is_a_message_not_a_traceback(capsys, platform_db) -> None:
    """A stack trace is the wrong output for an operator running a command."""
    _json(capsys, "--platform-db", str(platform_db), "init")
    code = main(["--platform-db", str(platform_db), "model", "999"])
    captured = capsys.readouterr()
    assert code == 1
    assert "Traceback" not in captured.err
    assert "aletheia:" in captured.err


# -- verify: the conformance gate --


def test_verify_lists_every_suite_with_its_extension_point(capsys) -> None:
    """An integrator needs to know which entry point group a suite corresponds to, or they
    can verify an implementation they never registered."""
    payload = _json(capsys, "verify", "--list")
    suites = {item["suite"]: item for item in payload["suites"]}
    assert len(suites) >= 5
    for item in suites.values():
        assert item["extensionPoint"].startswith("aletheia.")


def test_verify_without_a_suite_shows_the_list_rather_than_failing(capsys) -> None:
    payload = _json(capsys, "verify")
    assert payload["suites"]


def test_verify_passes_for_a_builtin_backend(capsys) -> None:
    payload = _json(capsys, "verify", "retrieval_backend")
    assert payload["conformant"] is True
    assert payload["checked"] > 0


def test_verify_checks_a_data_source_adapter_against_a_real_source(capsys, tmp_path) -> None:
    """The contract is behavioural, so it needs a live source -- a signature check would miss
    exactly the asymmetries that matter."""
    directory = tmp_path / "extract"
    directory.mkdir()
    (directory / "things.csv").write_text("id,name\n1,alpha\n", encoding="utf-8")
    payload = _json(
        capsys, "verify", "data_source_adapter", "--source-type", "csv", "--uri", str(directory), "--table", "things"
    )
    assert payload["conformant"] is True


def test_verify_refuses_a_data_source_suite_without_a_source(capsys) -> None:
    code, _, error = _run(capsys, "verify", "data_source_adapter")
    assert code == 1
    assert "--source-type" in error


def test_verify_points_at_the_library_for_suites_needing_a_live_subject(capsys) -> None:
    """Resolvers and executors need a runtime or a request object, so the CLI says where to
    go rather than pretending it can construct one."""
    code, _, error = _run(capsys, "verify", "instance_resolver")
    assert code == 1
    assert "conformance" in error


def test_verify_exits_non_zero_for_a_non_conformant_implementation(capsys) -> None:
    """Most of the value is being usable as a CI gate, which needs the exit code."""
    import random

    from ontology_platform.retrieval import register_embedding_model

    register_embedding_model("cli-random", lambda text: [random.random()], replace=True)
    code, out, _ = _run(capsys, "verify", "embedding_model", "--name", "cli-random")
    assert code == 1
    payload = json.loads(out)
    assert payload["conformant"] is False
    # The failure names the consequence, not just the rule.
    assert any(item["why"] for item in payload["failures"])


# -- preflight: the deployment gate --


def test_preflight_lists_its_checks(capsys) -> None:
    payload = _json(capsys, "preflight", "--list")
    assert payload["checks"]
    for item in payload["checks"]:
        assert item["remedy"], f"{item['name']} 缺少处理建议"


def test_preflight_blocks_on_disabled_authentication(capsys, monkeypatch, tmp_path) -> None:
    """The one that matters most: the whole API becomes reachable with no token."""
    database = tmp_path / "platform.sqlite3"
    database.write_bytes(b"")
    database.chmod(0o600)
    monkeypatch.setenv("ONTOLOGY_AUTH_DISABLED", "1")
    code, out, error = _run(capsys, "--platform-db", str(database), "preflight")
    assert code == 1
    assert json.loads(out)["ready"] is False
    # The remedy goes to stderr so a pipeline log shows it without parsing JSON.
    assert "ONTOLOGY_AUTH_DISABLED" in error


def test_preflight_passes_a_sound_configuration(capsys, monkeypatch, tmp_path) -> None:
    """A gate nothing can pass gets bypassed rather than fixed."""
    database = tmp_path / "platform.sqlite3"
    database.write_bytes(b"")
    database.chmod(0o600)
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", "Xk8vQ2mNp7rT4wZa")
    monkeypatch.setenv("ONTOLOGY_ALLOWED_ORIGINS", "https://ontology.example.com")
    monkeypatch.setenv("ONTOLOGY_PLATFORM_DB_TYPE", "sqlite")
    payload = _json(capsys, "--platform-db", str(database), "preflight")
    assert payload["ready"] is True


def test_preflight_reports_sqlite_with_several_workers(capsys, monkeypatch, tmp_path) -> None:
    database = tmp_path / "platform.sqlite3"
    database.write_bytes(b"")
    database.chmod(0o600)
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", "Xk8vQ2mNp7rT4wZa")
    monkeypatch.setenv("ONTOLOGY_ALLOWED_ORIGINS", "https://ontology.example.com")
    monkeypatch.setenv("ONTOLOGY_PLATFORM_DB_TYPE", "sqlite")
    code, out, _ = _run(capsys, "--platform-db", str(database), "preflight", "--workers", "4")
    assert code == 1
    assert "多工作进程未搭配 SQLite" in {item["name"] for item in json.loads(out)["blockers"]}


def test_serve_refuses_to_expose_an_unsafe_deployment(capsys, monkeypatch, tmp_path) -> None:
    """Binding to a non-loopback address makes the blockers exploitable rather than
    theoretical, and nobody remembers to run a separate command."""
    database = tmp_path / "platform.sqlite3"
    database.write_bytes(b"")
    database.chmod(0o600)
    monkeypatch.setenv("ONTOLOGY_AUTH_DISABLED", "1")
    code, _, error = _run(capsys, "--platform-db", str(database), "serve", "--host", "0.0.0.0")
    assert code == 1
    assert "部署前自检未通过" in error


def test_serve_on_loopback_does_not_run_preflight(capsys, monkeypatch, tmp_path) -> None:
    """Local development must stay frictionless, or the check gets disabled globally.

    Verified by intercepting the spawn: reaching it proves preflight did not intercept.

    `serve --platform-db X` runs the server in a child process, because
    `database.DEFAULT_PLATFORM_DB` is resolved at import time and setting the environment
    variable in-process would change a constant that was already fixed. So the thing to
    intercept is `subprocess.call`, not `uvicorn.run` -- patching the latter used to work and
    now lets a real server start, which hangs the suite rather than failing it.
    """
    from ontology_platform import cli

    started: dict[str, object] = {}
    monkeypatch.setenv("ONTOLOGY_AUTH_DISABLED", "1")
    monkeypatch.setitem(sys.modules, "uvicorn", object())

    def _fake_call(command, env=None, **kwargs):
        started["command"] = list(command)
        return 0

    monkeypatch.setattr(cli.subprocess, "call", _fake_call)
    code, _, _ = _run(capsys, "--platform-db", str(tmp_path / "p.sqlite3"), "serve", "--host", "127.0.0.1")
    assert code == 0
    command = started.get("command")
    assert command is not None, "preflight 拦下了本机监听，本地开发会因此产生摩擦"
    assert "127.0.0.1" in command


def test_serve_forwards_workers_and_log_level_to_uvicorn(capsys, monkeypatch, tmp_path) -> None:
    """The production wrapper and the CLI must configure the same process shape."""
    from ontology_platform import cli

    started: dict[str, object] = {}
    monkeypatch.setitem(sys.modules, "uvicorn", object())

    def _fake_call(command, env=None, **kwargs):
        started["command"] = list(command)
        return 0

    monkeypatch.setattr(cli.subprocess, "call", _fake_call)
    code, _, _ = _run(
        capsys,
        "--platform-db",
        str(tmp_path / "p.sqlite3"),
        "serve",
        "--host",
        "127.0.0.1",
        "--workers",
        "3",
        "--log-level",
        "warning",
    )
    assert code == 0
    command = started["command"]
    assert command[command.index("--workers") + 1] == "3"
    assert command[command.index("--log-level") + 1] == "warning"


def test_reload_rejects_multiple_workers(capsys, tmp_path) -> None:
    code, _, error = _run(
        capsys,
        "--platform-db",
        str(tmp_path / "p.sqlite3"),
        "serve",
        "--reload",
        "--workers",
        "2",
    )
    assert code == 1
    assert "不能与多个 worker" in error


def test_the_browser_demo_produces_the_same_thing_the_terminal_one_does(capsys, tmp_path) -> None:
    """Both entry points are named "demo", so they must demonstrate the same thing.

    The scenario was written out three times -- CLI, HTTP layer, and a script -- and the
    copies had drifted: the terminal path assessed an instance and the browser's did not. So
    a reader who clicked 先体验演示, captioned "quickly see one complete verdict", arrived at
    a workbench reporting **zero** decisions, while the same word in a terminal produced one.

    They share `ontology_platform.demo` now, and this asserts the outcome rather than the
    sharing: an implementation that inlines the scenario again fails here.
    """
    from ontology_platform.database import connect, initialize_platform_db
    from ontology_platform.demo import run_contract_demo

    platform_db = tmp_path / "platform.sqlite3"
    initialize_platform_db(platform_db)
    result = run_contract_demo(platform_db, tmp_path / "sample.sqlite3")

    assert result["decision"] in {"approved", "review", "blocked"}

    cli_payload = _json(
        capsys,
        "--platform-db",
        str(tmp_path / "cli.sqlite3"),
        "demo",
        "--quiet",
        "--sample-db",
        str(tmp_path / "cli-sample.sqlite3"),
    )
    assert cli_payload["decision"] == result["decision"], "两条演示路径必须得出同一个结论"
    assert cli_payload["objectCode"] == result["objectCode"]

    # The capabilities the demo exists to make visible. An empty screen is
    # indistinguishable from a missing feature, which is why the scenario writes each --
    # a verdict, an event, a recorded value, and a workflow that actually moves once.
    with connect(platform_db) as conn:
        ontology_id = result["ontologyId"]
        assert conn.execute("select count(*) from decision_record").fetchone()[0] == 1
        assert (
            conn.execute("select count(*) from business_event_type where ontology_id = ?", (ontology_id,)).fetchone()[0]
            >= 1
        )
        # One explicit event plus whatever the workflow mirrors onto the same timeline. The
        # count is not the contract; an empty timeline is.
        codes = {
            row[0]
            for row in conn.execute("select event_code from business_event where ontology_id = ?", (ontology_id,))
        }
        assert "signed" in codes, codes
        assert (
            conn.execute("select count(*) from attribute_version where ontology_id = ?", (ontology_id,)).fetchone()[0]
            == 1
        )
        assert conn.execute("select count(*) from workflow_definition").fetchone()[0] == 1
        state = conn.execute("select current_state from instance_workflow").fetchone()
        assert state is not None and state[0] != "draft", "演示应当让实例真的流转一次"


# -- Every subcommand, run once --


def _seeded_platform(tmp_path: Path) -> tuple[Path, Path]:
    """A platform with the demo scenario in it, and the sample database it came from."""
    platform_db = tmp_path / "platform.sqlite3"
    sample_db = tmp_path / "sample.sqlite3"
    assert main(["--platform-db", str(platform_db), "init"]) == 0
    assert main(["--platform-db", str(platform_db), "demo", "--sample-db", str(sample_db), "--quiet"]) == 0
    return platform_db, sample_db


# Every subcommand the parser declares, with args that exercise it. `serve` is excluded: it
# blocks until stopped, so running it here would hang the suite -- it is covered end to end
# by the CI quickstart job instead.
CLI_INVOCATIONS: tuple[tuple[tuple[str, ...], set[int]], ...] = (
    (("doctor",), {0}),
    (("preflight",), {0, 1}),  # 1 is a blocker on a fresh database, which is the point of it
    (("verify",), {0}),
    (("model", "1"), {0}),
    (("assess", "1", "contract", "1"), {0}),
    (("assess", "1", "contract", "999"), {1}),  # a deliberate refusal, not a crash
    (("publish", "1", "--actor", "tester"), {0, 1}),
    (("export", "1", "--format", "jsonld"), {0}),
    (("export", "1", "--format", "turtle"), {0}),
    (("export", "1", "--format", "owl"), {0}),
    (("export", "1", "--format", "shacl"), {0}),
    (("audit", "--start", "2020-01-01", "--end", "2030-01-01"), {0, 1}),
    (("codegen", "1", "--allow-draft"), {0, 1}),
    (("bundle-export", "1", "--output", "{tmp}/bundle.json"), {0, 1}),
    (("bundle-import", "{tmp}/bundle.json", "--version", "9.0.0"), {1}),
    (("api-key-list",), {0}),
    (
        ("api-key-create", "routed-key", "--role", "analyst", "--expires-days", "1", "--actor", "tester"),
        {0},
    ),
    (("api-key-revoke", "1", "--actor", "tester"), {0}),
    (("passwd", "--username", "admin", "--password", "Routed-Passw0rd!x"), {0}),
    (("new", "routed_project", "--directory", "{tmp}/routed", "--domain", "测试"), {0}),
    (("new", "bad-name", "--directory", "{tmp}/bad"), {1}),  # a message, not a traceback
)


def test_every_subcommand_runs_once_and_never_traces_back(tmp_path: Path, capsys) -> None:
    """The CLI surface, walked the way the last three defects were found -- but as a check.

    Those were found by being a user for an afternoon: generate a project, install it, run
    it. That does not survive the afternoon. This runs each subcommand against a seeded
    instance and asserts two things: the exit code is one the command means, and nothing
    prints a traceback. A refusal with a sentence is correct behaviour; a stack trace is not.

    The list is asserted to cover every subcommand the parser declares, so a new one cannot
    be added without being walked.
    """
    platform_db, sample_db = _seeded_platform(tmp_path)

    for args, allowed in CLI_INVOCATIONS:
        concrete = tuple(part.format(tmp=tmp_path) for part in args)
        code, out, err = _run(capsys, "--platform-db", str(platform_db), *concrete)
        assert code in allowed, f"{' '.join(concrete)} -> {code}\nstdout: {out[:400]}\nstderr: {err[:400]}"
        assert "Traceback" not in err, f"{' '.join(concrete)} 打印了堆栈:\n{err[-600:]}"
        assert out or err, f"{' '.join(concrete)} 什么都没输出"

    # A second run over the same database: the commands that create things must survive
    # being asked twice.
    code, out, err = _run(capsys, "--platform-db", str(platform_db), "model", "1")
    assert code == 0 and "Traceback" not in err, err[-400:]

    # `connect` on a source that is already registered.
    code, out, err = _run(
        capsys, "--platform-db", str(platform_db), "connect", str(sample_db), "--name", "again", "--domain", "测试"
    )
    assert code == 0, err[-400:]


def test_the_walk_covers_every_subcommand_the_parser_declares() -> None:
    """A subcommand nobody runs is a subcommand nobody has tried.

    `serve` is the one exception and it says so where the list is defined: it blocks, and the
    CI quickstart job starts it and talks to it over HTTP.
    """
    from ontology_platform.cli import build_parser

    subcommands = {name for action in build_parser()._actions for name in getattr(action, "choices", {}) or {}}
    walked = {args[0] for args, _allowed in CLI_INVOCATIONS}
    # `init` and `demo` build the instance every other invocation runs against, and are
    # asserted there; `connect` is run twice above, the second time on an already-registered
    # source. `serve` blocks, and the CI quickstart job starts it and talks to it over HTTP.
    # `mcp` also blocks: it is a stdio protocol loop, exercised by `test_mcp_server.py`.
    accounted_for = {"serve", "init", "demo", "connect", "mcp"}
    assert subcommands, "没有从 parser 里枚举到任何子命令，枚举方式或已失效"
    assert subcommands - walked == accounted_for, (
        f"以下子命令既没有被走查，也不在已记账的名单里：{sorted(subcommands - walked - accounted_for)}"
    )
