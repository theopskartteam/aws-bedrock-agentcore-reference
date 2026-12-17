"""Every link and image in the README and the guides must point at a file that exists."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_relative_links_and_images_exist():
    bad = []
    for md in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]:
        text = re.sub(r"```.*?```", "", md.read_text(), flags=re.S)  # code samples are not links
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            path = (md.parent / target.split("#")[0]).resolve()
            if not path.exists():
                bad.append(f"{md.name}: {target}")
    assert not bad, "broken links:\n" + "\n".join(bad)


def test_every_guide_is_listed_in_the_readme():
    readme = (ROOT / "README.md").read_text()
    for guide in sorted((ROOT / "docs").glob("[0-9][0-9]-*.md")):
        assert f"docs/{guide.name}" in readme, f"README does not link {guide.name}"
