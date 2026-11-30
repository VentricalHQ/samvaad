"""The SOP script as the flow tests were written against it (roof before property and NOC): "v9/..." resolves to tests/fixtures/sop_roof_first, every other folder to
the live content. The live SOP script's gate order is the product's to change; these tests pin the call-ending and slot behaviour, not the order."""
from pathlib import Path

from voice_agent.lines import content_file as live_content_file

FROZEN = Path(__file__).parent / "fixtures" / "sop_roof_first"


def content_file(rel: str) -> Path:
    folder, _, name = rel.partition("/")
    if folder == "live_sop":  # the live SOP script, whatever order it asks in
        return live_content_file(f"v9/{name}")
    return FROZEN / name if folder == "v9" else live_content_file(rel)
