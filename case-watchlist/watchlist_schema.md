# 类案监控 Watchlist 数据模型文档

> 版本：v1.0  
> 创建时间：2026-04-05  
> 关联文档：[case-source-tracking.md](./case-source-tracking.md)

## 1. 概述

类案监控 Watchlist 是案源追踪系统的子模块，用于自动化监控特定案由的法律动态，包括：
- **新判例追踪**：监控裁判文书网、北大法宝等平台的最新判决
- **法规变动追踪**：跟踪相关法律法规、司法解释的更新
- **简报自动生成**：定期汇总监控结果，生成结构化简报

设计参考：`last30days-skill/variants/open/references/watchlist.md`

---

## 2. 数据模型

### 2.1 核心实体关系

```
┌─────────────┐     1:N     ┌─────────────┐     1:N     ┌─────────────┐
│  watchlist  │─────────────│  check_runs │─────────────│   findings  │
│  (监控列表)  │             │  (检查记录)  │             │  (发现条目)  │
└─────────────┘             └─────────────┘             └─────────────┘
         │                                                    │
         │                                                    │ N:M
         │                                              ┌─────────────┐
         │                                              │  briefings  │
         └──────────────────────────────────────────────│   (简报)    │
                                                        └─────────────┘
```

### 2.2 表结构详情

#### watchlist（监控列表）

存储用户配置的监控项，按案由设置监控参数。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `case_cause` | TEXT UNIQUE | **案由名称**，如"合同纠纷"、"劳动争议" |
| `keywords` | TEXT (JSON) | 额外关键词数组，用于精确匹配 |
| `court_level` | TEXT | 法院级别过滤：最高法/高院/中院/基层 |
| `region` | TEXT | 地域限制，如"北京"、"上海" |
| `frequency` | TEXT | 监控频率：daily(每日)/weekly(每周)/monthly(每月) |
| `enabled` | INTEGER | 是否启用：1启用，0禁用 |
| `last_check_at` | TEXT | 最后检查时间（ISO8601） |
| `last_briefing_at` | TEXT | 最后简报时间 |
| `created_at` | TEXT | 创建时间 |
| `updated_at` | TEXT | 更新时间 |

**索引**：`case_cause`（唯一）

---

#### check_runs（检查运行记录）

记录每次监控检查的执行情况，用于追踪执行历史和排查问题。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `watchlist_id` | INTEGER FK | 关联 watchlist.id |
| `check_at` | TEXT | 检查时间 |
| `status` | TEXT | 状态：running/completed/failed |
| `error_message` | TEXT | 错误信息（失败时） |
| `duration_seconds` | REAL | 执行时长（秒） |
| `cases_new` | INTEGER | 新发现判例数 |
| `cases_updated` | INTEGER | 更新判例数 |
| `regulations_new` | INTEGER | 新法规数 |
| `created_at` | TEXT | 记录创建时间 |

**索引**：`watchlist_id` + `check_at`，`check_at`

---

#### findings（发现条目）

存储监控发现的具体内容，包括判例、法规等。支持按案号去重。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `run_id` | INTEGER FK | 关联 check_runs.id |
| `watchlist_id` | INTEGER FK | 关联 watchlist.id |
| `finding_type` | TEXT | 类型：case(判例)/regulation(法规)/interpretation(解释) |
| `source` | TEXT | 数据来源：裁判文书网/北大法宝/法信/等 |
| `source_url` | TEXT | 原始链接 |
| `case_number` | TEXT | **案号**，判例的唯一标识 |
| `title` | TEXT | 标题 |
| `court` | TEXT | 审理法院/发布机关 |
| `judgment_date` | TEXT | 裁判日期/发布日期 |
| `case_cause` | TEXT | 案由（冗余存储） |
| `summary` | TEXT | 内容摘要 |
| `full_text` | TEXT | 全文（可选） |
| `relevance_score` | REAL | 相关度评分 0-1 |
| `is_key_case` | INTEGER | 是否指导性/典型案例：1是，0否 |
| `is_new_regulation` | INTEGER | 是否新法规：1是，0否 |
| `first_seen` | TEXT | 首次发现时间 |
| `last_seen` | TEXT | 最后发现时间 |
| `sighting_count` | INTEGER | 重复发现次数 |
| `dismissed` | INTEGER | 是否已处理：1是，0否 |
| `briefing_included` | INTEGER | 是否已纳入简报：1是，0否 |

**索引**：
- `watchlist_id` + `first_seen`（按时间查询）
- `finding_type` + `watchlist_id`（按类型查询）
- `case_number`（判例去重）
- `judgment_date`（日期范围查询）

**去重策略**：
- 判例：以 `case_number` + `source` 为唯一键
- 法规/其他：以 `source_url` 为唯一键

---

#### briefings（简报）

记录生成的简报，关联包含的发现条目。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增主键 |
| `briefing_date` | TEXT | 简报生成时间 |
| `period_start` | TEXT | 统计周期开始 |
| `period_end` | TEXT | 统计周期结束 |
| `total_findings` | INTEGER | 总发现条目数 |
| `key_cases_count` | INTEGER | 重要判例数 |
| `new_regulations_count` | INTEGER | 新法规数 |
| `file_path` | TEXT | 简报文件路径 |
| `sent_at` | TEXT | 发送时间 |
| `created_at` | TEXT | 记录创建时间 |

---

#### briefing_findings（简报-发现关联）

多对多关联表，记录简报包含哪些发现条目。

| 字段 | 类型 | 说明 |
|------|------|------|
| `briefing_id` | INTEGER FK | 关联 briefings.id |
| `finding_id` | INTEGER FK | 关联 findings.id |

**主键**：`briefing_id` + `finding_id`（复合主键）

---

#### settings（设置）

存储系统配置参数。

| 字段 | 类型 | 说明 |
|------|------|------|
| `key` | TEXT PK | 配置项名称 |
| `value` | TEXT | 配置值 |
| `updated_at` | TEXT | 更新时间 |

**默认配置**：
| key | value | 说明 |
|-----|-------|------|
| `delivery_channel` | "" | 推送渠道：feishu/telegram/email |
| `briefing_format` | "markdown" | 简报格式：markdown/pdf |
| `default_frequency` | "daily" | 默认监控频率 |
| `auto_generate_briefing` | "true" | 是否自动生成简报 |
| `key_case_threshold` | "0.8" | 重要判例相关度阈值 |

---

## 3. 功能模块

### 3.1 Watchlist 管理

```python
# 添加监控
add_watchlist(case_cause, keywords, court_level, region, frequency)

# 移除监控
remove_watchlist(case_cause)

# 列出监控
list_watchlist() -> [{
    "case_cause": "合同纠纷",
    "frequency": "daily",
    "enabled": 1,
    "total_findings": 15,
    "new_this_week": 3,
    "last_check": "2026-04-05T10:00:00"
}]

# 启用/禁用
toggle_watchlist(case_cause, enabled)
```

### 3.2 检查执行

```python
# 记录检查开始
run_id = record_run(watchlist_id, status="running")

# 执行检查（模拟/真实API）
result = run_check(watchlist_id, use_mock=True)

# 更新检查结果
update_run(run_id, status="completed", cases_new=5, ...)
```

### 3.3 发现条目管理

```python
# 存储发现（自动去重）
result = store_finding(run_id, watchlist_id, finding)
# 返回: {"action": "new"/"updated"/"skipped", "id": int}

# 获取新发现
findings = get_new_findings(watchlist_id, since="2026-04-01")

# 标记已处理
dismiss_finding(finding_id)
```

### 3.4 简报生成

```python
# 生成简报
result = generate_briefing(since_days=7)
# 返回: {
#     "briefing_id": 1,
#     "file_path": "~/Documents/CaseWatchlist/briefing_20260405_120000.md",
#     "total_findings": 25,
#     "cases_count": 20,
#     "regulations_count": 3,
#     "key_cases_count": 2
# }

# 获取历史简报
briefings = get_briefings(limit=10)
```

---

## 4. 简报格式

### 4.1 Markdown 简报结构

```markdown
# 类案监控简报

> 生成时间：2026年04月05日 12:00
> 统计周期：2026-03-29 至 2026-04-05

## 📊 数据概览

| 类别 | 数量 |
|------|------|
| 新增判例 | 20 |
| 新法规/政策 | 3 |
| 司法解释 | 2 |
| 指导性/典型案例 | 2 |

## 🔥 重要判例

### 合同纠纷典型案例 - 民事纠纷1

- **案号**：(2026)京01民初123号
- **审理法院**：北京市第一中级人民法院
- **裁判日期**：2026-04-05
- **案由**：合同纠纷
- **来源**：[裁判文书网](https://wenshu.court.gov.cn/...)

本案涉及合同纠纷相关争议，法院最终认定...

---

## 📜 法规变动

### 关于合同纠纷适用法律若干问题的解释

...

## 📁 按案由汇总

### 合同纠纷（15条）

- 🔥 [典型案例1](...) - 北京市第一中级人民法院
- 📄 [普通案例2](...) - 北京市海淀区人民法院
- ... 等共 15 条

### 劳动争议（10条）

...

---

*本简报由 案源追踪系统 自动生成*
```

### 4.2 标记说明

| 标记 | 含义 |
|------|------|
| 🔥 | 指导性/典型案例（is_key_case=1） |
| 📄 | 普通判例 |
| 📜 | 法规/司法解释 |
| 🆕 | 本周新增 |

---

## 5. CLI 使用指南

### 5.1 命令列表

```bash
# 添加监控
python3 case_watchlist.py add "合同纠纷" --frequency daily --court 最高法

# 移除监控
python3 case_watchlist.py remove "合同纠纷"

# 列出监控
python3 case_watchlist.py list

# 执行单次检查
python3 case_watchlist.py run-one "合同纠纷"
python3 case_watchlist.py run-one "合同纠纷" --real  # 使用真实数据源

# 执行全部检查
python3 case_watchlist.py run-all
python3 case_watchlist.py run-all --real

# 生成简报
python3 case_watchlist.py briefing --since 7d

# 配置设置
python3 case_watchlist.py config delivery feishu
python3 case_watchlist.py config auto_generate_briefing true

# 查看统计
python3 case_watchlist.py stats
```

### 5.2 与案源追踪表集成

```python
# 在 case-source-tracking.md 中引用监控结果
# 可以定期将重要判例关联到具体案源

# 示例工作流：
# 1. 监控发现与 AY-2026-001（山西宝能执行案）相关的执行判例
# 2. 在案源追踪表中添加引用：
#    "相关判例：参见简报 2026-04-05 中执行案件典型案例"
```

---

## 6. 数据库配置

### 6.1 存储位置

- **数据库**：`~/.local/share/case-watchlist/watchlist.db`
- **简报文件**：`~/Documents/CaseWatchlist/`

### 6.2 SQLite 优化

```sql
-- WAL 模式（并发安全）
PRAGMA journal_mode=WAL;

-- 同步模式（性能平衡）
PRAGMA synchronous=NORMAL;

-- 缓存大小（64MB）
PRAGMA cache_size=-64000;

-- 外键约束
PRAGMA foreign_keys=ON;
```

---

## 7. 扩展计划

### 7.1 数据源接入

| 数据源 | 优先级 | 状态 |
|--------|--------|------|
| 裁判文书网 | P0 | 待接入 |
| 北大法宝 | P0 | 待接入 |
| 法信 | P1 | 待接入 |
| 威科先行 | P1 | 待接入 |
| 国家法律法规数据库 | P0 | 待接入 |

### 7.2 功能增强

- [ ] 飞书消息推送
- [ ] 邮件订阅简报
- [ ] PDF 简报导出
- [ ] 判例相似度分析
- [ ] 监控规则智能推荐

---

## 8. 参考设计

本实现参考 `last30days-skill` 的 watchlist 设计：

| 设计要点 | last30days | case-watchlist |
|----------|------------|----------------|
| 监控对象 | 通用话题 | 法律案由 |
| 存储内容 | 社交媒体内容 | 判例/法规 |
| 去重字段 | URL | 案号+来源 |
| 简报内容 | 趋势分析 | 法律摘要 |
| 数据源 | Reddit/X/YouTube | 裁判文书网/法宝 |

---

## 9. 更新日志

| 日期 | 版本 | 变更 |
|------|------|------|
| 2026-04-05 | v1.0 | 初始版本，实现基础监控和简报功能 |
