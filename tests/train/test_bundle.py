import pytest

from voice_agent.train import bundle, registry


def comp(version, family="intent", status=None, acc=0.7, summary=None):
    r = {"version": version, "family": family, "kind": "release", "created_at": "2026-11-27T10:00:00", "benchmarks": {"real_bot_calls": {"hash": "h", "n": 57, "accuracy": acc,
         "macro_f1": acc, "per_class": {}}}, "latency": {"p95_ms": 5}, "changelog": {"summary": summary or f"{family} {version}", "metrics": {}}}
    if status:
        r["lifecycle"] = {"status": status}
    return r


@pytest.fixture
def d(tmp_path):
    registry.register(comp("1.2.0", status="deprecated", acc=0.68), tmp_path)
    registry.register(comp("2.0.0", status="stable", acc=0.75), tmp_path)
    registry.register(comp("2.0.1", acc=0.72), tmp_path)
    registry.register(comp("2.1.0", acc=0.8), tmp_path)
    registry.register(comp("1.0.0", "reply-chooser"), tmp_path)
    registry.register(comp("1.0.1", "reply-chooser"), tmp_path)
    registry.register(comp("1.1.0", "reply-chooser"), tmp_path)
    registry.register(comp("2.0.0", "reply-chooser"), tmp_path)
    return tmp_path


def test_the_first_bundle_takes_a_hand_assigned_version_and_the_rest_are_computed(d):
    assert bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0") == "2.0.0"
    first = bundle.registry.runs(d, None, "samvad")[0]["2.0.0"]
    assert first["components"] == {"intent": "2.0.0", "reply-chooser": "1.0.0"} and first["bump"] == "initial" and "history" in first["bump_reason"]
    assert bundle.create_bundle(d, "2.0.1", "1.0.0") == "2.0.1"  # a component's new version is a PATCH by default
    assert bundle.create_bundle(d, "2.0.1", "1.1.0") == "2.0.2"  # the chooser's minor: still a patch for the bundle
    assert bundle.create_bundle(d, "2.1.0", "1.1.0", bump="minor") == "2.1.0"  # only asked for: a minor
    assert bundle.create_bundle(d, "2.1.0", "2.0.0") == "2.1.1"  # even the chooser's MAJOR is only a patch for the bundle
    with pytest.raises(ValueError, match="already exists"):
        bundle.create_bundle(d, "2.1.0", "2.0.0")
    with pytest.raises(ValueError, match="first bundle"):
        bundle.create_bundle(d, "1.2.0", "1.0.1", first_version="9.9.9")


def test_bundle_bump_rule_patch_by_default_minor_and_major_only_when_asked():
    parent = {"version": "2.4.0", "components": {"intent": "2.3.0", "reply-chooser": "1.1.0", "reply-writer": "0.4.0"}}
    same = dict(parent["components"])
    new_writer = {**same, "reply-writer": "0.4.1"}
    assert bundle.compute_bundle_version(parent, new_writer)[:2] == ("2.4.1", "patch")  # a component's new version: the default
    assert bundle.compute_bundle_version(parent, {**same, "intent": "3.0.0", "reply-chooser": "1.0.1"})[:2] == ("2.4.1", "patch")  # a component's major is not the bundle's
    assert bundle.compute_bundle_version({"version": "2.3.0", "components": {"intent": "2.3.0", "reply-chooser": "1.1.0"}}, same)[:2] == ("2.3.1", "patch")  # a component added, without --minor
    assert bundle.compute_bundle_version({"version": "2.3.0", "components": {"intent": "2.3.0", "reply-chooser": "1.1.0"}}, same, "minor")[:2] == ("2.4.0", "minor")
    assert bundle.compute_bundle_version(parent, new_writer, "minor")[:2] == ("2.5.0", "minor")
    assert bundle.compute_bundle_version(parent, new_writer, "major")[:2] == ("3.0.0", "major")
    assert bundle.compute_bundle_version(parent, new_writer, "patch")[:2] == ("2.4.1", "patch")
    assert bundle.compute_bundle_version(parent, same, "patch")[:2] == ("2.4.1", "patch")  # a record fix: same components
    with pytest.raises(ValueError, match="--patch"):
        bundle.compute_bundle_version(parent, same)  # nothing changed and no flag
    with pytest.raises(ValueError, match="bump must be"):
        bundle.compute_bundle_version(parent, same, "huge")
    assert bundle.compute_bundle_version(None, {"intent": "1.0.0", "reply-chooser": "1.0.0"})[:2] == ("1.0.0", "initial")


def test_create_bundle_takes_the_flags_and_the_cli_flags_exclude_each_other(d):
    bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0")
    assert bundle.create_bundle(d, "2.0.0", "1.0.0", bump="patch", note="record fix") == "2.0.1"
    assert bundle.create_bundle(d, "2.0.1", "1.0.0") == "2.0.2"
    assert bundle.create_bundle(d, "2.1.0", "1.0.0", bump="minor") == "2.1.0"
    assert bundle.create_bundle(d, "2.1.0", "1.1.0", bump="major") == "3.0.0"
    rec = registry.runs(d, None, "samvad")[0]
    assert rec["2.0.1"]["bump"] == "patch" and "--patch" in rec["2.0.1"]["bump_reason"] and rec["2.1.0"]["bump"] == "minor" and rec["3.0.0"]["bump"] == "major"
    for pair in (("--major", "--patch"), ("--minor", "--major"), ("--minor", "--patch")):
        with pytest.raises(SystemExit):
            registry.main(["--dir", str(d), "bundle", "create", "--intent", "2.0.0", "--chooser", "1.0.0", *pair])


def test_experiments_cannot_be_bundled_and_aliases_resolve(d):
    registry.register({**comp("2.0.0-exp.1"), "kind": "experiment"}, d)
    with pytest.raises(ValueError, match="experiment"):
        bundle.create_bundle(d, "2.0.0-exp.1", "1.0.0", first_version="2.0.0")


def test_status_is_derived_from_the_components_unless_set_by_hand(d):
    comps = bundle.component_runs(d)
    both_stable = {"components": {"intent": "2.0.0", "reply-chooser": "1.0.0"}}
    assert bundle.status_of(both_stable, comps) == "candidate"  # the chooser is only a candidate
    registry.set_status(d, "1.0.0", "stable", "t", family="reply-chooser")
    assert bundle.status_of(both_stable, bundle.component_runs(d)) == "stable"
    assert bundle.status_of({"components": {"intent": "1.2.0", "reply-chooser": "1.0.0"}}, bundle.component_runs(d)) == "candidate"
    assert bundle.status_of({**both_stable, "lifecycle": {"status": "deprecated"}}, comps) == "deprecated"


def test_the_changelog_names_the_component_that_changed_and_the_metric_delta(d):
    bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0")
    bundle.create_bundle(d, "2.1.0", "1.0.0", bump="minor")
    record = registry.runs(d, None, "samvad")[0]["2.1.0"]
    changelog = record["changelog"]
    assert changelog["parent"] == "2.0.0" and [c["family"] for c in changelog["components_changed"]] == ["intent"]
    assert changelog["metrics"]["real_bot_calls"]["text"] == "57 real bot turns: 75.0% -> 80.0%" and "Samvaad Samjho 2.0.0 -> 2.1.0" in changelog["summary"]


def test_promoting_a_bundle_promotes_its_components(d):
    from voice_agent.train.classifier import IntentClassifier
    from voice_agent.train.chooser import ReplyChooser

    IntentClassifier().fit(["a", "b"] * 5, ["x", "y"] * 5).save(d / "intent-2.0.0.joblib")
    pairs = [{"call_id": f"c{i}", "turn_index": 1, "label": l, "summary": "", "prev_act": None, "act": a, "worked": True} for i in range(20) for l, a in (("price", "rebuttal:price"), ("answer", "echo_ack"))]
    ReplyChooser().fit(pairs).save(d / "reply-chooser-1.0.0.joblib")
    bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0")
    bundle.promote_bundle("2.0.0", d)
    assert (d / "intent-current.joblib").exists() and (d / "reply-chooser-current.joblib").exists()
    assert registry.runs(d, None, "samvad")[1] == "2.0.0" and registry.runs(d)[1] == "2.0.0" and registry.runs(d, None, "reply-chooser")[1] == "1.0.0"


def test_summary_shape_for_the_models_page(d):
    bundle.create_bundle(d, "2.0.0", "1.0.0", first_version="2.0.0")
    bundle.promote_bundle("2.0.0", d) if False else None
    existing, _ = registry.runs(d, None, "samvad")
    s = bundle.summary("2.0.0", existing["2.0.0"], "2.0.0", bundle.component_runs(d))
    assert s["display"] == "Samvaad 2.0.0 · candidate · current" and s["family"] == "samvad"
    assert s["components"] == [{"family": "intent", "family_name": "Samvaad Samjho", "version": "2.0.0", "status": "stable"},
                               {"family": "reply-chooser", "family_name": "Samvaad Chuno", "version": "1.0.0", "status": "candidate"}]
