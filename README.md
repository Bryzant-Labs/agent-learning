# Agent Self-Improvement Framework

Universal learning layer for AI agents. Tracks decisions, measures outcomes, discovers patterns, and auto-generates behavior rules.

## How It Works

```
DECIDE → LOG → EVALUATE → LEARN → MODIFY
```

1. Agent logs every decision with context
2. Outcomes are recorded (success/failure, score, metrics)
3. Periodic analysis discovers patterns (failure rates, error clusters, context correlations)
4. Rules auto-generated (avoid, context_guard, error_prevention)
5. Before next action: rules checked for warnings/blocks

## Quick Start

```python
from src.learner import AgentLearner

# Local (SQLite)
learner = AgentLearner("my-agent", db_path="learning.db")

# Server (PostgreSQL)
learner = AgentLearner("my-agent", db_url="postgresql://user:pass@host/db")

# Log a decision
decision_id = learner.decide("deploy_task", {"gpu": "RTX 4090"}, "Best GPU available")

# Record outcome
learner.record_outcome(decision_id, success=True, score=0.9, 
    metrics={"duration_s": 3600}, cost=0.30)

# Analyze and learn (run periodically)
new_rules = learner.analyze_and_learn(lookback_hours=24)

# Check rules before acting
advice = learner.should_proceed("deploy_task", {"gpu": "RTX 2080 Ti"})
if advice["warnings"]:
    print(advice["warnings"])

# Export learnings as markdown
print(learner.export_learnings())
```

## Database Setup

**Local**: SQLite, zero setup — just pass `db_path`.

**PostgreSQL**: Run the migration:
```bash
psql -U user -d mydb -f migrations/001_agent_learning_tables.sql
```

## Deployed On

- GPU Fleet Manager (local, SQLite)
- SMA Research Platform (moltbot, PostgreSQL)
- IDH1 Research Platform (moltbot, PostgreSQL)
- Bryzant CMS (prestaging, PostgreSQL) — ready to deploy

## License

MIT
