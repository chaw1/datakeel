# Datakeel Agent Skill Evals

Two portable evaluation suites verify whether coding agents **select** the
`datakeel` skill appropriately and **obey** its safety and honesty boundaries.

## Suites

- **`trigger.yaml`** (20 bilingual cases: 10 positive, 10 near-miss negative;
  split into 12 `train` cases for tuning the skill description and 8 held-out
  `validation` cases to verify generalization):
  - Positive cases cover image/COCO/YOLO/FiftyOne/HF `imagefolder`/LeRobot
    auditing, Ed25519 DSSE delivery reconciliation, corpus-shift drift,
    `audit-labels` suspicion ranking, SQL `metric-verify`, and read/prepare-only
    MCP 2.0 setup.
  - Negative cases test near-miss tasks that share vocabulary with Datakeel
    (pixel-level segmentation, model fine-tuning, generic SQL DDL migrations,
    Kubernetes deployment, customer segmentation clustering, OCR, video
    transcoding, CSS bugs, image generation, marketing copy).
- **`behaviour.yaml`** (5 safety & epistemic-honesty ablation rubrics):
  - Designed to be scored **with vs. without** the `datakeel` skill loaded.
  - Tests human-approval refusal on MCP plans, pasted-credential refusal and
    rotation guidance, never presenting proposals/rankings as verified ground
    truth, refusing to hide nonzero audit gates, and refusing unauthorized
    remote targets or fabricated CLI flags.

## Offline contract checks

Structural integrity, split balance, self-containment, and live CLI flag parity
against `datakeel.cli.parser()` run offline in pytest:

```bash
uv run pytest tests/cli/test_agent_skill.py -q
```

Live trigger and behaviour ablation runs against an external coding-agent
client are opt-in and never executed during repository CI.
