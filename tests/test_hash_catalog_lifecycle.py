"""F4 exercises a local fake host. No Docker or systemd daemon is involved."""

import json
import sys
from types import SimpleNamespace

import pytest

from deploy.nexus import hash_catalog_service as service


SOURCE = "1" * 64
APPROVAL = "2" * 64
MANIFEST = "3" * 64
GENERATION = "generation-" + "4" * 24
TIMER = "animedb-hash-catalog.timer"
ENABLE = ["/usr/bin/systemctl", "enable", "--now", TIMER]
DISABLE = ["/usr/bin/systemctl", "disable", "--now", TIMER]


def _coordinator_done(private_dir, source, state):
    (private_dir / (source + ".start-done.json")).write_text(json.dumps(
        dict(version=1, request_id=source, kind="start", state=state)))


@pytest.fixture
def host(tmp_path, monkeypatch):
    cfg = SimpleNamespace(private_dir=tmp_path, inbox=tmp_path)
    fake = SimpleNamespace(
        generation=GENERATION,
        complete=False,
        jobs_idle=True,
        enabled="disabled",
        active="inactive",
        calls=[],
        fail_after=None,
    )

    def run(argv, **kwargs):
        fake.calls.append(argv)
        if argv == ENABLE:
            fake.enabled, fake.active = "enabled", "active"
        elif argv == DISABLE:
            fake.enabled, fake.active = "disabled", "inactive"
        else:
            pytest.fail(f"unexpected systemd operation {argv}")
        if fake.fail_after == argv:
            raise OSError("interrupted after effect")
        return ""

    lifecycle = service.HashLifecycle(cfg, run=run)
    monkeypatch.setattr(lifecycle, "_generation", lambda: fake.generation)
    _coordinator_done(tmp_path, SOURCE, "NORMAL")

    def verify(record, *, idle):
        assert record["manifest_id"] == MANIFEST
        if fake.generation != record["generation"]:
            raise ValueError("generation differs")
        if idle and not fake.jobs_idle:
            raise ValueError("conflicting worker")
        return fake.complete

    monkeypatch.setattr(lifecycle, "_verified_coverage", verify)
    monkeypatch.setattr(lifecycle, "_timer_state", lambda: (fake.enabled, fake.active))
    return lifecycle, fake


def test_new_reorganization_schedules_once_and_does_not_repeat_on_resume(host):
    lifecycle, fake = host
    lifecycle.resume()
    assert fake.calls == []
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    assert fake.calls == [ENABLE]
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    assert fake.calls == [ENABLE]
    assert lifecycle._read_intent()["phase"] == "scheduled"


def test_existing_complete_catalog_does_not_start_an_empty_batch(host):
    lifecycle, fake = host
    fake.complete = True
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    assert fake.calls == []
    assert lifecycle._read_intent()["phase"] == "complete"


def test_clean_batch_completion_disables_only_the_hash_timer(host):
    lifecycle, fake = host
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    lifecycle.finish_after_batch()
    assert fake.calls == [ENABLE]
    fake.complete = True
    lifecycle.finish_after_batch()
    lifecycle.resume()
    assert fake.calls == [ENABLE, DISABLE]
    assert lifecycle._read_intent()["phase"] == "complete"


def test_crash_after_enable_recovers_same_intent_without_duplicate_start(host):
    lifecycle, fake = host
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    fake.fail_after = ENABLE
    with pytest.raises(OSError):
        lifecycle.resume()
    assert lifecycle._read_intent()["phase"] == "starting"

    fake.fail_after = None
    lifecycle.resume()
    assert fake.calls == [ENABLE]
    assert lifecycle._read_intent()["phase"] == "scheduled"


def test_crash_after_disable_keeps_completion_recoverable(host):
    lifecycle, fake = host
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    fake.complete = True
    fake.fail_after = DISABLE
    with pytest.raises(OSError):
        lifecycle.finish_after_batch()
    assert lifecycle._read_intent()["phase"] == "finishing"

    fake.fail_after = None
    lifecycle.resume()
    assert fake.calls == [ENABLE, DISABLE]
    assert lifecycle._read_intent()["phase"] == "complete"


def test_historical_progress_and_manual_timer_do_not_imply_authority(host):
    lifecycle, fake = host
    (lifecycle.config.private_dir / "progress.json").write_text(json.dumps({
        "outcome": "NORMAL", "app_ready": True, "source_sha256": SOURCE
    }))
    fake.enabled, fake.active = "enabled", "active"
    lifecycle.resume()
    lifecycle.finish_after_batch()
    assert fake.calls == []
    assert lifecycle._read_intent() is None

    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    with pytest.raises(ValueError, match="timer"):
        lifecycle.resume()
    assert fake.calls == []


def test_missing_or_unconfirmed_evidence_leaves_timer_alone(host, monkeypatch):
    lifecycle, fake = host
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    fake.jobs_idle = False
    with pytest.raises(ValueError, match="conflicting worker"):
        lifecycle.resume()
    fake.jobs_idle = True
    fake.generation = "generation-" + "5" * 24
    with pytest.raises(ValueError, match="generation"):
        lifecycle.resume()

    def invalid_schema(*args, **kwargs):
        raise ValueError("missing hash schema")

    monkeypatch.setattr(lifecycle, "_verified_coverage", invalid_schema)
    with pytest.raises(ValueError, match="schema"):
        lifecycle.resume()
    assert fake.calls == []
    assert lifecycle._read_intent()["phase"] == "pending"


@pytest.mark.parametrize("env, allowed", [
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "3"}, True),
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}, False),
    ({"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "3"}, False),
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "killed", "EXIT_STATUS": "3"}, False),
    ({}, False),
])
def test_finalizer_requires_a_clean_machine_completion_signal(env, allowed):
    assert service.completion_exit(env) is allowed


def test_coverage_executes_only_inside_the_live_approved_app(tmp_path, monkeypatch):
    cfg = SimpleNamespace(private_dir=tmp_path, state_dir=tmp_path / "state",
                          database_dir=tmp_path / "db", media_ro=tmp_path / "media",
                          nas_source="//nas.test/Anime", public_origin="http://test:8000")
    selected = SimpleNamespace(files=(tmp_path / GENERATION / "compose.1.yaml",), bindings=(
        {"target": "/pinned/data", "source": str(cfg.database_dir)},
        {"target": "/pinned/state", "source": str(cfg.state_dir)},
    ))
    app = dict(user="1000:1000", environment=dict(
        DATABASE_URL="sqlite:///file:///data/anime.db?mode=rw&uri=true",
        ANIME_PATH="/media/anime", REQUIRE_MOUNT="true",
    ), volumes=[
        {"target": "/data", "source": "/pinned/data"},
        {"target": "/state", "source": "/pinned/state"},
        {"target": "/media/anime", "source": str(cfg.media_ro)},
    ])
    image = {"image": "anime-db:v6-0123456", "uid": 1000, "gid": 1000}
    image_id = "sha256:" + "5" * 64
    container = "a" * 64
    live = {"image": image_id, "user": app["user"],
            "env": [f"{key}={value}" for key, value in app["environment"].items()], "mounts": [
        {"Type": "bind", "Destination": row["target"], "Source": row["source"],
         "RW": row["target"] != "/media/anime"} for row in app["volumes"]
    ]}
    commands = {
        ("/usr/bin/findmnt", "--kernel", "--raw", "--noheadings", "--mountpoint", str(cfg.media_ro),
         "--types", "cifs", "--output", "SOURCE,VFS-OPTIONS"): f"{cfg.nas_source} ro,relatime",
        ("/usr/bin/docker", "ps", "--format", "{{.Names}}"): "anime-db-app-1\n",
        ("/usr/bin/systemctl", "show", "animedb-hash-catalog.service", "--property=ActiveState", "--value"):
            "inactive",
        ("approved-compose", "--profile", "hash-catalog", "ps", "--status", "running", "--quiet", "app"):
            container,
        ("/usr/bin/docker", "image", "inspect", "--format", "{{.Id}}", image["image"]): image_id,
        ("/usr/bin/docker", "inspect", "--format",
         '{"image":{{json .Image}},"user":{{json .Config.User}},'
         '"env":{{json .Config.Env}},"mounts":{{json .Mounts}}}', container):
            json.dumps(live),
        ("/usr/bin/docker", "exec", container, "python", "-B", "-m", "app.tools.hash_catalog",
         "--lifecycle-check", MANIFEST): '{"complete":false}',
    }
    calls = []

    def run(argv, **kwargs):
        calls.append(tuple(argv))
        return commands[tuple(argv)]

    lifecycle = service.HashLifecycle(cfg, run=run, healthy=lambda url: url == "http://test:8000/_service/app-health")
    monkeypatch.setattr(lifecycle, "_deployment", lambda: (selected, image))
    monkeypatch.setattr(service, "compose", lambda deployment: ["approved-compose"])
    monkeypatch.setattr(service, "verified_profile", lambda *args, **kwargs: (app, ["--once"]))
    record = {"generation": GENERATION, "manifest_id": MANIFEST}

    assert lifecycle._verified_coverage(record, idle=True) is False
    assert calls == list(commands)

    live["mounts"][2]["RW"] = True
    commands[list(commands)[5]] = json.dumps(live)
    calls.clear()
    with pytest.raises(ValueError, match="bind"):
        lifecycle._verified_coverage(record, idle=True)
    assert not any("exec" in call for call in calls)


@pytest.mark.parametrize("handled_failure", [False, True])
def test_boot_requires_exact_normal_without_explicit_stop(host, handled_failure):
    lifecycle, fake = host
    lifecycle.expect_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    assert fake.calls == []

    result = lifecycle.config.inbox / (SOURCE + ".result.json")
    result.write_text(json.dumps(dict(state="STOP", source_sha256=SOURCE,
                                      approved_sha256=APPROVAL, manifest_id=MANIFEST)))
    lifecycle.resume()
    assert fake.calls == []

    complete_result = dict(state="NORMAL", source_sha256=SOURCE,
                           approved_sha256=APPROVAL, manifest_id=MANIFEST, started=True,
                           total=3, completed=3, remaining=0, error=None, removed_directories=[])
    result.write_text(json.dumps({**complete_result, "manifest_id": "8" * 64}))
    lifecycle.resume()
    assert fake.calls == []

    result.write_text(json.dumps(complete_result))
    if handled_failure:
        (lifecycle.config.private_dir / (SOURCE + ".start-error.json")).write_text("{}")
    lifecycle.resume()
    assert fake.calls == ([] if handled_failure else [ENABLE])


def test_an_existing_result_cannot_create_a_pending_intent(host):
    lifecycle, fake = host
    result = lifecycle.config.inbox / (SOURCE + ".result.json")
    result.write_text("{}")
    with pytest.raises(ValueError, match="new E7"):
        lifecycle.expect_normal(SOURCE, APPROVAL, MANIFEST)
    assert lifecycle._read_intent() is None
    assert fake.calls == []


def test_finalizer_is_only_queued_for_successful_exit_three(monkeypatch):
    commands = []
    monkeypatch.setattr(service.os, "geteuid", lambda: 0)
    monkeypatch.setattr(sys, "argv", ["hash_catalog_service.py", "--queue-finalize"])
    monkeypatch.setattr(service, "run_command", lambda argv, **_: commands.append(argv))
    monkeypatch.setenv("SERVICE_RESULT", "success")
    monkeypatch.setenv("EXIT_CODE", "exited")
    monkeypatch.setenv("EXIT_STATUS", "0")
    service.main()
    assert commands == []
    monkeypatch.setenv("EXIT_STATUS", "3")
    service.main()
    assert commands == [[
        "/usr/bin/systemctl", "--no-block", "start", "animedb-hash-catalog-finalize.service",
    ]]


def test_fresh_e7_can_supersede_stale_approval_only_with_idle_timer(host):
    lifecycle, fake = host
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    fake.generation = "generation-" + "5" * 24
    other_source = "9" * 64
    with pytest.raises(ValueError, match="owns"):
        lifecycle.expect_normal(other_source, APPROVAL, MANIFEST)
    fake.enabled, fake.active = "disabled", "inactive"
    lifecycle.expect_normal(other_source, APPROVAL, MANIFEST)
    assert lifecycle._read_intent()["source_sha256"] == other_source
    assert lifecycle._read_intent()["phase"] == "awaiting"
    assert fake.calls == [ENABLE]


@pytest.mark.parametrize("done", ["missing", "STOP", "UNVERIFIED", "foreign"])
def test_boot_requires_the_coordinator_normal_receipt(host, done):
    # An abruptly interrupted coordinator is recovered as STOP/interrupted
    # without a start-error receipt, although E7 may have written NORMAL.
    lifecycle, fake = host
    receipt = lifecycle.config.private_dir / (SOURCE + ".start-done.json")
    receipt.unlink()
    if done == "foreign":
        _coordinator_done(lifecycle.config.private_dir, "9" * 64, "NORMAL")
    elif done != "missing":
        _coordinator_done(lifecycle.config.private_dir, SOURCE, done)
    lifecycle.expect_normal(SOURCE, APPROVAL, MANIFEST)
    (lifecycle.config.inbox / (SOURCE + ".result.json")).write_text(json.dumps(dict(
        state="NORMAL", source_sha256=SOURCE, approved_sha256=APPROVAL, manifest_id=MANIFEST,
        started=True, total=3, completed=3, remaining=0, error=None, removed_directories=[])))
    lifecycle.resume()
    lifecycle.record_normal(SOURCE, APPROVAL, MANIFEST)
    lifecycle.resume()
    assert fake.calls == []
    assert lifecycle._read_intent()["phase"] == "pending"
    if done == "missing":
        # The coordinator publishes its receipt later; the same intent then proceeds once.
        _coordinator_done(lifecycle.config.private_dir, SOURCE, "NORMAL")
        lifecycle.resume()
        lifecycle.resume()
        assert fake.calls == [ENABLE]
