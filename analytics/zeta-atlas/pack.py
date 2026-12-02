"""Package the browser entry point as one portable, offline HTML file."""

import argparse
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = HERE.parents[1] / "_data" / "zeta-atlas" / "Zeta-Atlas.html"


def build(output: Path) -> None:
    html = (HERE / "index.html").read_text(encoding="utf-8")
    css = (HERE / "atlas.css").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="atlas.css">', f"<style>\n{css}</style>")
    scripts = []

    def inline_script(match: re.Match[str]) -> str:
        source = (HERE / match[1]).read_text(encoding="utf-8")
        scripts.append(f"<script>\n{source}</script>")
        return ""

    html = re.sub(r'<script defer src="([\w-]+\.js)"></script>', inline_script, html)
    # Inline classic scripts execute immediately, so put them after the controls.
    html = html.replace("</body>", "\n".join(scripts) + "\n</body>")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT_OUTPUT)
    build(parser.parse_args().output)
