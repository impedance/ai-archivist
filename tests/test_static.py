"""Static asset guard: inline UI script must parse (node --check)."""
import os
import shutil
import subprocess

import pytest

HTML = os.path.join(os.path.dirname(__file__), "..", "backend", "app", "static", "index.html")


def test_inline_script_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    html = open(HTML, encoding="utf-8").read()
    js = html.split("<script>")[1].split("</script>")[0]
    with open("/tmp/aiarch_check.js", "w", encoding="utf-8") as f:
        f.write(js)
    r = subprocess.run([node, "--check", "/tmp/aiarch_check.js"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
