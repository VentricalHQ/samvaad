import pytest

from voice_agent.train import bundle, registry


class Conn:  # (only its presence matters: a shared database)
    pass


def test_outside_the_pod_nothing_in_the_shared_registry_can_become_a_release_or_current(monkeypatch, tmp_path):
    monkeypatch.delenv("TRAINER_HOST", raising=False)
    for call in (lambda: registry.promote("2.2.0", tmp_path, Conn()), lambda: registry.cut_release("2.2.0-exp.1", tmp_path, Conn()),
                 lambda: bundle.promote_bundle("2.2.0", tmp_path, Conn()), lambda: bundle.create_bundle(tmp_path, "2.2.0", "1.1.0", Conn())):
        with pytest.raises(SystemExit, match="only the pod"):
            call()


def test_saving_a_release_outside_the_pod_is_refused_but_an_experiment_is_not(monkeypatch, tmp_path):
    monkeypatch.delenv("TRAINER_HOST", raising=False)
    with pytest.raises(SystemExit, match="register a release"):
        registry.save_version(object(), {}, tmp_path, Conn())
    registry.require_pod(None, "x")  # no database: a private file registry, free to use


def test_the_pod_may(monkeypatch):
    monkeypatch.setenv("TRAINER_HOST", "pod")
    registry.require_pod(Conn(), "make a model current")


def test_the_image_is_the_pod_and_says_so():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "Dockerfile").read_text()
    assert "TRAINER_HOST=pod" in text
    deps = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text()
    assert all(d in deps for d in ("scikit-learn", "numpy", "joblib", "psycopg"))  # what training needs is in the base dependencies
