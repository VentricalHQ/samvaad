from voice_agent.textsim import load_lines


def test_load_lines_honours_content_dir(monkeypatch, tmp_path):
    (tmp_path / "lead_qualification.yaml").write_text(
        "lines:\n  - id: only_here\n    tone: warm\n    text: {normal: [\"hello\"]}\n", encoding="utf-8")
    monkeypatch.setenv("CONTENT_DIR", str(tmp_path))
    assert load_lines().line("only_here").text == "hello"
