"""Where a rig is found by its name: an ordered search path of directories.

The rigs podio ships are for its authors. A podcast keeps its own in one
directory for all its episodes, and that directory is looked in first, so a
rig there replaces a shipped one of the same name without a copy of the rest.
"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Rigs:
    """The directories a rig is looked for in, the first that has it wins."""

    directories: tuple[Path, ...]

    def find(self, name: str) -> Path:
        """The file of the rig `name`. Raises ValueError with the rigs there are."""
        for directory in self.directories:
            path = directory / f"{name}.toml"
            if path.is_file():
                return path
        raise ValueError(f"no rig {name!r} (rigs: {', '.join(self.names())})")

    def names(self) -> list[str]:
        """Every rig that can be found, each name once, in order."""
        return sorted({
            path.stem
            for directory in self.directories
            for path in directory.glob("*.toml")
        })
