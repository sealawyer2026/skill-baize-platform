#!/usr/bin/env python3
"""类案监控 Watchlist 管理系统

为案源追踪系统提供类案监控功能，支持：
- 按案由监控新判例
- 法规变动追踪
- 简报自动生成

Usage:
    python3 case_watchlist.py add "合同纠纷" [--frequency daily|weekly] [--court 最高法|北京]
    python3 case_watchlist.py remove "合同纠纷"
    python3 case_watchlist.py list
    python3 case_watchlist.py run-all
    python3 case_watchlist.py run-one "合同纠纷"
    python3 case_watchlist.py briefing --since 7d
    python3 case_watchlist.py config delivery feishu
"""

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

# 数据库存储路径
DB_DIR = Path.home() / ".local" / "share" / "case-watchlist"
DB_PATH = DB_DIR / "watchlist.db"

# 简报输出目录
BRIEFING_DIR = Path.home() / "Documents" / "CaseWatchlist"


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """打开数据库连接，启用 WAL 模式"""
    path = db_path or DB_PATH
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Optional[Path] = None) -> Path:
    """初始化数据库，创建表结构"""
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    BRIEFING_DIR.mkdir(parents=True, exist_ok=True)

    conn = _connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(DEFAULT_DATA_SQL)
        conn.commit()
    finally:
        conn.close()
    return path


# ===== 数据库 Schema =====

SCHEMA_SQL = """
-- 版本控制
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT DEFAULT (datetime('now'))
);

-- 监控列表：按案由设置监控
CREATE TABLE IF NOT EXISTS watchlist (
    id INTEGER PRIMARY KEY,
    case_cause TEXT UNIQUE NOT NULL,        -- 案由（如：合同纠纷、劳动争议）
    keywords TEXT,                           -- 额外关键词（JSON数组）
    court_level TEXT,                        -- 法院级别：最高法|高院|中院|基层
    region TEXT,                             -- 地域限制
    frequency TEXT DEFAULT 'daily',          -- 监控频率：daily|weekly|monthly
    enabled INTEGER DEFAULT 1,               -- 是否启用
    last_check_at TEXT,                      -- 最后检查时间
    last_briefing_at TEXT,                   -- 最后简报时间
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

-- 监控运行记录
CREATE TABLE IF NOT EXISTS check_runs (
    id INTEGER PRIMARY KEY,
    watchlist_id INTEGER REFERENCES watchlist(id),
    check_at TEXT NOT NULL,                  -- 检查时间
    status TEXT DEFAULT 'running',           -- running|completed|failed
    error_message TEXT,                      -- 错误信息
    duration_seconds REAL,                   -- 执行时长
    cases_new INTEGER DEFAULT 0,             -- 新判例数
    cases_updated INTEGER DEFAULT 0,         -- 更新判例数
    regulations_new INTEGER DEFAULT 0,       -- 新法规数
    created_at TEXT DEFAULT (datetime('now'))
);

-- 发现条目：判例、法规等
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    run_id INTEGER REFERENCES check_runs(id),
    watchlist_id INTEGER REFERENCES watchlist(id),
    finding_type TEXT NOT NULL,              -- case|regulation|interpretation
    source TEXT NOT NULL,                    -- 来源：裁判文书网|北大法宝|法信等
    source_url TEXT,                         -- 原始链接
    case_number TEXT,                        -- 案号（判例）
    title TEXT NOT NULL,                     -- 标题
    court TEXT,                              -- 审理法院
    judgment_date TEXT,                      -- 裁判日期
    case_cause TEXT,                         -- 案由
    summary TEXT,                            -- 摘要
    full_text TEXT,                          -- 全文（可选）
    relevance_score REAL DEFAULT 0,          -- 相关度评分
    is_key_case INTEGER DEFAULT 0,           -- 是否指导性/典型案例
    is_new_regulation INTEGER DEFAULT 0,     -- 是否新法规
    first_seen TEXT DEFAULT (datetime('now')),
    last_seen TEXT DEFAULT (datetime('now')),
    sighting_count INTEGER DEFAULT 1,
    dismissed INTEGER DEFAULT 0,
    briefing_included INTEGER DEFAULT 0      -- 是否已纳入简报
);

-- 简报记录
CREATE TABLE IF NOT EXISTS briefings (
    id INTEGER PRIMARY KEY,
    briefing_date TEXT NOT NULL,             -- 简报日期
    period_start TEXT,                       -- 统计周期开始
    period_end TEXT,                         -- 统计周期结束
    total_findings INTEGER DEFAULT 0,        -- 总发现数
    key_cases_count INTEGER DEFAULT 0,       -- 重要判例数
    new_regulations_count INTEGER DEFAULT 0, -- 新法规数
    file_path TEXT,                          -- 简报文件路径
    sent_at TEXT,                            -- 发送时间
    created_at TEXT DEFAULT (datetime('now'))
);

-- 简报与发现关联
CREATE TABLE IF NOT EXISTS briefing_findings (
    briefing_id INTEGER REFERENCES briefings(id),
    finding_id INTEGER REFERENCES findings(id),
    PRIMARY KEY (briefing_id, finding_id)
);

-- 设置表
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT DEFAULT (datetime('now'))
);

-- 索引
CREATE INDEX IF NOT EXISTS idx_findings_watchlist ON findings(watchlist_id, first_seen);
CREATE INDEX IF NOT EXISTS idx_findings_type ON findings(finding_type, watchlist_id);
CREATE INDEX IF NOT EXISTS idx_findings_case_no ON findings(case_number);
CREATE INDEX IF NOT EXISTS idx_findings_date ON findings(judgment_date);
CREATE INDEX IF NOT EXISTS idx_runs_watchlist ON check_runs(watchlist_id, check_at);
CREATE INDEX IF NOT EXISTS idx_runs_date ON check_runs(check_at);

-- 全文搜索（使用外部搜索工具时可省略）
-- CREATE VIRTUAL TABLE IF NOT EXISTS findings_fts USING fts5(...)
"""

DEFAULT_DATA_SQL = """
INSERT OR IGNORE INTO schema_version (version) VALUES (1);
INSERT OR IGNORE INTO settings (key, value) VALUES ('delivery_channel', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('briefing_format', 'markdown');
INSERT OR IGNORE INTO settings (key, value) VALUES ('default_frequency', 'daily');
INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_generate_briefing', 'true');
INSERT OR IGNORE INTO settings (key, value) VALUES ('key_case_threshold', '0.8');
"""


# ===== Watchlist 管理 =====

def add_watchlist(
    case_cause: str,
    keywords: Optional[List[str]] = None,
    court_level: Optional[str] = None,
    region: Optional[str] = None,
    frequency: str = "daily",
) -> Dict[str, Any]:
    """添加监控项"""
    init_db()
    conn = _connect()
    try:
        keywords_json = json.dumps(keywords, ensure_ascii=False) if keywords else None
        conn.execute(
            """INSERT INTO watchlist (case_cause, keywords, court_level, region, frequency)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(case_cause) DO UPDATE SET
                   keywords = excluded.keywords,
                   court_level = excluded.court_level,
                   region = excluded.region,
                   frequency = excluded.frequency,
                   enabled = 1,
                   updated_at = datetime('now')""",
            (case_cause, keywords_json, court_level, region, frequency),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM watchlist WHERE case_cause = ?", (case_cause,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def remove_watchlist(case_cause: str) -> bool:
    """移除监控项"""
    init_db()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id FROM watchlist WHERE case_cause = ?", (case_cause,)
        ).fetchone()
        if not row:
            return False
        watchlist_id = row["id"]
        # 级联删除相关数据
        conn.execute("DELETE FROM findings WHERE watchlist_id = ?", (watchlist_id,))
        conn.execute("DELETE FROM check_runs WHERE watchlist_id = ?", (watchlist_id,))
        conn.execute("DELETE FROM watchlist WHERE id = ?", (watchlist_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def list_watchlist() -> List[Dict[str, Any]]:
    """列出所有监控项"""
    init_db()
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT w.*,
                      (SELECT COUNT(*) FROM findings 
                       WHERE watchlist_id = w.id AND dismissed = 0) as total_findings,
                      (SELECT COUNT(*) FROM findings 
                       WHERE watchlist_id = w.id AND first_seen >= datetime('now', '-7 days')) as new_this_week,
                      (SELECT MAX(check_at) FROM check_runs WHERE watchlist_id = w.id) as last_check
               FROM watchlist w
               ORDER BY w.updated_at DESC"""
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_watchlist(case_cause: str) -> Optional[Dict[str, Any]]:
    """获取单个监控项"""
    init_db()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM watchlist WHERE case_cause = ?", (case_cause,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def toggle_watchlist(case_cause: str, enabled: bool) -> bool:
    """启用/禁用监控项"""
    init_db()
    conn = _connect()
    try:
        cursor = conn.execute(
            "UPDATE watchlist SET enabled = ?, updated_at = datetime('now') WHERE case_cause = ?",
            (1 if enabled else 0, case_cause),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


# ===== 检查结果管理 =====

def record_run(
    watchlist_id: int,
    status: str = "running",
) -> int:
    """记录监控运行"""
    conn = _connect()
    try:
        cursor = conn.execute(
            """INSERT INTO check_runs (watchlist_id, check_at, status)
               VALUES (?, datetime('now'), ?)""",
            (watchlist_id, status),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def update_run(run_id: int, **kwargs):
    """更新运行记录"""
    conn = _connect()
    try:
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        values = list(kwargs.values()) + [run_id]
        conn.execute(f"UPDATE check_runs SET {sets} WHERE id = ?", values)
        conn.commit()
    finally:
        conn.close()


def update_last_check(watchlist_id: int):
    """更新最后检查时间"""
    conn = _connect()
    try:
        conn.execute(
            "UPDATE watchlist SET last_check_at = datetime('now') WHERE id = ?",
            (watchlist_id,),
        )
        conn.commit()
    finally:
        conn.close()


# ===== 发现条目管理 =====

def store_finding(
    run_id: int,
    watchlist_id: int,
    finding: Dict[str, Any],
) -> Dict[str, str]:
    """存储发现条目，按案号去重"""
    conn = _connect()
    result = {"action": "skipped", "id": None}
    
    try:
        # 使用案号+来源作为唯一键
        case_number = finding.get("case_number")
        source = finding.get("source", "unknown")
        
        if case_number:
            existing = conn.execute(
                "SELECT id, sighting_count FROM findings WHERE case_number = ? AND source = ?",
                (case_number, source),
            ).fetchone()
        else:
            # 无案号时使用URL
            source_url = finding.get("source_url", "")
            existing = conn.execute(
                "SELECT id, sighting_count FROM findings WHERE source_url = ?",
                (source_url,),
            ).fetchone() if source_url else None

        if existing:
            # 更新重复发现
            conn.execute(
                """UPDATE findings SET
                       last_seen = datetime('now'),
                       sighting_count = sighting_count + 1
                   WHERE id = ?""",
                (existing["id"],),
            )
            result = {"action": "updated", "id": existing["id"]}
        else:
            # 新发现
            cursor = conn.execute(
                """INSERT INTO findings
                   (run_id, watchlist_id, finding_type, source, source_url,
                    case_number, title, court, judgment_date, case_cause,
                    summary, full_text, relevance_score, is_key_case, is_new_regulation)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    watchlist_id,
                    finding.get("finding_type", "case"),
                    source,
                    finding.get("source_url", ""),
                    case_number,
                    finding.get("title", ""),
                    finding.get("court", ""),
                    finding.get("judgment_date", ""),
                    finding.get("case_cause", ""),
                    finding.get("summary", ""),
                    finding.get("full_text", ""),
                    finding.get("relevance_score", 0),
                    1 if finding.get("is_key_case") else 0,
                    1 if finding.get("is_new_regulation") else 0,
                ),
            )
            result = {"action": "new", "id": cursor.lastrowid}
        
        conn.commit()
    finally:
        conn.close()
    
    return result


def get_new_findings(
    watchlist_id: Optional[int] = None,
    since: Optional[str] = None,
    finding_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """获取新发现条目"""
    conn = _connect()
    try:
        query = """SELECT f.*, w.case_cause as watchlist_name
                   FROM findings f
                   JOIN watchlist w ON f.watchlist_id = w.id
                   WHERE f.dismissed = 0"""
        params = []
        
        if watchlist_id:
            query += " AND f.watchlist_id = ?"
            params.append(watchlist_id)
        
        if since:
            query += " AND f.first_seen >= ?"
            params.append(since)
        
        if finding_type:
            query += " AND f.finding_type = ?"
            params.append(finding_type)
        
        query += " ORDER BY f.first_seen DESC"
        
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def dismiss_finding(finding_id: int):
    """标记发现为已处理"""
    conn = _connect()
    try:
        conn.execute(
            "UPDATE findings SET dismissed = 1 WHERE id = ?",
            (finding_id,),
        )
        conn.commit()
    finally:
        conn.close()


# ===== 简报生成 =====

def generate_briefing(
    since_days: int = 7,
    watchlist_id: Optional[int] = None,
) -> Dict[str, Any]:
    """生成监控简报"""
    init_db()
    
    # 计算时间范围
    since = (datetime.now() - timedelta(days=since_days)).strftime("%Y-%m-%d")
    period_end = datetime.now().strftime("%Y-%m-%d")
    
    # 获取新发现
    findings = get_new_findings(
        watchlist_id=watchlist_id,
        since=since,
    )
    
    # 分类统计
    cases = [f for f in findings if f["finding_type"] == "case"]
    regulations = [f for f in findings if f["finding_type"] == "regulation"]
    interpretations = [f for f in findings if f["finding_type"] == "interpretation"]
    key_cases = [f for f in cases if f["is_key_case"]]
    
    # 按案由分组
    by_cause = {}
    for f in findings:
        cause = f.get("watchlist_name") or f.get("case_cause") or "其他"
        if cause not in by_cause:
            by_cause[cause] = []
        by_cause[cause].append(f)
    
    # 生成 Markdown 简报
    briefing_content = _format_briefing_markdown(
        period_start=since,
        period_end=period_end,
        cases=cases,
        regulations=regulations,
        interpretations=interpretations,
        key_cases=key_cases,
        by_cause=by_cause,
    )
    
    # 保存简报文件
    filename = f"briefing_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    file_path = BRIEFING_DIR / filename
    file_path.write_text(briefing_content, encoding="utf-8")
    
    # 记录简报
    conn = _connect()
    try:
        cursor = conn.execute(
            """INSERT INTO briefings
               (briefing_date, period_start, period_end, total_findings,
                key_cases_count, new_regulations_count, file_path)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                since,
                period_end,
                len(findings),
                len(key_cases),
                len(regulations),
                str(file_path),
            ),
        )
        briefing_id = cursor.lastrowid
        
        # 关联发现条目
        for f in findings:
            conn.execute(
                """INSERT OR IGNORE INTO briefing_findings (briefing_id, finding_id)
                   VALUES (?, ?)""",
                (briefing_id, f["id"]),
            )
            conn.execute(
                "UPDATE findings SET briefing_included = 1 WHERE id = ?",
                (f["id"],),
            )
        
        conn.commit()
    finally:
        conn.close()
    
    return {
        "briefing_id": briefing_id,
        "file_path": str(file_path),
        "period_start": since,
        "period_end": period_end,
        "total_findings": len(findings),
        "cases_count": len(cases),
        "regulations_count": len(regulations),
        "key_cases_count": len(key_cases),
        "by_cause": {k: len(v) for k, v in by_cause.items()},
    }


def _format_briefing_markdown(
    period_start: str,
    period_end: str,
    cases: List[Dict],
    regulations: List[Dict],
    interpretations: List[Dict],
    key_cases: List[Dict],
    by_cause: Dict[str, List[Dict]],
) -> str:
    """格式化简报为 Markdown"""
    lines = [
        "# 类案监控简报",
        "",
        f"> 生成时间：{datetime.now().strftime('%Y年%m月%d日 %H:%M')}",
        f"> 统计周期：{period_start} 至 {period_end}",
        "",
        "## 📊 数据概览",
        "",
        f"| 类别 | 数量 |",
        f"|------|------|",
        f"| 新增判例 | {len(cases)} |",
        f"| 新法规/政策 | {len(regulations)} |",
        f"| 司法解释 | {len(interpretations)} |",
        f"| 指导性/典型案例 | {len(key_cases)} |",
        "",
    ]
    
    # 重要判例
    if key_cases:
        lines.extend([
            "## 🔥 重要判例",
            "",
        ])
        for case in key_cases[:10]:  # 最多显示10条
            lines.extend([
                f"### {case['title']}",
                "",
                f"- **案号**：{case['case_number'] or 'N/A'}",
                f"- **审理法院**：{case['court'] or 'N/A'}",
                f"- **裁判日期**：{case['judgment_date'] or 'N/A'}",
                f"- **案由**：{case['case_cause'] or 'N/A'}",
                f"- **来源**：[{case['source']}]({case['source_url']})",
                "",
                f"{case['summary'] or '暂无摘要'}",
                "",
                "---",
                "",
            ])
    
    # 新法规
    if regulations:
        lines.extend([
            "## 📜 法规变动",
            "",
        ])
        for reg in regulations[:10]:
            lines.extend([
                f"### {reg['title']}",
                "",
                f"- **发布机关**：{reg['court'] or 'N/A'}",
                f"- **生效日期**：{reg['judgment_date'] or 'N/A'}",
                f"- **来源**：[{reg['source']}]({reg['source_url']})",
                "",
                f"{reg['summary'] or '暂无摘要'}",
                "",
                "---",
                "",
            ])
    
    # 按案由汇总
    if by_cause:
        lines.extend([
            "## 📁 按案由汇总",
            "",
        ])
        for cause, items in by_cause.items():
            lines.extend([
                f"### {cause}（{len(items)}条）",
                "",
            ])
            for item in items[:5]:  # 每类最多5条
                icon = "🔥" if item["is_key_case"] else "📄"
                lines.append(f"- {icon} [{item['title']}]({item['source_url']}) - {item['court'] or 'N/A'}")
            if len(items) > 5:
                lines.append(f"- ... 等共 {len(items)} 条")
            lines.append("")
    
    # 页脚
    lines.extend([
        "---",
        "",
        "*本简报由 案源追踪系统 自动生成*",
        "*如需调整监控范围，请修改监控列表配置*",
    ])
    
    return "\n".join(lines)


def get_briefings(limit: int = 10) -> List[Dict[str, Any]]:
    """获取历史简报列表"""
    init_db()
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT * FROM briefings
               ORDER BY briefing_date DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ===== 模拟监控执行（实际项目中替换为真实API调用） =====

def mock_check_watchlist(watchlist: Dict[str, Any]) -> List[Dict[str, Any]]:
    """模拟检查监控项（实际使用时应替换为真实数据源API）"""
    import random
    
    case_cause = watchlist["case_cause"]
    findings = []
    
    # 模拟发现1-3条判例
    for i in range(random.randint(1, 3)):
        findings.append({
            "finding_type": "case",
            "source": "裁判文书网",
            "source_url": f"https://wenshu.court.gov.cn/detail?c={random.randint(10000,99999)}",
            "case_number": f"({datetime.now().year})京01民初{random.randint(100,999)}号",
            "title": f"{case_cause}典型案例 - 民事纠纷{i+1}",
            "court": random.choice(["北京市第一中级人民法院", "北京市高级人民法院", "最高人民法院"]),
            "judgment_date": datetime.now().strftime("%Y-%m-%d"),
            "case_cause": case_cause,
            "summary": f"本案涉及{case_cause}相关争议，法院最终认定...",
            "relevance_score": random.uniform(0.7, 0.95),
            "is_key_case": random.random() > 0.8,
        })
    
    # 偶尔发现法规变动（10%概率）
    if random.random() > 0.9:
        findings.append({
            "finding_type": "regulation",
            "source": "北大法宝",
            "source_url": "https://www.pkulaw.com/",
            "case_number": None,
            "title": f"关于{case_cause}适用法律若干问题的解释",
            "court": "最高人民法院",
            "judgment_date": datetime.now().strftime("%Y-%m-%d"),
            "case_cause": case_cause,
            "summary": "本解释对相关法律适用问题作出明确规定...",
            "relevance_score": 0.95,
            "is_new_regulation": True,
        })
    
    return findings


def run_check(watchlist_id: int, use_mock: bool = True) -> Dict[str, Any]:
    """执行单次监控检查"""
    init_db()
    
    # 获取监控项
    conn = _connect()
    try:
        watchlist = conn.execute(
            "SELECT * FROM watchlist WHERE id = ?", (watchlist_id,)
        ).fetchone()
    finally:
        conn.close()
    
    if not watchlist:
        return {"status": "error", "error": f"Watchlist {watchlist_id} not found"}
    
    watchlist = dict(watchlist)
    
    # 记录运行开始
    run_id = record_run(watchlist_id, status="running")
    start_time = time.time()
    
    try:
        # 获取发现（实际项目中替换为真实API）
        if use_mock:
            findings = mock_check_watchlist(watchlist)
        else:
            # TODO: 接入真实数据源
            findings = []
        
        # 存储发现
        new_count = 0
        updated_count = 0
        for finding in findings:
            result = store_finding(run_id, watchlist_id, finding)
            if result["action"] == "new":
                new_count += 1
            elif result["action"] == "updated":
                updated_count += 1
        
        # 更新运行记录
        duration = time.time() - start_time
        update_run(
            run_id,
            status="completed",
            duration_seconds=duration,
            cases_new=new_count,
            cases_updated=updated_count,
        )
        
        # 更新最后检查时间
        update_last_check(watchlist_id)
        
        return {
            "status": "completed",
            "watchlist": watchlist["case_cause"],
            "new_findings": new_count,
            "updated_findings": updated_count,
            "duration": duration,
        }
        
    except Exception as e:
        duration = time.time() - start_time
        update_run(
            run_id,
            status="failed",
            error_message=str(e),
            duration_seconds=duration,
        )
        return {
            "status": "failed",
            "watchlist": watchlist["case_cause"],
            "error": str(e),
        }


# ===== CLI 命令 =====

def cmd_add(args):
    """添加监控"""
    keywords = args.keywords.split(",") if args.keywords else None
    result = add_watchlist(
        case_cause=args.case_cause,
        keywords=keywords,
        court_level=args.court,
        region=args.region,
        frequency=args.frequency or "daily",
    )
    print(json.dumps({
        "action": "added",
        "case_cause": result["case_cause"],
        "frequency": result["frequency"],
        "message": f"已添加监控：{result['case_cause']}（{result['frequency']}）",
    }, ensure_ascii=False))


def cmd_remove(args):
    """移除监控"""
    removed = remove_watchlist(args.case_cause)
    if removed:
        print(json.dumps({
            "action": "removed",
            "case_cause": args.case_cause,
            "message": f"已移除监控：{args.case_cause}",
        }, ensure_ascii=False))
    else:
        print(json.dumps({
            "action": "not_found",
            "case_cause": args.case_cause,
            "message": f"未找到监控项：{args.case_cause}",
        }, ensure_ascii=False))


def cmd_list(args):
    """列出监控"""
    items = list_watchlist()
    print(json.dumps({
        "count": len(items),
        "items": items,
    }, ensure_ascii=False, default=str))


def cmd_run_one(args):
    """执行单个监控"""
    watchlist = get_watchlist(args.case_cause)
    if not watchlist:
        print(json.dumps({
            "error": f"未找到监控项：{args.case_cause}",
        }, ensure_ascii=False))
        sys.exit(1)
    
    result = run_check(watchlist["id"], use_mock=not args.real)
    print(json.dumps(result, ensure_ascii=False, default=str))


def cmd_run_all(args):
    """执行全部监控"""
    items = list_watchlist()
    enabled = [w for w in items if w["enabled"]]
    
    results = []
    for watchlist in enabled:
        result = run_check(watchlist["id"], use_mock=not args.real)
        results.append(result)
    
    print(json.dumps({
        "action": "run_all",
        "total": len(enabled),
        "results": results,
    }, ensure_ascii=False, default=str))


def cmd_briefing(args):
    """生成简报"""
    since_days = int(args.since.rstrip("d")) if args.since else 7
    result = generate_briefing(since_days=since_days)
    
    print(json.dumps({
        "action": "briefing_generated",
        "file_path": result["file_path"],
        "total_findings": result["total_findings"],
        "cases_count": result["cases_count"],
        "regulations_count": result["regulations_count"],
        "message": f"简报已生成：{result['file_path']}",
    }, ensure_ascii=False))


def cmd_config(args):
    """配置设置"""
    init_db()
    conn = _connect()
    try:
        conn.execute(
            """INSERT INTO settings (key, value, updated_at)
               VALUES (?, ?, datetime('now'))
               ON CONFLICT(key) DO UPDATE SET
                   value = excluded.value,
                   updated_at = datetime('now')""",
            (args.key, args.value),
        )
        conn.commit()
        print(json.dumps({
            "action": "config_updated",
            "key": args.key,
            "value": args.value,
        }, ensure_ascii=False))
    finally:
        conn.close()


def cmd_stats(args):
    """查看统计"""
    init_db()
    conn = _connect()
    try:
        # 基础统计
        watchlist_count = conn.execute(
            "SELECT COUNT(*) FROM watchlist WHERE enabled = 1"
        ).fetchone()[0]
        
        total_findings = conn.execute(
            "SELECT COUNT(*) FROM findings"
        ).fetchone()[0]
        
        week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        new_this_week = conn.execute(
            "SELECT COUNT(*) FROM findings WHERE first_seen >= ?",
            (week_ago,),
        ).fetchone()[0]
        
        runs_7d = conn.execute(
            "SELECT COUNT(*) FROM check_runs WHERE check_at >= ?",
            (week_ago,),
        ).fetchone()[0]
        
        # 按来源统计
        sources = {}
        for row in conn.execute(
            "SELECT source, COUNT(*) as cnt FROM findings GROUP BY source"
        ).fetchall():
            sources[row["source"]] = row["cnt"]
        
        # 按案由统计
        by_cause = {}
        for row in conn.execute(
            """SELECT w.case_cause, COUNT(f.id) as cnt
               FROM watchlist w
               LEFT JOIN findings f ON w.id = f.watchlist_id
               GROUP BY w.case_cause"""
        ).fetchall():
            by_cause[row["case_cause"]] = row["cnt"]
        
        print(json.dumps({
            "watchlist_active": watchlist_count,
            "total_findings": total_findings,
            "new_this_week": new_this_week,
            "runs_7d": runs_7d,
            "sources": sources,
            "by_cause": by_cause,
        }, ensure_ascii=False))
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(
        description="类案监控 Watchlist 管理系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    # 添加监控
    python3 case_watchlist.py add "合同纠纷" --frequency daily --court 最高法
    
    # 列出所有监控
    python3 case_watchlist.py list
    
    # 执行单次检查
    python3 case_watchlist.py run-one "合同纠纷"
    
    # 执行全部检查
    python3 case_watchlist.py run-all
    
    # 生成周报
    python3 case_watchlist.py briefing --since 7d
    
    # 查看统计
    python3 case_watchlist.py stats
        """
    )
    sub = parser.add_subparsers(dest="command", help="可用命令")

    # add
    add_cmd = sub.add_parser("add", help="添加监控项")
    add_cmd.add_argument("case_cause", help="案由名称")
    add_cmd.add_argument("--keywords", help="额外关键词，逗号分隔")
    add_cmd.add_argument("--court", choices=["最高法", "高院", "中院", "基层"], help="法院级别")
    add_cmd.add_argument("--region", help="地域限制")
    add_cmd.add_argument("--frequency", choices=["daily", "weekly", "monthly"], default="daily", help="监控频率")
    add_cmd.set_defaults(func=cmd_add)

    # remove
    remove_cmd = sub.add_parser("remove", help="移除监控项")
    remove_cmd.add_argument("case_cause", help="案由名称")
    remove_cmd.set_defaults(func=cmd_remove)

    # list
    list_cmd = sub.add_parser("list", help="列出监控项")
    list_cmd.set_defaults(func=cmd_list)

    # run-one
    run_one_cmd = sub.add_parser("run-one", help="执行单个监控")
    run_one_cmd.add_argument("case_cause", help="案由名称")
    run_one_cmd.add_argument("--real", action="store_true", help="使用真实数据源（默认模拟）")
    run_one_cmd.set_defaults(func=cmd_run_one)

    # run-all
    run_all_cmd = sub.add_parser("run-all", help="执行全部监控")
    run_all_cmd.add_argument("--real", action="store_true", help="使用真实数据源（默认模拟）")
    run_all_cmd.set_defaults(func=cmd_run_all)

    # briefing
    briefing_cmd = sub.add_parser("briefing", help="生成简报")
    briefing_cmd.add_argument("--since", default="7d", help="时间范围，如 7d, 30d")
    briefing_cmd.set_defaults(func=cmd_briefing)

    # config
    config_cmd = sub.add_parser("config", help="配置设置")
    config_cmd.add_argument("key", help="配置项")
    config_cmd.add_argument("value", help="配置值")
    config_cmd.set_defaults(func=cmd_config)

    # stats
    stats_cmd = sub.add_parser("stats", help="查看统计")
    stats_cmd.set_defaults(func=cmd_stats)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == "__main__":
    main()
