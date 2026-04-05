#!/usr/bin/env python3
"""
Legal Research Engine - Two-Phase Search Architecture

基于 last30days 技能的两阶段搜索架构，适配法律数据源：
- Phase 1: Broad discovery - 广撒网搜索多源法律数据
- Phase 2: Smart supplemental - 提取关键实体深度检索
- 多信号质量评分：文本相似度、权威性加权、跨源收敛检测

支持数据源：
- 裁判文书网 (wenshu.court.gov.cn)
- 法信 (faxin.cn)
- 北大法宝 (pkulaw.com)
- 法律法规数据库
- 案例数据库
"""

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple, Union
from collections import Counter, defaultdict
import hashlib

# 法律数据源适配器
from legal_adapters import (
    WenshuAdapter,
    FaxinAdapter,
    PkulawAdapter,
    LawDatabaseAdapter,
)


# =============================================================================
# 数据模型
# =============================================================================

@dataclass
class LegalDocument:
    """法律文档数据模型"""
    doc_id: str
    title: str
    source: str  # 数据源: wenshu, faxin, pkulaw, etc.
    doc_type: str  # 文档类型: judgment, law, regulation, case, etc.
    url: str
    content: str
    publish_date: Optional[str] = None
    relevance: float = 0.5  # 0-1
    authority_score: float = 0.5  # 权威性评分 0-1
    
    # 法律特有字段
    court: Optional[str] = None  # 审理法院
    case_number: Optional[str] = None  # 案号
    case_type: Optional[str] = None  # 案件类型
    judges: List[str] = field(default_factory=list)  # 法官
    parties: List[str] = field(default_factory=list)  # 当事人
    law_articles: List[str] = field(default_factory=list)  # 适用法条
    keywords: List[str] = field(default_factory=list)  # 关键词
    
    # 评分相关
    text_similarity: float = 0.0
    cross_source_convergence: float = 0.0
    final_score: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "source": self.source,
            "doc_type": self.doc_type,
            "url": self.url,
            "publish_date": self.publish_date,
            "relevance": self.relevance,
            "authority_score": self.authority_score,
            "court": self.court,
            "case_number": self.case_number,
            "case_type": self.case_type,
            "judges": self.judges,
            "parties": self.parties,
            "law_articles": self.law_articles,
            "keywords": self.keywords,
            "final_score": self.final_score,
        }


@dataclass  
class LegalEntity:
    """法律实体 - 用于 Phase 2 深度搜索"""
    entity_type: str  # court, judge, party, law_article, case_type, keyword
    name: str
    frequency: int = 1
    sources: set = field(default_factory=set)
    
    def __hash__(self):
        return hash((self.entity_type, self.name))
    
    def __eq__(self, other):
        return isinstance(other, LegalEntity) and \
               self.entity_type == other.entity_type and \
               self.name == other.name


@dataclass
class SearchQuery:
    """搜索查询"""
    keywords: str
    date_range: Optional[Tuple[str, str]] = None
    courts: List[str] = field(default_factory=list)
    case_types: List[str] = field(default_factory=list)
    law_articles: List[str] = field(default_factory=list)
    page: int = 1
    page_size: int = 20


# =============================================================================
# Phase 1: Broad Discovery - 广撒网搜索
# =============================================================================

class BroadDiscoveryPhase:
    """
    第一阶段：广泛搜索多源法律数据
    
    策略：
    1. 将用户查询分发到多个法律数据源
    2. 并行获取初步结果
    3. 基础去重和格式化
    """
    
    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {}
        self.adapters = self._init_adapters()
        
    def _init_adapters(self) -> Dict[str, Any]:
        """初始化数据源适配器"""
        adapters = {}
        
        # 裁判文书网
        if self.config.get('WENSHU_ENABLED', True):
            adapters['wenshu'] = WenshuAdapter(self.config.get('WENSHU_API_KEY'))
            
        # 法信
        if self.config.get('FAXIN_ENABLED', True):
            adapters['faxin'] = FaxinAdapter(self.config.get('FAXIN_API_KEY'))
            
        # 北大法宝
        if self.config.get('PKULAW_ENABLED', True):
            adapters['pkulaw'] = PkulawAdapter(self.config.get('PKULAW_API_KEY'))
            
        # 法律法规数据库
        if self.config.get('LAWDB_ENABLED', True):
            adapters['lawdb'] = LawDatabaseAdapter(self.config.get('LAWDB_API_KEY'))
        
        return adapters
    
    def search(self, query: SearchQuery) -> List[LegalDocument]:
        """
        执行第一阶段广泛搜索
        
        Args:
            query: 搜索查询对象
            
        Returns:
            初步搜索结果列表
        """
        print(f"[Phase 1] 广泛搜索: {query.keywords}")
        
        all_results = []
        
        # 并行搜索所有适配器
        for source_name, adapter in self.adapters.items():
            try:
                print(f"[Phase 1] 搜索 {source_name}...")
                results = adapter.search(query)
                
                # 标记数据源
                for doc in results:
                    doc.source = source_name
                    
                all_results.extend(results)
                print(f"[Phase 1] {source_name} 返回 {len(results)} 条结果")
                
            except Exception as e:
                print(f"[Phase 1] {source_name} 搜索失败: {e}", file=sys.stderr)
        
        # 基础去重
        deduped_results = self._deduplicate(all_results)
        
        print(f"[Phase 1] 去重后共 {len(deduped_results)} 条结果")
        return deduped_results
    
    def _deduplicate(self, documents: List[LegalDocument]) -> List[LegalDocument]:
        """
        基于标题和内容哈希去重
        """
        seen_hashes = set()
        unique_docs = []
        
        for doc in documents:
            # 生成文档指纹
            fingerprint = self._generate_fingerprint(doc)
            
            if fingerprint not in seen_hashes:
                seen_hashes.add(fingerprint)
                unique_docs.append(doc)
        
        return unique_docs
    
    def _generate_fingerprint(self, doc: LegalDocument) -> str:
        """生成文档指纹用于去重"""
        # 使用标题 + 案号（如果有）生成指纹
        key = doc.case_number if doc.case_number else doc.title
        return hashlib.md5(key.encode('utf-8')).hexdigest()


# =============================================================================
# Phase 2: Smart Supplemental - 智能补充搜索
# =============================================================================

class SmartSupplementalPhase:
    """
    第二阶段：基于 Phase 1 结果提取实体进行深度搜索
    
    策略：
    1. 从 Phase 1 结果中提取法律实体（法官、法院、法条等）
    2. 基于高频实体构建补充查询
    3. 针对性搜索获取更全面的结果
    """
    
    # 需要过滤的通用实体（无区分度）
    GENERIC_ENTITIES = {
        'court': ['法院', '人民法院', '法庭'],
        'party': ['原告', '被告', '第三人'],
        'keyword': ['诉讼', '判决', '裁定', '本院'],
    }
    
    def __init__(self, adapters: Dict[str, Any]):
        self.adapters = adapters
        
    def extract_entities(self, documents: List[LegalDocument]) -> Dict[str, List[LegalEntity]]:
        """
        从 Phase 1 结果中提取法律实体
        
        Args:
            documents: Phase 1 搜索结果
            
        Returns:
            按类型分组的实体字典
        """
        entities = defaultdict(list)
        entity_counter = Counter()
        entity_sources = defaultdict(set)
        
        for doc in documents:
            # 提取法院
            if doc.court:
                key = ('court', doc.court)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
            
            # 提取法官
            for judge in doc.judges:
                key = ('judge', judge)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
            
            # 提取当事人
            for party in doc.parties:
                key = ('party', party)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
            
            # 提取法条
            for article in doc.law_articles:
                key = ('law_article', article)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
            
            # 提取案件类型
            if doc.case_type:
                key = ('case_type', doc.case_type)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
            
            # 提取关键词
            for kw in doc.keywords:
                key = ('keyword', kw)
                entity_counter[key] += 1
                entity_sources[key].add(doc.source)
        
        # 构建实体对象
        for (entity_type, name), count in entity_counter.most_common():
            # 过滤通用实体
            if self._is_generic_entity(entity_type, name):
                continue
                
            entity = LegalEntity(
                entity_type=entity_type,
                name=name,
                frequency=count,
                sources=entity_sources[(entity_type, name)]
            )
            entities[entity_type].append(entity)
        
        # 打印提取的实体
        print("\n[Phase 2] 提取的法律实体:")
        for entity_type, entity_list in entities.items():
            top_entities = entity_list[:5]
            names = [f"{e.name}({e.frequency})" for e in top_entities]
            print(f"  {entity_type}: {', '.join(names)}")
        
        return dict(entities)
    
    def _is_generic_entity(self, entity_type: str, name: str) -> bool:
        """判断是否为通用实体（区分度低）"""
        generic_list = self.GENERIC_ENTITIES.get(entity_type, [])
        return name in generic_list
    
    def build_supplemental_queries(
        self, 
        original_query: SearchQuery,
        entities: Dict[str, List[LegalEntity]]
    ) -> List[SearchQuery]:
        """
        基于实体构建补充查询
        
        策略：
        1. 高频法院 + 原始关键词
        2. 高频法官 + 原始关键词
        3. 高频法条 + 相关案件类型
        4. 跨实体组合查询
        """
        queries = []
        
        # 获取高频实体
        top_courts = entities.get('court', [])[:3]
        top_judges = entities.get('judge', [])[:3]
        top_articles = entities.get('law_article', [])[:3]
        top_case_types = entities.get('case_type', [])[:2]
        
        # 策略1: 特定法院搜索
        for court_entity in top_courts:
            query = SearchQuery(
                keywords=original_query.keywords,
                courts=[court_entity.name],
                date_range=original_query.date_range,
                page_size=10
            )
            queries.append(query)
        
        # 策略2: 特定法官搜索
        for judge_entity in top_judges:
            query = SearchQuery(
                keywords=f"{original_query.keywords} {judge_entity.name}",
                date_range=original_query.date_range,
                page_size=10
            )
            queries.append(query)
        
        # 策略3: 特定法条搜索
        for article_entity in top_articles:
            query = SearchQuery(
                keywords=f"{original_query.keywords} {article_entity.name}",
                date_range=original_query.date_range,
                page_size=10
            )
            queries.append(query)
        
        # 策略4: 组合搜索（法院 + 案件类型）
        if top_courts and top_case_types:
            query = SearchQuery(
                keywords=original_query.keywords,
                courts=[top_courts[0].name],
                case_types=[top_case_types[0].name],
                date_range=original_query.date_range,
                page_size=10
            )
            queries.append(query)
        
        return queries
    
    def search(
        self,
        original_query: SearchQuery,
        phase1_results: List[LegalDocument]
    ) -> List[LegalDocument]:
        """
        执行第二阶段补充搜索
        
        Args:
            original_query: 原始搜索查询
            phase1_results: Phase 1 搜索结果
            
        Returns:
            补充搜索结果
        """
        print("\n[Phase 2] 智能补充搜索...")
        
        # 提取实体
        entities = self.extract_entities(phase1_results)
        
        # 构建补充查询
        supplemental_queries = self.build_supplemental_queries(original_query, entities)
        
        if not supplemental_queries:
            print("[Phase 2] 无有效补充查询，跳过")
            return []
        
        print(f"[Phase 2] 生成 {len(supplemental_queries)} 个补充查询")
        
        # 执行补充搜索
        existing_ids = {doc.doc_id for doc in phase1_results}
        supplemental_results = []
        
        for i, query in enumerate(supplemental_queries, 1):
            print(f"[Phase 2] 补充查询 {i}/{len(supplemental_queries)}: {query.keywords[:50]}...")
            
            for source_name, adapter in self.adapters.items():
                try:
                    results = adapter.search(query)
                    
                    # 过滤已存在的文档
                    new_results = [
                        doc for doc in results 
                        if doc.doc_id not in existing_ids
                    ]
                    
                    supplemental_results.extend(new_results)
                    
                except Exception as e:
                    print(f"[Phase 2] {source_name} 补充搜索失败: {e}", file=sys.stderr)
        
        # 去重
        deduped_results = self._deduplicate(supplemental_results)
        
        print(f"[Phase 2] 补充搜索新增 {len(deduped_results)} 条结果")
        return deduped_results
    
    def _deduplicate(self, documents: List[LegalDocument]) -> List[LegalDocument]:
        """去重"""
        seen_ids = set()
        unique_docs = []
        
        for doc in documents:
            if doc.doc_id not in seen_ids:
                seen_ids.add(doc.doc_id)
                unique_docs.append(doc)
        
        return unique_docs


# =============================================================================
# 多信号质量评分系统
# =============================================================================

class QualityScorer:
    """
    多信号质量评分系统
    
    评分维度：
    1. 文本相似度 (Text Similarity)
    2. 权威性加权 (Authority Weighting)
    3. 跨源收敛检测 (Cross-Source Convergence)
    4. 时效性 (Recency)
    """
    
    # 权重配置
    WEIGHTS = {
        'text_similarity': 0.30,
        'authority': 0.25,
        'cross_source': 0.25,
        'recency': 0.20,
    }
    
    # 数据源权威性基准分
    SOURCE_AUTHORITY = {
        'wenshu': 0.95,    # 裁判文书网 - 官方权威
        'pkulaw': 0.90,    # 北大法宝 - 专业法律数据库
        'faxin': 0.85,     # 法信 - 法院系统使用
        'lawdb': 0.80,     # 法律法规库
    }
    
    # 文档类型权威性
    DOC_TYPE_AUTHORITY = {
        'judgment': 0.95,   # 判决书
        'law': 0.95,        # 法律
        'regulation': 0.90, # 法规
        'interpretation': 0.88,  # 司法解释
        'case': 0.75,       # 案例
        'article': 0.60,    # 文章
    }
    
    def __init__(self, query: str):
        self.query = query.lower()
        self.query_keywords = set(self._extract_keywords(query))
        
    def _extract_keywords(self, text: str) -> List[str]:
        """提取关键词"""
        # 简单的中文分词实现
        # 实际项目中可以使用 jieba 等分词工具
        words = re.findall(r'[\u4e00-\u9fa5]{2,}|[a-zA-Z]+', text.lower())
        return [w for w in words if len(w) >= 2]
    
    def calculate_text_similarity(self, doc: LegalDocument) -> float:
        """
        计算文本相似度
        
        基于关键词重叠度和 TF-IDF 原理的简化实现
        """
        # 提取文档关键词
        doc_text = f"{doc.title} {doc.content}"
        doc_keywords = set(self._extract_keywords(doc_text))
        
        if not doc_keywords:
            return 0.0
        
        # 计算 Jaccard 相似度
        intersection = self.query_keywords & doc_keywords
        union = self.query_keywords | doc_keywords
        
        jaccard = len(intersection) / len(union) if union else 0
        
        # 标题匹配加权
        title_bonus = 0.0
        if any(kw in doc.title.lower() for kw in self.query_keywords):
            title_bonus = 0.2
        
        # 关键词匹配加权
        keyword_bonus = 0.0
        doc_keyword_set = set(doc.keywords)
        matching_keywords = self.query_keywords & doc_keyword_set
        keyword_bonus = len(matching_keywords) * 0.05
        
        similarity = min(1.0, jaccard + title_bonus + keyword_bonus)
        return similarity
    
    def calculate_authority_score(self, doc: LegalDocument) -> float:
        """
        计算权威性评分
        
        综合考量：
        - 数据源权威性
        - 文档类型权威性
        - 审理法院级别
        """
        # 数据源权威性
        source_score = self.SOURCE_AUTHORITY.get(doc.source, 0.5)
        
        # 文档类型权威性
        type_score = self.DOC_TYPE_AUTHORITY.get(doc.doc_type, 0.5)
        
        # 法院级别加权
        court_level_score = self._calculate_court_level_score(doc.court)
        
        # 综合权威性
        authority = (source_score * 0.4 + type_score * 0.4 + court_level_score * 0.2)
        return authority
    
    def _calculate_court_level_score(self, court: Optional[str]) -> float:
        """根据法院级别计算权威性分数"""
        if not court:
            return 0.5
        
        court = court.lower()
        
        # 最高人民法院
        if '最高法院' in court or '最高法' in court:
            return 1.0
        
        # 高级人民法院
        if '高级' in court:
            return 0.9
        
        # 中级人民法院
        if '中级' in court:
            return 0.8
        
        # 基层人民法院
        if '基层' in court or '区' in court or '县' in court:
            return 0.6
        
        return 0.7  # 默认
    
    def calculate_cross_source_convergence(
        self,
        doc: LegalDocument,
        all_documents: List[LegalDocument]
    ) -> float:
        """
        计算跨源收敛度
        
        检测同一法律问题在多个数据源中的出现程度
        收敛度越高，说明该问题的共识度越高
        """
        # 基于标题相似度找到相关文档
        related_docs = self._find_related_documents(doc, all_documents)
        
        if not related_docs:
            return 0.0
        
        # 统计涉及的数据源
        sources = set(d.source for d in related_docs)
        sources.add(doc.source)
        
        # 统计不同视角（法条、案例、解读等）
        doc_types = set(d.doc_type for d in related_docs)
        doc_types.add(doc.doc_type)
        
        # 收敛度计算
        source_diversity = len(sources) / len(self.SOURCE_AUTHORITY)  # 数据源覆盖度
        type_diversity = len(doc_types) / 6  # 文档类型覆盖度（假设6种类型）
        
        # 相关文档数量（归一化）
        quantity_score = min(1.0, len(related_docs) / 10)
        
        convergence = (source_diversity * 0.5 + type_diversity * 0.3 + quantity_score * 0.2)
        return convergence
    
    def _find_related_documents(
        self,
        doc: LegalDocument,
        all_documents: List[LegalDocument],
        threshold: float = 0.6
    ) -> List[LegalDocument]:
        """找到与给定文档相关的其他文档"""
        related = []
        
        # 基于法条关联
        if doc.law_articles:
            for other in all_documents:
                if other.doc_id == doc.doc_id:
                    continue
                # 共享法条
                shared_articles = set(doc.law_articles) & set(other.law_articles)
                if shared_articles:
                    related.append(other)
                    continue
                
                # 标题相似
                title_sim = self._calculate_string_similarity(doc.title, other.title)
                if title_sim >= threshold:
                    related.append(other)
        
        return related
    
    def _calculate_string_similarity(self, s1: str, s2: str) -> float:
        """计算两个字符串的相似度（简化版 Jaccard）"""
        set1 = set(s1.lower())
        set2 = set(s2.lower())
        
        intersection = set1 & set2
        union = set1 | set2
        
        return len(intersection) / len(union) if union else 0
    
    def calculate_recency_score(self, doc: LegalDocument) -> float:
        """
        计算时效性评分
        
        越新的文档分数越高，但经典判例和基础性法律时效性权重较低
        """
        if not doc.publish_date:
            return 0.5  # 默认中等分数
        
        try:
            # 解析日期
            if isinstance(doc.publish_date, str):
                pub_date = datetime.strptime(doc.publish_date[:10], '%Y-%m-%d')
            else:
                pub_date = doc.publish_date
            
            # 计算天数差
            days_diff = (datetime.now() - pub_date).days
            
            # 基础法律（宪法、民法典等）时效性要求低
            if doc.doc_type == 'law':
                if days_diff < 365:  # 1年内修订
                    return 1.0
                elif days_diff < 365 * 3:
                    return 0.9
                else:
                    return 0.8  # 基础法律保持较高分
            
            # 司法解释
            if doc.doc_type == 'interpretation':
                if days_diff < 180:
                    return 1.0
                elif days_diff < 365:
                    return 0.9
                elif days_diff < 365 * 2:
                    return 0.7
                else:
                    return 0.5
            
            # 判决书 - 近期判决更相关
            if doc.doc_type == 'judgment':
                if days_diff < 90:
                    return 1.0
                elif days_diff < 180:
                    return 0.9
                elif days_diff < 365:
                    return 0.7
                elif days_diff < 365 * 3:
                    return 0.5
                else:
                    return 0.3
            
            # 默认计算
            if days_diff < 180:
                return 1.0
            elif days_diff < 365:
                return 0.8
            elif days_diff < 365 * 2:
                return 0.6
            else:
                return 0.4
                
        except (ValueError, TypeError):
            return 0.5
    
    def score_documents(self, documents: List[LegalDocument]) -> List[LegalDocument]:
        """
        对文档进行综合评分
        
        Returns:
            按分数排序的文档列表
        """
        print("\n[评分] 多信号质量评分...")
        
        for doc in documents:
            # 计算各维度分数
            text_sim = self.calculate_text_similarity(doc)
            authority = self.calculate_authority_score(doc)
            convergence = self.calculate_cross_source_convergence(doc, documents)
            recency = self.calculate_recency_score(doc)
            
            # 存储各维度分数
            doc.text_similarity = text_sim
            doc.authority_score = authority
            doc.cross_source_convergence = convergence
            
            # 计算综合分数
            final_score = (
                self.WEIGHTS['text_similarity'] * text_sim +
                self.WEIGHTS['authority'] * authority +
                self.WEIGHTS['cross_source'] * convergence +
                self.WEIGHTS['recency'] * recency
            ) * 100  # 转换为 0-100
            
            doc.final_score = round(final_score, 2)
        
        # 按分数排序
        documents.sort(key=lambda x: x.final_score, reverse=True)
        
        return documents


# =============================================================================
# 法律研究引擎主类
# =============================================================================

class LegalResearchEngine:
    """
    法律研究引擎
    
    整合两阶段搜索和质量评分
    """
    
    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {}
        self.phase1 = BroadDiscoveryPhase(config)
        self.phase2 = SmartSupplementalPhase(self.phase1.adapters)
        
    def research(
        self,
        query: str,
        date_range: Optional[Tuple[str, str]] = None,
        top_k: int = 20,
        enable_phase2: bool = True
    ) -> Dict[str, Any]:
        """
        执行法律研究
        
        Args:
            query: 研究查询
            date_range: 日期范围 (start_date, end_date)
            top_k: 返回结果数量
            enable_phase2: 是否启用第二阶段搜索
            
        Returns:
            研究结果字典
        """
        print(f"\n{'='*60}")
        print(f"法律研究引擎 - 查询: {query}")
        print(f"{'='*60}\n")
        
        # 构建搜索查询
        search_query = SearchQuery(
            keywords=query,
            date_range=date_range,
            page_size=30
        )
        
        # Phase 1: 广泛搜索
        phase1_results = self.phase1.search(search_query)
        
        # Phase 2: 智能补充搜索
        phase2_results = []
        if enable_phase2 and phase1_results:
            phase2_results = self.phase2.search(search_query, phase1_results)
        
        # 合并结果
        all_results = phase1_results + phase2_results
        
        # 质量评分
        scorer = QualityScorer(query)
        scored_results = scorer.score_documents(all_results)
        
        # 取 Top K
        top_results = scored_results[:top_k]
        
        # 生成研究摘要
        summary = self._generate_summary(query, top_results, phase1_results, phase2_results)
        
        return {
            'query': query,
            'total_found': len(all_results),
            'phase1_count': len(phase1_results),
            'phase2_count': len(phase2_results),
            'results': [doc.to_dict() for doc in top_results],
            'summary': summary,
        }
    
    def _generate_summary(
        self,
        query: str,
        top_results: List[LegalDocument],
        phase1_results: List[LegalDocument],
        phase2_results: List[LegalDocument]
    ) -> Dict[str, Any]:
        """生成研究摘要"""
        # 数据源分布
        source_distribution = Counter(doc.source for doc in top_results)
        
        # 文档类型分布
        type_distribution = Counter(doc.doc_type for doc in top_results)
        
        # 法院分布
        court_distribution = Counter(
            doc.court for doc in top_results if doc.court
        )
        
        # 高频法条
        all_articles = []
        for doc in top_results:
            all_articles.extend(doc.law_articles)
        article_distribution = Counter(all_articles).most_common(10)
        
        # 分数统计
        scores = [doc.final_score for doc in top_results]
        avg_score = sum(scores) / len(scores) if scores else 0
        
        return {
            'query': query,
            'total_documents': len(top_results),
            'average_score': round(avg_score, 2),
            'source_distribution': dict(source_distribution),
            'document_type_distribution': dict(type_distribution),
            'top_courts': dict(court_distribution.most_common(5)),
            'top_law_articles': article_distribution,
            'search_phases': {
                'phase1_count': len(phase1_results),
                'phase2_count': len(phase2_results),
            }
        }


# =============================================================================
# 命令行入口
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description='法律研究引擎 - 两阶段搜索架构')
    parser.add_argument('query', help='研究查询')
    parser.add_argument('--date-start', help='开始日期 (YYYY-MM-DD)')
    parser.add_argument('--date-end', help='结束日期 (YYYY-MM-DD)')
    parser.add_argument('--top-k', type=int, default=20, help='返回结果数量')
    parser.add_argument('--no-phase2', action='store_true', help='禁用第二阶段搜索')
    parser.add_argument('--output', '-o', help='输出文件路径')
    parser.add_argument('--format', choices=['json', 'md'], default='json', help='输出格式')
    
    args = parser.parse_args()
    
    # 日期范围
    date_range = None
    if args.date_start and args.date_end:
        date_range = (args.date_start, args.date_end)
    
    # 创建引擎
    engine = LegalResearchEngine()
    
    # 执行研究
    result = engine.research(
        query=args.query,
        date_range=date_range,
        top_k=args.top_k,
        enable_phase2=not args.no_phase2
    )
    
    # 输出结果
    if args.format == 'json':
        output = json.dumps(result, ensure_ascii=False, indent=2)
    else:
        output = generate_markdown_report(result)
    
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as f:
            f.write(output)
        print(f"\n结果已保存至: {args.output}")
    else:
        print(output)


def generate_markdown_report(result: Dict[str, Any]) -> str:
    """生成 Markdown 格式报告"""
    lines = []
    
    lines.append(f"# 法律研究报告: {result['query']}")
    lines.append("")
    
    # 概览
    lines.append("## 研究概览")
    lines.append(f"- **查询**: {result['query']}")
    lines.append(f"- **总结果数**: {result['total_found']}")
    lines.append(f"- **第一阶段结果**: {result['phase1_count']}")
    lines.append(f"- **第二阶段结果**: {result['phase2_count']}")
    lines.append("")
    
    summary = result.get('summary', {})
    lines.append(f"- **平均质量分**: {summary.get('average_score', 0)}")
    lines.append("")
    
    # 数据源分布
    lines.append("## 数据源分布")
    for source, count in summary.get('source_distribution', {}).items():
        lines.append(f"- {source}: {count}")
    lines.append("")
    
    # 高频法条
    lines.append("## 高频适用法条")
    for article, count in summary.get('top_law_articles', [])[:5]:
        lines.append(f"- {article} ({count}次)")
    lines.append("")
    
    # 详细结果
    lines.append("## 推荐文档")
    lines.append("")
    
    for i, doc in enumerate(result['results'][:10], 1):
        lines.append(f"### {i}. {doc['title']}")
        lines.append(f"- **来源**: {doc['source']}")
        lines.append(f"- **类型**: {doc['doc_type']}")
        lines.append(f"- **法院**: {doc.get('court', 'N/A')}")
        lines.append(f"- **日期**: {doc.get('publish_date', 'N/A')}")
        lines.append(f"- **质量分**: {doc['final_score']}")
        lines.append(f"- **链接**: {doc['url']}")
        lines.append("")
    
    return "\n".join(lines)


if __name__ == '__main__':
    main()
