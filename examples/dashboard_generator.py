"""Convert the anonymized Lovelace YAML example to JSON (requires PyYAML)."""
import argparse
import json
from pathlib import Path

import yaml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path,
                        default=Path(__file__).with_name("ai-parking-dashboard.yaml"))
    args = parser.parse_args()
    dashboard = yaml.safe_load(args.source.read_text(encoding="utf-8"))
    print(json.dumps(dashboard, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
