"""Capture the reference manual at the default 80 columns, not a runtime dependency.

From blood/ in the dev shell:
PYTHONPATH="$PODIO_REFERENCE" "$PODIO_JUDGE_PYTHON" judge/help_pages.py > src/help.blood
"""

import argparse
import os

from podio.cli import build_parser


def pages(parser):
    name = parser.prog.split()[-1]
    yield name, parser.format_help()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from pages(sub)


if __name__ == "__main__":
    os.environ["COLUMNS"] = "80"
    print("namespace podio.cli\n")
    print("// Reference help at 80 columns, captured by judge/help_pages.py.")
    print("pub fn help(command: str) -> str {\n    match command {")
    manual = dict(pages(build_parser()))
    for cmd in manual:
        print(f'        "{cmd}" => HELP_{cmd.upper()},')
    print('        _ => {\n            assert false;\n            return ""\n        }\n    }\n}\n')
    for cmd, text in manual.items():
        assert '"#' not in text
        print(f'priv const HELP_{cmd.upper()}: str = r#"{text}"#')
