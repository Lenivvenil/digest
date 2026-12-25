"""Parse the existing command-line interface without starting application work."""
from __future__ import annotations

import argparse


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Daily News Digest — Radar + Irritator v2"
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config.yaml (default: config.yaml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run pipeline without sending to Telegram or writing files",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate config, check env vars, and probe feed URLs, then exit",
    )
    parser.add_argument(
        "--radar-only",
        action="store_true",
        help="Run only the radar pipeline (skip irritator)",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Suggest RSS sources by rotating configured exploration areas, then exit",
    )
    parser.add_argument("--discovery-phase", choices=("all", "prepare", "send"), default="all",
                        help="Discovery preparation and externally persisted send phases (default: local-only all)")
    parser.add_argument("--discovery-pending-sha", help="SHA256 of remotely persisted pending proposals")
    parser.add_argument("--discovery-delivery-sha", help="SHA256 of remotely persisted discovery delivery metadata")
    parser.add_argument("--discovery-native-prefill",
                        help="Select native-only discovery; absent/invalid input never uses APIs")
    parser.add_argument("--discovery-native-sha", help="Trusted exact native prefill SHA256")
    parser.add_argument("--discovery-native-owner", help="Trusted native controller identity")
    parser.add_argument("--discovery-native-reservation-sha",
                        help="SHA256 of the same-run native slot reservation persisted before prepare")
    parser.add_argument(
        "--feedback-precollected", action="store_true",
        help="Managed runtime owns feedback collection/persistence; do not poll again in this process",
    )
    parser.add_argument("--reserve-issue", action="store_true",
                        help="Reserve one compact issue locally; managed runtime must commit/push before publication")
    parser.add_argument("--issue-reservation-sha",
                        help="SHA256 of the externally persisted compact issue reservation")
    parser.add_argument("--prepare-edition", action="store_true",
                        help="Prepare and freeze an edition without claiming or sending it")
    parser.add_argument("--edition-date", help="Intended UTC publication date YYYY-MM-DD (prepare or native export)")
    parser.add_argument("--edition-phase", choices=("inspect", "claim", "send", "held-report", "resolve"),
                        help="Inspect, deliver, report or resolve an already prepared immutable edition")
    parser.add_argument("--ready-sha", help="SHA256 of the remotely persisted ready edition")
    parser.add_argument("--claim-sha", help="SHA256 of the remotely persisted delivery claim")
    parser.add_argument("--outcome", choices=("delivered", "not_delivered", "partial"),
                        help="Operator-attested chat outcome of a held edition (resolve only)")
    parser.add_argument("--delivered-chunks", type=int,
                        help="Number of leading chunks visible in the chat (resolve --outcome partial only)")
    parser.add_argument("--note", help="Operator evidence note recorded with the resolution (resolve only)")
    parser.add_argument("--native-phase", choices=("export", "project", "import", "release"),
                        help="Model-free native editorial handoff; never claims or sends")
    parser.add_argument("--native-response", help="Exact native writer response JSON path (project only)")
    parser.add_argument("--native-review", help="Exact independent source review JSON path (project only)")
    parser.add_argument("--native-packet-sha", help="Retained source packet SHA256 (project or release)")
    parser.add_argument("--native-acceptance", help="Exact final composition acceptance JSON path (import only)")
    parser.add_argument("--native-projection-sha", help="Retained composition SHA256 (import only)")
    return parser.parse_args(argv)
