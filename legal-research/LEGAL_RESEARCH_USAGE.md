# 法律研究搜索引擎使用说明

## 项目概述

基于 last30days 两阶段搜索架构的法律研究搜索引擎，支持多源法律数据检索和智能质量评分。

## 核心特性

- **两阶段搜索**: Phase 1 广泛发现 + Phase 2 智能补充
- **多信号评分**: 文本相似度、权威性、跨源收敛、时效性
- **多数据源**: 裁判文书网、北大法宝、法信、法律法规库
- **实体提取**: 自动提取法官、法院、法条等法律实体

## 文件结构

```
/workspace/
├── legal_research_engine.py     # 主引擎实现
├── legal_adapters.py            # 数据源适配器
├── LEGAL_SEARCH_ARCHITECTURE.md # 架构设计文档
└── LEGAL_RESEARCH_USAGE.md      # 本文件
```

## 快速开始

### 1. 基础搜索

```bash
python3 legal_research_engine.py "劳动合同解除赔偿标准"
```

### 2. 指定日期范围

```bash
python3 legal_research_engine.py "知识产权侵权赔偿" \
    --date-start 2023-01-01 \
    --date-end 2024-12-31
```

### 3. 快速模式（仅 Phase 1）

```bash
python3 legal_research_engine.py "合同纠纷违约金" --no-phase2
```

### 4. 输出 Markdown 报告

```bash
python3 legal_research_engine.py "侵权责任认定" \
    --format md \
    --output report.md
```

### 5. 限制结果数量

```bash
python3 legal_research_engine.py "公司法股东权利" --top-k 10
```

## Python API 使用

```python
from legal_research_engine import LegalResearchEngine

# 创建引擎
engine = LegalResearchEngine()

# 执行研究
result = engine.research(
    query="劳动合同解除赔偿标准",
    date_range=("2023-01-01", "2024-12-31"),
    top_k=20,
    enable_phase2=True  # 启用两阶段搜索
)

# 获取结果
print(f"总结果数: {result['total_found']}")
print(f"Phase 1: {result['phase1_count']}")
print(f"Phase 2: {result['phase2_count']}")

# 遍历文档
for doc in result['results']:
    print(f"- {doc['title']} (Score: {doc['final_score']})")
    print(f"  来源: {doc['source']}, 类型: {doc['doc_type']}")
    print(f"  链接: {doc['url']}")
```

## 命令行参数

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `query` | 搜索查询（必填） | - |
| `--date-start` | 开始日期 (YYYY-MM-DD) | None |
| `--date-end` | 结束日期 (YYYY-MM-DD) | None |
| `--top-k` | 返回结果数量 | 20 |
| `--no-phase2` | 禁用第二阶段搜索 | False |
| `--output`, `-o` | 输出文件路径 | None |
| `--format` | 输出格式 (json/md) | json |

## 搜索结果解读

### JSON 输出字段

```json
{
  "query": "查询关键词",
  "total_found": 262,
  "phase1_count": 32,
  "phase2_count": 230,
  "results": [
    {
      "doc_id": "文档唯一ID",
      "title": "文档标题",
      "source": "数据来源",
      "doc_type": "文档类型",
      "url": "原始链接",
      "publish_date": "发布日期",
      "court": "审理法院",
      "case_number": "案号",
      "case_type": "案件类型",
      "law_articles": ["适用法条"],
      "final_score": 64.05
    }
  ],
  "summary": {
    "source_distribution": {"数据源分布": "数量"},
    "top_law_articles": ["高频法条"],
    "average_score": "平均质量分"
  }
}
```

### 质量评分维度

| 维度 | 权重 | 说明 |
|------|------|------|
| 文本相似度 | 30% | 查询与文档的内容匹配度 |
| 权威性 | 25% | 数据源和文档类型的权威性 |
| 跨源收敛 | 25% | 同一问题在多个源中的出现程度 |
| 时效性 | 20% | 文档的发布时间新鲜度 |

## 数据源权威性

| 数据源 | 权威性 | 内容特点 |
|--------|--------|----------|
| 裁判文书网 | ⭐⭐⭐⭐⭐ | 官方判决书 |
| 北大法宝 | ⭐⭐⭐⭐⭐ | 法律法规、案例、期刊 |
| 法信 | ⭐⭐⭐⭐ | 法院系统案例库 |
| 法律法规库 | ⭐⭐⭐⭐⭐ | 官方法律法规全文 |

## 扩展开发

### 添加新数据源

1. 在 `legal_adapters.py` 中创建适配器：

```python
class NewSourceAdapter(LegalDataAdapter):
    def __init__(self, api_key=None):
        super().__init__(api_key)
        self.name = "newsource"
    
    def search(self, query):
        # 实现搜索逻辑
        pass
    
    def get_document(self, doc_id):
        # 实现详情获取
        pass
```

2. 在 `LegalResearchEngine` 中注册适配器

### 自定义评分权重

```python
from legal_research_engine import QualityScorer

scorer = QualityScorer(query)
scorer.WEIGHTS = {
    'text_similarity': 0.35,
    'authority': 0.30,
    'cross_source': 0.20,
    'recency': 0.15,
}

scored_results = scorer.score_documents(documents)
```

## 注意事项

1. **当前为演示版本**：适配器返回模拟数据，实际使用需要接入真实 API
2. **API 密钥配置**：在 `config` 中传入各数据源的 API 密钥
3. **网络超时**：单数据源超时时间为 30 秒
4. **结果去重**：基于案号或标题指纹自动去重

## 参考

- 架构设计文档: `LEGAL_SEARCH_ARCHITECTURE.md`
- 源码文件: `legal_research_engine.py`, `legal_adapters.py`
- 参考实现: last30days 技能两阶段搜索架构
