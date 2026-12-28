import sys
from pathlib import Path

from dockumentor.parser import ComposeParser
from dockumentor.renderer import (
    DOCKUMENTOR_END_TAG,
    DOCKUMENTOR_START_TAG,
    TemplateRenderer,
)
from jinja2 import Environment, FileSystemLoader

TEMPLATES = Path(__file__).parent / "templates"


def render(compose_file: Path, output: Path) -> None:
    """Write a stack's service page from its compose file.

    Args:
        compose_file: The stack's docker-compose.yml.
        output: The Markdown page to write.
    """
    context = TemplateRenderer.build_context_dict(
        ComposeParser.parse(str(compose_file))
    )
    template = Environment(loader=FileSystemLoader(TEMPLATES)).get_template(
        "homelab.md"
    )
    output.write_text(
        f"{DOCKUMENTOR_START_TAG}\n{template.render(**context)}\n{DOCKUMENTOR_END_TAG}\n"
    )


if __name__ == "__main__":
    render(Path(sys.argv[1]), Path(sys.argv[2]))
