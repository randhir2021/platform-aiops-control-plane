"""Create a sizing proposal from real local Prometheus and a fresh operator PDB snapshot."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from platform_aiops.finops import FinOpsError, PDBState, SizingPolicy, recommend
from platform_aiops.finops_metrics import Prometheus


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus-port", type=int, default=19090)
    parser.add_argument("--pdb", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    args = parser.parse_args()
    try:
        for path in (args.pdb, args.policy):
            if path.stat().st_size > 65536:
                raise FinOpsError("sizing_input_too_large")
        pdb = PDBState.model_validate_json(args.pdb.read_bytes())
        policy = SizingPolicy.model_validate_json(args.policy.read_bytes())
        now = int(time.time())
        result = recommend(Prometheus(args.prometheus_port).collect(now), pdb, policy, now)
        print(json.dumps(result.model_dump(mode="json"), sort_keys=True))
    except FinOpsError as error:
        parser.exit(1, json.dumps({"error": str(error)}) + "\n")
    except Exception:
        parser.exit(1, '{"error":"invalid_sizing_input"}\n')


if __name__ == "__main__":
    main()
