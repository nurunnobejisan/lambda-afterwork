# bench

No real-AWS latency numbers exist yet, so this directory contains no benchmark result numbers. `phase0_repro.py` is a local fake reproducer; its evidence lives in `../docs/evidence/phase0-local.json` and is explicitly labelled as not evidence of Lambda behaviour.

An authorized AWS run would add p50/p95 extension overhead and `PostRuntimeExtensionsDuration` here, with exact versions and invocation counts.
