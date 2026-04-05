# 法律研究搜索引擎架构设计文档

> 基于 last30days 两阶段搜索架构的法律领域适配方案

## 1. 架构概述

### 1.1 设计目标

为法律研究领域设计一个高效、准确的多源搜索引擎，核心目标：

- **全面性**：覆盖多个权威法律数据源
- **准确性**：通过多信号评分确保结果质量
- **智能性**：自动提取实体进行深度搜索
- **可扩展性**：支持接入新的法律数据源

### 1.2 架构演进

```
传统搜索:  用户查询 → 单次搜索 → 结果返回
              ↓
两阶段搜索: Phase 1 → 实体提取 → Phase 2 → 质量评分 → 结果返回
              ↓           ↓           ↓           ↓
           广泛撒网    智能分析    深度补充    多维度排序
```

## 2. 两阶段搜索架构

### 2.1 Phase 1: Broad Discovery（广泛发现）

**目标**：快速覆盖尽可能多的相关数据源

**策略**：
1. 将用户查询并行分发到多个法律数据源
2. 获取初步结果集
3. 基础去重和格式化

**数据源配置**：
| 数据源 | 优先级 | 内容类型 | 权威性 |
|--------|--------|----------|--------|
| 裁判文书网 | P0 | 判决书、裁定书 | ⭐⭐⭐⭐⭐ |
| 北大法宝 | P0 | 法律法规、案例、期刊 | ⭐⭐⭐⭐⭐ |
| 法信 | P1 | 案例、知识元、观点 | ⭐⭐⭐⭐ |
| 法律法规库 | P1 | 法律法规全文 | ⭐⭐⭐⭐⭐ |

**实现细节**：
```python
class BroadDiscoveryPhase:
    def search(self, query: SearchQuery) -> List[LegalDocument]:
        # 并行搜索所有适配器
        all_results = []
        for source_name, adapter in self.adapters.items():
            results = adapter.search(query)
            all_results.extend(results)
        
        # 基于指纹去重
        return self._deduplicate(all_results)
```

### 2.2 Phase 2: Smart Supplemental（智能补充）

**目标**：基于 Phase 1 结果进行深度挖掘

**策略**：
1. **实体提取**：从 Phase 1 结果中提取关键法律实体
2. **查询生成**：基于高频实体构建补充查询
3. **针对性搜索**：使用补充查询获取更多相关结果

**实体类型**：
| 实体类型 | 示例 | 用途 |
|----------|------|------|
| court | 北京市第一中级人民法院 | 特定法院案例 |
| judge | 张三法官 | 特定法官判决 |
| party | 某某公司 | 当事人相关案例 |
| law_article | 《民法典》第563条 | 特定法条适用 |
| case_type | 合同纠纷 | 特定案由 |

**补充查询策略**：
```python
def build_supplemental_queries(self, original_query, entities):
    queries = []
    
    # 策略1: 特定法院搜索
    for court in top_courts:
        queries.append(Query(keywords, courts=[court]))
    
    # 策略2: 特定法官搜索
    for judge in top_judges:
        queries.append(Query(f"{keywords} {judge}"))
    
    # 策略3: 组合搜索（法院 + 案件类型）
    queries.append(Query(
        keywords, 
        courts=[top_court], 
        case_types=[top_case_type]
    ))
    
    return queries
```

## 3. 多信号质量评分系统

### 3.1 评分维度

| 维度 | 权重 | 说明 |
|------|------|------|
| 文本相似度 | 30% | 查询与文档的内容匹配度 |
| 权威性 | 25% | 数据源和文档类型的权威性 |
| 跨源收敛 | 25% | 同一问题在多个源中的出现程度 |
| 时效性 | 20% | 文档的发布时间新鲜度 |

### 3.2 文本相似度

**计算方法**：
- 关键词提取和匹配
- Jaccard 相似度
- 标题匹配加权
- 关键词命中加权

```python
def calculate_text_similarity(self, doc: LegalDocument) -> float:
    # Jaccard 相似度
    intersection = query_keywords & doc_keywords
    union = query_keywords | doc_keywords
    jaccard = len(intersection) / len(union)
    
    # 标题匹配加权
    title_bonus = 0.2 if title_matches else 0
    
    # 关键词匹配加权
    keyword_bonus = len(matching_keywords) * 0.05
    
    return min(1.0, jaccard + title_bonus + keyword_bonus)
```

### 3.3 权威性加权

**数据源权威性**：
```python
SOURCE_AUTHORITY = {
    'wenshu': 0.95,    # 裁判文书网 - 官方权威
    'pkulaw': 0.90,    # 北大法宝 - 专业法律数据库
    'faxin': 0.85,     # 法信 - 法院系统使用
    'lawdb': 0.80,     # 法律法规库
}
```

**文档类型权威性**：
```python
DOC_TYPE_AUTHORITY = {
    'judgment': 0.95,   # 判决书
    'law': 0.95,        # 法律
    'regulation': 0.90, # 法规
    'interpretation': 0.88,  # 司法解释
    'case': 0.75,       # 案例
    'article': 0.60,    # 文章
}
```

**法院级别权威性**：
```
最高人民法院 > 高级人民法院 > 中级人民法院 > 基层人民法院
```

### 3.4 跨源收敛检测

**原理**：同一法律问题在多个数据源中出现，说明其具有共识度和重要性

**计算方法**：
```python
def calculate_cross_source_convergence(self, doc, all_documents):
    # 找到相关文档
    related_docs = find_related_documents(doc, all_documents)
    
    # 统计数据源覆盖度
    sources = set(d.source for d in related_docs)
    source_diversity = len(sources) / total_sources
    
    # 统计文档类型覆盖度
    doc_types = set(d.doc_type for d in related_docs)
    type_diversity = len(doc_types) / total_types
    
    # 相关文档数量
    quantity_score = min(1.0, len(related_docs) / 10)
    
    return (
        source_diversity * 0.5 + 
        type_diversity * 0.3 + 
        quantity_score * 0.2
    )
```

### 3.5 时效性评分

**不同文档类型的时效性权重**：
| 文档类型 | 时效性特点 |
|----------|------------|
| 法律 | 基础性法律时效性要求低 |
| 司法解释 | 2-3年内发布的有较高价值 |
| 判决书 | 近期判决更反映当前司法实践 |
| 文章 | 时效性要求最高 |

## 4. 法律数据源适配

### 4.1 适配器模式

```
┌─────────────────────────────────────────────────────────────┐
│                    LegalDataAdapter (基类)                   │
├─────────────────────────────────────────────────────────────┤
│  + search(query) -> List[LegalDocument]                     │
│  + get_document(doc_id) -> LegalDocument                    │
└─────────────────────────────────────────────────────────────┘
                              │
        ┌─────────────────────┼─────────────────────┐
        │                     │                     │
        ▼                     ▼                     ▼
┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│ WenshuAdapter │    │ PkulawAdapter │    │ FaxinAdapter │
└──────────────┘    └──────────────┘    └──────────────┘
```

### 4.2 各数据源特点

#### 裁判文书网
- **优势**：官方权威，判决书全文
- **局限**：访问限制，反爬严格
- **适配策略**：API 调用 + 缓存机制

#### 北大法宝
- **优势**：法律法规全面，历史沿革清晰
- **内容类型**：法律法规、司法案例、法学期刊、专题参考
- **适配策略**：分类检索，充分利用标签体系

#### 法信
- **优势**：法院系统广泛使用，知识元丰富
- **内容类型**：案例、法规、知识、观点、图书
- **适配策略**：知识图谱关联检索

#### 法律法规数据库
- **优势**：官方权威，法律效力状态明确
- **特色字段**：现行有效、已废止、部分失效
- **适配策略**：状态过滤，层级筛选

## 5. 核心流程

```
用户输入查询
     ↓
┌──────────────────────────────────────┐
│ Phase 1: Broad Discovery              │
│ - 并行搜索所有数据源                   │
│ - 初步去重                            │
│ - 获取基础结果集                       │
└──────────────────────────────────────┘
     ↓
实体提取
     ↓
┌──────────────────────────────────────┐
│ Phase 2: Smart Supplemental           │
│ - 构建补充查询                         │
│ - 针对性深度搜索                       │
│ - 获取补充结果                         │
└──────────────────────────────────────┘
     ↓
合并结果集
     ↓
┌──────────────────────────────────────┐
│ Quality Scoring                       │
│ - 文本相似度计算                       │
│ - 权威性加权                           │
│ - 跨源收敛检测                         │
│ - 时效性评分                           │
│ - 综合排序                             │
└──────────────────────────────────────┘
     ↓
返回 Top K 结果 + 研究摘要
```

## 6. 使用示例

### 6.1 基础使用

```python
from legal_research_engine import LegalResearchEngine

# 创建引擎
engine = LegalResearchEngine(config)

# 执行研究
result = engine.research(
    query="劳动合同解除赔偿标准",
    date_range=("2023-01-01", "2024-12-31"),
    top_k=20
)

# 查看结果
print(f"共找到 {result['total_found']} 条结果")
for doc in result['results'][:5]:
    print(f"- {doc['title']} (Score: {doc['final_score']})")
```

### 6.2 命令行使用

```bash
# 基础搜索
python legal_research_engine.py "劳动合同解除赔偿标准"

# 指定日期范围
python legal_research_engine.py "劳动合同解除赔偿标准" \
    --date-start 2023-01-01 \
    --date-end 2024-12-31

# 禁用第二阶段搜索（快速模式）
python legal_research_engine.py "劳动合同解除赔偿标准" --no-phase2

# 输出 Markdown 报告
python legal_research_engine.py "劳动合同解除赔偿标准" \
    --format md \
    --output report.md
```

## 7. 性能与优化

### 7.1 并行搜索

- Phase 1 各数据源并行搜索
- Phase 2 补充查询并行执行
- 使用线程池控制并发

### 7.2 缓存策略

- 热门查询结果缓存
- 文档详情本地缓存
- API 限流保护

### 7.3 超时控制

| 阶段 | 超时时间 | 说明 |
|------|----------|------|
| Phase 1 单源 | 30s | 单个数据源搜索超时 |
| Phase 1 整体 | 60s | 第一阶段整体超时 |
| Phase 2 单查询 | 20s | 单个补充查询超时 |
| Phase 2 整体 | 45s | 第二阶段整体超时 |

## 8. 扩展性设计

### 8.1 添加新数据源

1. 创建适配器类继承 `LegalDataAdapter`
2. 实现 `search()` 和 `get_document()` 方法
3. 在配置中启用新数据源

```python
class NewSourceAdapter(LegalDataAdapter):
    def search(self, query) -> List[LegalDocument]:
        # 实现搜索逻辑
        pass
    
    def get_document(self, doc_id) -> LegalDocument:
        # 实现详情获取
        pass
```

### 8.2 自定义评分权重

```python
scorer = QualityScorer(query)
scorer.WEIGHTS = {
    'text_similarity': 0.35,
    'authority': 0.30,
    'cross_source': 0.20,
    'recency': 0.15,
}
```

## 9. 参考与致谢

本架构设计参考了以下项目：
- **last30days 技能**：两阶段搜索架构、实体提取策略、质量评分方法
- **法律数据源**：裁判文书网、北大法宝、法信、国家法律法规数据库

---

*文档版本: 1.0*  
*更新时间: 2026-04-05*
