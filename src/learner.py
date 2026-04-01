"""
Agent Self-Improvement Framework
================================
Universal learning layer for AI agents. Tracks decisions, measures outcomes,
identifies patterns, and auto-generates improvement rules.

Works with SQLite (local) or PostgreSQL (platform servers).

Usage:
    from learner import AgentLearner

    learner = AgentLearner("gpu-fleet-manager", db_url="sqlite:///learning.db")

    # Log a decision
    decision_id = learner.decide(
        action="deploy_md_simulation",
        context={"target": "ROCK2", "gpu": "RTX 4090", "atoms": 385000},
        rationale="Highest priority task, GPU has CUDA compiled"
    )

    # Record outcome
    learner.record_outcome(decision_id, success=True, score=1.0,
        metrics={"duration_s": 7200, "ns_per_day": 182, "gpu_util": 98})

    # Learn from history (run periodically)
    rules = learner.analyze_and_learn()

    # Get current rules for this agent
    rules = learner.get_rules()
"""
import json
import time
import hashlib
import sqlite3
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from pathlib import Path
from abc import ABC, abstractmethod


class DBBackend(ABC):
    """Abstract database backend."""
    @abstractmethod
    def execute(self, sql: str, params: tuple = ()) -> list: ...
    @abstractmethod
    def executemany(self, sql: str, params_list: list) -> None: ...
    @abstractmethod
    def commit(self) -> None: ...


class SQLiteBackend(DBBackend):
    """Local SQLite backend for Claude Code agents."""
    def __init__(self, db_path: str):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")

    def execute(self, sql: str, params: tuple = ()) -> list:
        # SQLite uses ? placeholders, convert from %s
        sql = sql.replace("%s", "?")
        cursor = self.conn.execute(sql, params)
        if sql.strip().upper().startswith(("SELECT", "WITH")):
            return [dict(row) for row in cursor.fetchall()]
        return []

    def executemany(self, sql: str, params_list: list) -> None:
        sql = sql.replace("%s", "?")
        self.conn.executemany(sql, params_list)

    def commit(self) -> None:
        self.conn.commit()


class PostgresBackend(DBBackend):
    """PostgreSQL backend for platform servers (SMA, CMS)."""
    def __init__(self, db_url: str):
        try:
            import asyncpg
            # For sync usage, use psycopg2
            raise ImportError("Use psycopg2 for sync")
        except ImportError:
            import psycopg2
            import psycopg2.extras
            # Parse db_url: postgresql://user:pass@host:port/dbname
            self.conn = psycopg2.connect(db_url)
            self.conn.autocommit = False
            self._dict_cursor = True

    def execute(self, sql: str, params: tuple = ()) -> list:
        import psycopg2.extras
        cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(sql, params)
        if sql.strip().upper().startswith(("SELECT", "WITH")):
            return [dict(row) for row in cursor.fetchall()]
        return []

    def executemany(self, sql: str, params_list: list) -> None:
        import psycopg2.extras
        cursor = self.conn.cursor()
        cursor.executemany(sql, params_list)

    def commit(self) -> None:
        self.conn.commit()


class AgentLearner:
    """
    Universal self-improvement engine for any AI agent.

    Tracks: decisions → outcomes → patterns → rules
    """

    def __init__(self, agent_id: str, db_url: str = None, db_path: str = None):
        """
        Initialize learner for an agent.

        Args:
            agent_id: Unique agent identifier (e.g. "gpu-fleet-manager", "claim-extractor")
            db_url: PostgreSQL connection string (for platform agents)
            db_path: SQLite file path (for local agents)
        """
        self.agent_id = agent_id
        self.created_at = datetime.now()

        if db_url and db_url.startswith("postgresql"):
            self.db = PostgresBackend(db_url)
            self.placeholder = "%s"
        else:
            path = db_path or str(Path.home() / "agent-learning" / "learning.db")
            self.db = SQLiteBackend(path)
            self.placeholder = "?"

        self._init_schema()

    def _init_schema(self):
        """Create tables if they don't exist."""
        # Decisions table — every action an agent takes
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS decisions (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                action TEXT NOT NULL,
                context TEXT DEFAULT '{}',
                rationale TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Outcomes table — what happened after the decision
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS outcomes (
                id TEXT PRIMARY KEY,
                decision_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                success INTEGER NOT NULL,
                score REAL DEFAULT 0.0,
                metrics TEXT DEFAULT '{}',
                error_message TEXT DEFAULT '',
                duration_s REAL DEFAULT 0.0,
                cost REAL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Patterns table — discovered correlations
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS patterns (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                pattern_type TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence TEXT DEFAULT '{}',
                confidence REAL DEFAULT 0.0,
                occurrences INTEGER DEFAULT 1,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                active INTEGER DEFAULT 1
            )
        """)

        # Rules table — auto-generated behavior modifications
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS rules (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                rule_type TEXT NOT NULL,
                condition TEXT NOT NULL,
                action TEXT NOT NULL,
                source_pattern_id TEXT DEFAULT '',
                confidence REAL DEFAULT 0.0,
                applied_count INTEGER DEFAULT 0,
                success_rate REAL DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                active INTEGER DEFAULT 1
            )
        """)

        # Indexes
        for idx_sql in [
            "CREATE INDEX IF NOT EXISTS idx_decisions_agent ON decisions(agent_id)",
            "CREATE INDEX IF NOT EXISTS idx_decisions_action ON decisions(action)",
            "CREATE INDEX IF NOT EXISTS idx_outcomes_agent ON outcomes(agent_id)",
            "CREATE INDEX IF NOT EXISTS idx_outcomes_success ON outcomes(success)",
            "CREATE INDEX IF NOT EXISTS idx_patterns_agent ON patterns(agent_id)",
            "CREATE INDEX IF NOT EXISTS idx_rules_agent ON rules(agent_id, active)",
        ]:
            self.db.execute(idx_sql)

        self.db.commit()

    def _gen_id(self, prefix: str = "") -> str:
        """Generate unique ID."""
        ts = str(time.time()).encode()
        return f"{prefix}{hashlib.md5(ts + self.agent_id.encode()).hexdigest()[:12]}"

    # =========================================================
    # DECIDE — Log every decision
    # =========================================================

    def decide(self, action: str, context: Dict = None, rationale: str = "") -> str:
        """
        Log a decision the agent is about to make.

        Args:
            action: What the agent decided to do (e.g. "deploy_md_simulation")
            context: Relevant context (e.g. {"target": "ROCK2", "gpu": "RTX 4090"})
            rationale: Why this decision was made

        Returns:
            decision_id: Use this to record the outcome later
        """
        decision_id = self._gen_id("d_")
        self.db.execute(
            "INSERT INTO decisions (id, agent_id, action, context, rationale) VALUES (%s, %s, %s, %s, %s)",
            (decision_id, self.agent_id, action, json.dumps(context or {}), rationale)
        )
        self.db.commit()
        return decision_id

    # =========================================================
    # RECORD — Measure what happened
    # =========================================================

    def record_outcome(self, decision_id: str, success: bool, score: float = 0.0,
                       metrics: Dict = None, error_message: str = "",
                       duration_s: float = 0.0, cost: float = 0.0) -> str:
        """
        Record the outcome of a decision.

        Args:
            decision_id: From decide()
            success: Did it work?
            score: Quality score (0.0-1.0)
            metrics: Any measurable outcomes
            error_message: If failed, what went wrong
            duration_s: How long it took
            cost: Dollar cost if applicable
        """
        outcome_id = self._gen_id("o_")
        self.db.execute(
            """INSERT INTO outcomes (id, decision_id, agent_id, success, score, metrics,
               error_message, duration_s, cost)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (outcome_id, decision_id, self.agent_id, int(success), score,
             json.dumps(metrics or {}), error_message, duration_s, cost)
        )
        self.db.commit()
        return outcome_id

    # =========================================================
    # ANALYZE — Find patterns in history
    # =========================================================

    def analyze_and_learn(self, lookback_hours: int = 24) -> List[Dict]:
        """
        Analyze recent decisions and outcomes to discover patterns.
        Returns list of new/updated rules.

        This is the credit-assignment step from Meta-Harness.
        """
        new_rules = []

        # 1. Success/failure rate by action type
        action_stats = self.db.execute("""
            SELECT d.action,
                   COUNT(*) as total,
                   SUM(o.success) as successes,
                   AVG(o.score) as avg_score,
                   AVG(o.duration_s) as avg_duration,
                   AVG(o.cost) as avg_cost
            FROM decisions d
            JOIN outcomes o ON o.decision_id = d.id
            WHERE d.agent_id = %s
              AND d.created_at > datetime('now', %s)
            GROUP BY d.action
            HAVING COUNT(*) >= 3
        """, (self.agent_id, f'-{lookback_hours} hours'))

        for stat in action_stats:
            success_rate = stat['successes'] / stat['total'] if stat['total'] > 0 else 0

            # Pattern: consistently failing action
            if success_rate < 0.3 and stat['total'] >= 5:
                pattern = self._record_pattern(
                    "high_failure_rate",
                    f"Action '{stat['action']}' fails {(1-success_rate)*100:.0f}% of the time",
                    {"action": stat['action'], "success_rate": success_rate,
                     "total": stat['total'], "avg_score": stat['avg_score']},
                    confidence=min(0.9, stat['total'] / 20)
                )
                rule = self._create_rule(
                    pattern_id=pattern,
                    rule_type="avoid",
                    condition=f"action == '{stat['action']}'",
                    action=f"WARN: {stat['action']} has {(1-success_rate)*100:.0f}% failure rate. Consider alternative approach.",
                    confidence=min(0.9, stat['total'] / 20)
                )
                if rule:
                    new_rules.append(rule)

            # Pattern: consistently succeeding action
            if success_rate > 0.9 and stat['total'] >= 5:
                self._record_pattern(
                    "reliable_action",
                    f"Action '{stat['action']}' succeeds {success_rate*100:.0f}% of the time",
                    {"action": stat['action'], "success_rate": success_rate},
                    confidence=min(0.95, stat['total'] / 15)
                )

        # 2. Context-dependent patterns (e.g. "RTX 4090 + source_compile = always works")
        context_patterns = self.db.execute("""
            SELECT d.action, d.context, o.success, o.score, o.error_message
            FROM decisions d
            JOIN outcomes o ON o.decision_id = d.id
            WHERE d.agent_id = %s
              AND d.created_at > datetime('now', %s)
            ORDER BY d.created_at DESC
            LIMIT 100
        """, (self.agent_id, f'-{lookback_hours * 3} hours'))

        # Group by context keys and find correlations
        context_success = {}
        for row in context_patterns:
            try:
                ctx = json.loads(row['context'])
            except (json.JSONDecodeError, TypeError):
                continue
            for key, value in ctx.items():
                k = f"{key}={value}"
                if k not in context_success:
                    context_success[k] = {"success": 0, "fail": 0, "errors": []}
                if row['success']:
                    context_success[k]["success"] += 1
                else:
                    context_success[k]["fail"] += 1
                    if row.get('error_message'):
                        context_success[k]["errors"].append(row['error_message'][:100])

        for ctx_key, stats in context_success.items():
            total = stats["success"] + stats["fail"]
            if total < 3:
                continue

            fail_rate = stats["fail"] / total
            if fail_rate > 0.7:
                common_error = max(set(stats["errors"]), key=stats["errors"].count) if stats["errors"] else "unknown"
                pattern = self._record_pattern(
                    "context_failure",
                    f"When {ctx_key}: {fail_rate*100:.0f}% failure rate. Common error: {common_error}",
                    {"context_key": ctx_key, "fail_rate": fail_rate, "common_error": common_error},
                    confidence=min(0.85, total / 10)
                )
                rule = self._create_rule(
                    pattern_id=pattern,
                    rule_type="context_guard",
                    condition=ctx_key,
                    action=f"BEFORE: Check for '{common_error}' condition when {ctx_key}",
                    confidence=min(0.85, total / 10)
                )
                if rule:
                    new_rules.append(rule)

        # 3. Error clustering — find repeated error types
        error_clusters = self.db.execute("""
            SELECT o.error_message, COUNT(*) as count
            FROM outcomes o
            WHERE o.agent_id = %s
              AND o.success = 0
              AND o.error_message != ''
              AND o.created_at > datetime('now', %s)
            GROUP BY o.error_message
            HAVING COUNT(*) >= 2
            ORDER BY count DESC
            LIMIT 10
        """, (self.agent_id, f'-{lookback_hours * 3} hours'))

        for cluster in error_clusters:
            pattern = self._record_pattern(
                "recurring_error",
                f"Error occurred {cluster['count']}x: {cluster['error_message'][:150]}",
                {"error": cluster['error_message'], "count": cluster['count']},
                confidence=min(0.9, cluster['count'] / 5)
            )
            rule = self._create_rule(
                pattern_id=pattern,
                rule_type="error_prevention",
                condition=f"error_pattern: {cluster['error_message'][:80]}",
                action=f"PREVENT: This error has occurred {cluster['count']}x. Add pre-check before this action.",
                confidence=min(0.9, cluster['count'] / 5)
            )
            if rule:
                new_rules.append(rule)

        self.db.commit()
        return new_rules

    def _record_pattern(self, pattern_type: str, description: str,
                        evidence: Dict, confidence: float) -> str:
        """Record or update a discovered pattern."""
        # Check if similar pattern exists
        existing = self.db.execute(
            "SELECT id, occurrences FROM patterns WHERE agent_id = %s AND pattern_type = %s AND description = %s",
            (self.agent_id, pattern_type, description)
        )

        if existing:
            pid = existing[0]['id']
            self.db.execute(
                "UPDATE patterns SET occurrences = occurrences + 1, last_seen = CURRENT_TIMESTAMP, confidence = %s, evidence = %s WHERE id = %s",
                (confidence, json.dumps(evidence), pid)
            )
            return pid
        else:
            pid = self._gen_id("p_")
            self.db.execute(
                """INSERT INTO patterns (id, agent_id, pattern_type, description, evidence, confidence)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (pid, self.agent_id, pattern_type, description, json.dumps(evidence), confidence)
            )
            return pid

    def _create_rule(self, pattern_id: str, rule_type: str,
                     condition: str, action: str, confidence: float) -> Optional[Dict]:
        """Create a new rule from a pattern, or update existing."""
        existing = self.db.execute(
            "SELECT id FROM rules WHERE agent_id = %s AND condition = %s AND active = 1",
            (self.agent_id, condition)
        )

        if existing:
            self.db.execute(
                "UPDATE rules SET confidence = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                (confidence, existing[0]['id'])
            )
            return None  # Updated, not new

        rule_id = self._gen_id("r_")
        self.db.execute(
            """INSERT INTO rules (id, agent_id, rule_type, condition, action, source_pattern_id, confidence)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (rule_id, self.agent_id, rule_type, condition, action, pattern_id, confidence)
        )

        rule = {
            "id": rule_id, "type": rule_type, "condition": condition,
            "action": action, "confidence": confidence
        }
        return rule

    # =========================================================
    # QUERY — Get current rules and stats
    # =========================================================

    def get_rules(self, min_confidence: float = 0.5) -> List[Dict]:
        """Get all active rules for this agent."""
        return self.db.execute(
            "SELECT * FROM rules WHERE agent_id = %s AND active = 1 AND confidence >= %s ORDER BY confidence DESC",
            (self.agent_id, min_confidence)
        )

    def get_stats(self) -> Dict:
        """Get summary statistics for this agent."""
        total = self.db.execute(
            "SELECT COUNT(*) as c FROM decisions WHERE agent_id = %s", (self.agent_id,)
        )
        outcomes = self.db.execute(
            "SELECT COUNT(*) as total, SUM(success) as successes, AVG(score) as avg_score, SUM(cost) as total_cost FROM outcomes WHERE agent_id = %s",
            (self.agent_id,)
        )
        rules = self.db.execute(
            "SELECT COUNT(*) as c FROM rules WHERE agent_id = %s AND active = 1", (self.agent_id,)
        )
        patterns = self.db.execute(
            "SELECT COUNT(*) as c FROM patterns WHERE agent_id = %s AND active = 1", (self.agent_id,)
        )

        o = outcomes[0] if outcomes else {}
        return {
            "agent_id": self.agent_id,
            "total_decisions": total[0]['c'] if total else 0,
            "total_outcomes": o.get('total', 0),
            "success_rate": (o.get('successes', 0) / o['total'] * 100) if o.get('total') else 0,
            "avg_score": o.get('avg_score', 0),
            "total_cost": o.get('total_cost', 0),
            "active_rules": rules[0]['c'] if rules else 0,
            "active_patterns": patterns[0]['c'] if patterns else 0,
        }

    def should_proceed(self, action: str, context: Dict = None) -> Dict:
        """
        Check rules before making a decision. Returns advice.

        Usage:
            advice = learner.should_proceed("deploy_md", {"gpu": "RTX 2080 Ti"})
            if advice["warnings"]:
                # Handle warnings
            if advice["blocked"]:
                # Don't proceed
        """
        rules = self.get_rules()
        warnings = []
        blocked = False
        suggestions = []

        for rule in rules:
            # Check if rule condition matches
            condition = rule['condition']
            matches = False

            # Simple matching: check if action matches
            if f"action == '{action}'" in condition:
                matches = True
            # Context matching
            if context:
                for key, value in context.items():
                    if f"{key}={value}" in condition:
                        matches = True

            if matches:
                if rule['rule_type'] == 'avoid' and rule['confidence'] > 0.7:
                    blocked = True
                    warnings.append(f"BLOCKED ({rule['confidence']:.0%}): {rule['action']}")
                elif rule['rule_type'] in ('context_guard', 'error_prevention'):
                    warnings.append(f"WARNING ({rule['confidence']:.0%}): {rule['action']}")
                else:
                    suggestions.append(rule['action'])

        return {
            "proceed": not blocked,
            "blocked": blocked,
            "warnings": warnings,
            "suggestions": suggestions,
            "rules_checked": len(rules)
        }

    # =========================================================
    # EXPORT — Generate human-readable learnings
    # =========================================================

    def export_learnings(self) -> str:
        """Export all learnings as markdown for agent skill files."""
        rules = self.get_rules(min_confidence=0.3)
        patterns = self.db.execute(
            "SELECT * FROM patterns WHERE agent_id = %s AND active = 1 ORDER BY confidence DESC",
            (self.agent_id,)
        )
        stats = self.get_stats()

        md = f"# Self-Improvement Learnings: {self.agent_id}\n\n"
        md += f"**Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        md += f"**Decisions tracked**: {stats['total_decisions']}\n"
        md += f"**Success rate**: {stats['success_rate']:.1f}%\n"
        md += f"**Active rules**: {stats['active_rules']}\n\n"

        if rules:
            md += "## Active Rules\n\n"
            for r in rules:
                md += f"- **[{r['rule_type']}]** ({r['confidence']:.0%}) When `{r['condition']}`: {r['action']}\n"
            md += "\n"

        if patterns:
            md += "## Discovered Patterns\n\n"
            for p in patterns:
                md += f"- **{p['pattern_type']}** ({p['confidence']:.0%}, seen {p['occurrences']}x): {p['description']}\n"

        return md
