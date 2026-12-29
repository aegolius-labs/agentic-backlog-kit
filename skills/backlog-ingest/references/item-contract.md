# Item contract

Classification:

- Initiative: strategic outcome spanning epics.
- Epic: large outcome spanning features.
- Feature: cohesive user-visible capability.
- Story: user-centered, independently demonstrable slice.
- Bug: defect or regression at the Story layer.
- Task: implementation or operational work beneath a Story or Bug, or a small chore directly beneath a Feature.

Scoring inputs are integers. Impact, Effort, and Business Value range from 1 to 5; Enabler Value ranges from 0 to 5. Enabler Value measures how strongly the item unlocks other delivery, architecture, compliance, or operational work.

Maturity:

- `idea`: captured but ambiguous; acceptance criteria may be empty.
- `refined`: understood but not ready to schedule.
- `ready`: has at least one verifiable acceptance criterion and sufficient planning inputs.

Commands:

```text
python <plugin-root>/scripts/backlog.py summary
python <plugin-root>/scripts/backlog.py show ITEM_ID
python <plugin-root>/scripts/backlog.py item-add --input .agentic-backlog/cache/item.json
python <plugin-root>/scripts/backlog.py item-update ITEM_ID --input .agentic-backlog/cache/item-patch.json
python <plugin-root>/scripts/backlog.py validate
```

Optional canonical GUID:

- `guid` links an item to the aio-agentic-sdlc Intention DAG node it projects. Supply it only when that framework hands the work over; standalone use owns no Intention DAG and leaves it out.
- `framework_score` is the score that framework computed for an item it handed over; only an item with a `guid` may carry it, and while the item is open its Priority is exactly that score. Every other item in that manifest is then scored on the same scale, from Impact, Effort and dependencies alone. Never invent or edit it.
- It must be a canonical lowercase UUID exactly as `str(UUID(value))` renders it, unique across the manifest, and it needs `schema_version` 2. The kit reads version 1 manifests and writes them back as version 2.
- Never invent one. A GUID that points at no Intention DAG node is worse than none.

Optional source reference:

- `source` names the record a producer handed the item over from, such as `agentic-qa-kit:session=S;finding=F`. It is unique across the manifest, so `item-add` refuses a second item for the same record. Keep it as the producer wrote it, and never set one yourself.

A complete add payload:

```json
{"title": "Users can reset their password", "type": "Story", "parent": "FEAT-0001", "depends_on": [], "description": "A user who forgot their password can set a new one.", "acceptance_criteria": ["A reset link is emailed"], "impact": 5, "effort": 2, "business_value": 5, "enabler_value": 1, "status": "Ready", "maturity": "ready"}
```

An add payload contains every item field except `id`, which may be omitted for deterministic generation, and the optional `guid`, `source` and `framework_score`. An update payload contains only changed fields and cannot change `id`.

