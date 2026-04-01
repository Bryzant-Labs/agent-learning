-- Agent Self-Improvement Framework — PostgreSQL Migration
-- Run on: SMA Platform (moltbot:5432/sma_platform) + Bryzant CMS (prestaging:5432)

-- Decisions: every action an agent takes
CREATE TABLE IF NOT EXISTS agent_decisions (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    action TEXT NOT NULL,
    context JSONB DEFAULT '{}',
    rationale TEXT DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_decisions_agent ON agent_decisions(agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_decisions_action ON agent_decisions(action);
CREATE INDEX IF NOT EXISTS idx_agent_decisions_created ON agent_decisions(created_at);

-- Outcomes: what happened after each decision
CREATE TABLE IF NOT EXISTS agent_outcomes (
    id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL REFERENCES agent_decisions(id),
    agent_id TEXT NOT NULL,
    success BOOLEAN NOT NULL,
    score REAL DEFAULT 0.0,
    metrics JSONB DEFAULT '{}',
    error_message TEXT DEFAULT '',
    duration_s REAL DEFAULT 0.0,
    cost REAL DEFAULT 0.0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_outcomes_agent ON agent_outcomes(agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_outcomes_decision ON agent_outcomes(decision_id);
CREATE INDEX IF NOT EXISTS idx_agent_outcomes_success ON agent_outcomes(success);

-- Patterns: discovered correlations
CREATE TABLE IF NOT EXISTS agent_patterns (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    pattern_type TEXT NOT NULL,
    description TEXT NOT NULL,
    evidence JSONB DEFAULT '{}',
    confidence REAL DEFAULT 0.0,
    occurrences INTEGER DEFAULT 1,
    first_seen TIMESTAMPTZ DEFAULT NOW(),
    last_seen TIMESTAMPTZ DEFAULT NOW(),
    active BOOLEAN DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS idx_agent_patterns_agent ON agent_patterns(agent_id, active);

-- Rules: auto-generated behavior modifications
CREATE TABLE IF NOT EXISTS agent_rules (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    rule_type TEXT NOT NULL,
    condition TEXT NOT NULL,
    action TEXT NOT NULL,
    source_pattern_id TEXT DEFAULT '',
    confidence REAL DEFAULT 0.0,
    applied_count INTEGER DEFAULT 0,
    success_rate REAL DEFAULT 0.0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    active BOOLEAN DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS idx_agent_rules_agent ON agent_rules(agent_id, active);

-- Views for quick analytics
CREATE OR REPLACE VIEW agent_dashboard AS
SELECT
    agent_id,
    COUNT(DISTINCT d.id) as total_decisions,
    COUNT(DISTINCT o.id) as total_outcomes,
    ROUND(AVG(CASE WHEN o.success THEN 1 ELSE 0 END) * 100, 1) as success_rate,
    ROUND(AVG(o.score)::numeric, 3) as avg_score,
    ROUND(SUM(o.cost)::numeric, 2) as total_cost,
    COUNT(DISTINCT r.id) FILTER (WHERE r.active) as active_rules,
    COUNT(DISTINCT p.id) FILTER (WHERE p.active) as active_patterns,
    MAX(d.created_at) as last_decision
FROM agent_decisions d
LEFT JOIN agent_outcomes o ON o.decision_id = d.id
LEFT JOIN agent_rules r ON r.agent_id = d.agent_id
LEFT JOIN agent_patterns p ON p.agent_id = d.agent_id
GROUP BY agent_id;
