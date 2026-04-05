#!/usr/bin/env python3
"""
法律数据源适配器

为不同法律数据源提供统一的接口：
- 裁判文书网 (Wenshu)
- 法信 (Faxin)
- 北大法宝 (Pkulaw)
- 法律法规数据库 (LawDatabase)

适配器模式：统一接口，隐藏各数据源的差异
"""

import json
import random
import re
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple


# =============================================================================
# 基类定义
# =============================================================================

class LegalDataAdapter(ABC):
    """法律数据源适配器基类"""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.name = "base"
    
    @abstractmethod
    def search(self, query) -> List[Any]:
        """执行搜索"""
        pass
    
    @abstractmethod
    def get_document(self, doc_id: str) -> Optional[Any]:
        """获取单个文档"""
        pass
    
    def _generate_doc_id(self, prefix: str = "doc") -> str:
        """生成唯一文档ID"""
        return f"{prefix}_{uuid.uuid4().hex[:12]}"


# =============================================================================
# 裁判文书网适配器
# =============================================================================

class WenshuAdapter(LegalDataAdapter):
    """
    裁判文书网适配器
    
    中国裁判文书网官方 API 适配
    文档类型：刑事、民事、行政、赔偿、执行
    """
    
    def __init__(self, api_key: Optional[str] = None):
        super().__init__(api_key)
        self.name = "wenshu"
        self.base_url = "https://wenshu.court.gov.cn/api"
    
    def search(self, query) -> List[Any]:
        """搜索裁判文书"""
        # 模拟搜索结果 - 实际项目中调用真实 API
        results = []
        
        # 根据查询关键词生成模拟结果
        keywords = query.keywords
        
        # 案件类型映射
        case_types = {
            "刑事": ["盗窃罪", "故意伤害罪", "诈骗罪", "危险驾驶罪"],
            "民事": ["合同纠纷", "侵权责任", "婚姻家庭", "劳动争议"],
            "行政": ["行政处罚", "行政许可", "行政强制"],
            "执行": ["财产执行", "行为执行"],
        }
        
        # 法院列表
        courts = [
            "最高人民法院",
            "北京市高级人民法院", "北京市第一中级人民法院",
            "上海市高级人民法院", "上海市第二中级人民法院",
            "广东省高级人民法院", "深圳市中级人民法院",
            "浙江省高级人民法院", "杭州市中级人民法院",
        ]
        
        # 生成模拟结果
        for i in range(min(query.page_size, 15)):
            case_type = random.choice(list(case_types.keys()))
            specific_type = random.choice(case_types[case_type])
            court = random.choice(courts)
            
            # 生成案号
            year = random.randint(2020, 2024)
            case_no = f"({year})京{random.choice(['01', '02', '03'])}民初{random.randint(1000, 9999)}号"
            
            doc = self._create_document(
                title=f"{specific_type}一审民事判决书",
                content=f"本院认为，关于{keywords}的问题...",
                court=court,
                case_number=case_no,
                case_type=case_type,
                judges=[f"张{random.choice(['三', '四', '五'])}法官", f"李{random.choice(['明', '华', '强'])}法官"],
                parties=["原告某某公司", "被告某某个人"],
                law_articles=[f"《民法典》第{random.randint(100, 999)}条", f"《民事诉讼法》第{random.randint(50, 200)}条"],
                keywords=[keywords, specific_type, case_type],
                publish_date=self._random_date(2020, 2024),
            )
            results.append(doc)
        
        return results
    
    def get_document(self, doc_id: str) -> Optional[Any]:
        """获取单个裁判文书详情"""
        # 实际项目中调用 API 获取详情
        return None
    
    def _create_document(self, **kwargs) -> Any:
        """创建文档对象"""
        from legal_research_engine import LegalDocument
        
        return LegalDocument(
            doc_id=self._generate_doc_id("wenshu"),
            doc_type="judgment",
            source=self.name,
            url=f"https://wenshu.court.gov.cn/website/wenshu/{uuid.uuid4().hex}",
            **kwargs
        )
    
    def _random_date(self, start_year: int, end_year: int) -> str:
        """生成随机日期"""
        start = datetime(start_year, 1, 1)
        end = datetime(end_year, 12, 31)
        days = random.randint(0, (end - start).days)
        return (start + timedelta(days=days)).strftime("%Y-%m-%d")


# =============================================================================
# 法信适配器
# =============================================================================

class FaxinAdapter(LegalDataAdapter):
    """
    法信适配器
    
    法信平台 API 适配
    特点：法院系统广泛使用，案例、法规、知识库整合
    """
    
    def __init__(self, api_key: Optional[str] = None):
        super().__init__(api_key)
        self.name = "faxin"
        self.base_url = "https://api.faxin.cn/v1"
    
    def search(self, query) -> List[Any]:
        """搜索法信数据库"""
        results = []
        keywords = query.keywords
        
        # 法信特有：知识元和案例结合
        content_types = ["案例", "法规", "知识", "观点", "图书"]
        
        for i in range(min(query.page_size // 2, 10)):
            content_type = random.choice(content_types)
            
            if content_type == "案例":
                doc = self._create_case_document(keywords)
            elif content_type == "法规":
                doc = self._create_regulation_document(keywords)
            else:
                doc = self._create_knowledge_document(keywords, content_type)
            
            results.append(doc)
        
        return results
    
    def get_document(self, doc_id: str) -> Optional[Any]:
        """获取法信文档详情"""
        return None
    
    def _create_case_document(self, keywords: str) -> Any:
        """创建案例文档"""
        from legal_research_engine import LegalDocument
        
        return LegalDocument(
            doc_id=self._generate_doc_id("faxin"),
            title=f"{keywords}相关案例评析",
            content=f"本案涉及{keywords}的法律适用问题...",
            doc_type="case",
            source=self.name,
            url=f"https://www.faxin.cn/case/{uuid.uuid4().hex[:16]}",
            court=random.choice(["北京市海淀区人民法院", "上海市浦东新区人民法院"]),
            case_type=random.choice(["民事", "刑事", "行政"]),
            law_articles=[f"《合同法》第{random.randint(1, 100)}条"],
            keywords=[keywords, "案例分析"],
            publish_date=self._random_date(2021, 2024),
        )
    
    def _create_regulation_document(self, keywords: str) -> Any:
        """创建法规文档"""
        from legal_research_engine import LegalDocument
        
        regulations = [
            "最高人民法院关于...的解释",
            "某某条例实施细则",
            "地方性法规汇编",
        ]
        
        return LegalDocument(
            doc_id=self._generate_doc_id("faxin"),
            title=random.choice(regulations),
            content=f"本规定适用于{keywords}的情形...",
            doc_type="regulation",
            source=self.name,
            url=f"https://www.faxin.cn/regulation/{uuid.uuid4().hex[:16]}",
            law_articles=[f"相关条款第{random.randint(1, 50)}条"],
            keywords=[keywords, "法规"],
            publish_date=self._random_date(2019, 2024),
        )
    
    def _create_knowledge_document(self, keywords: str, content_type: str) -> Any:
        """创建知识文档"""
        from legal_research_engine import LegalDocument
        
        return LegalDocument(
            doc_id=self._generate_doc_id("faxin"),
            title=f"{keywords}的{content_type}解读",
            content=f"从{content_type}角度分析{keywords}...",
            doc_type="article",
            source=self.name,
            url=f"https://www.faxin.cn/knowledge/{uuid.uuid4().hex[:16]}",
            keywords=[keywords, content_type],
            publish_date=self._random_date(2022, 2024),
        )
    
    def _random_date(self, start_year: int, end_year: int) -> str:
        """生成随机日期"""
        start = datetime(start_year, 1, 1)
        end = datetime(end_year, 12, 31)
        days = random.randint(0, (end - start).days)
        return (start + timedelta(days=days)).strftime("%Y-%m-%d")


# =============================================================================
# 北大法宝适配器
# =============================================================================

class PkulawAdapter(LegalDataAdapter):
    """
    北大法宝适配器
    
    北大法宝 API 适配
    特点：法律法规全面，历史沿革清晰
    """
    
    def __init__(self, api_key: Optional[str] = None):
        super().__init__(api_key)
        self.name = "pkulaw"
        self.base_url = "https://api.pkulaw.com/v1"
    
    def search(self, query) -> List[Any]:
        """搜索北大法宝"""
        results = []
        keywords = query.keywords
        
        # 北大法宝特有：法律法规 + 司法案例 + 法学期刊
        db_types = ["法律法规", "司法案例", "法学期刊", "专题参考"]
        
        for i in range(min(query.page_size // 2, 12)):
            db_type = random.choice(db_types)
            
            if db_type == "法律法规":
                doc = self._create_law_document(keywords)
            elif db_type == "司法案例":
                doc = self._create_judicial_case(keywords)
            elif db_type == "法学期刊":
                doc = self._create_journal_article(keywords)
            else:
                doc = self._create_reference_document(keywords)
            
            results.append(doc)
        
        return results
    
    def get_document(self, doc_id: str) -> Optional[Any]:
        """获取北大法宝文档详情"""
        return None
    
    def _create_law_document(self, keywords: str) -> Any:
        """创建法律法规文档"""
        from legal_research_engine import LegalDocument
        
        laws = [
            "中华人民共和国民法典",
            "中华人民共和国刑法",
            "中华人民共和国民事诉讼法",
            "中华人民共和国刑事诉讼法",
            "中华人民共和国行政诉讼法",
        ]
        
        law_name = random.choice(laws)
        
        return LegalDocument(
            doc_id=self._generate_doc_id("pkulaw"),
            title=f"{law_name}",
            content=f"本法涉及{keywords}的相关规定如下...",
            doc_type="law",
            source=self.name,
            url=f"https://www.pkulaw.com/law/{uuid.uuid4().hex[:16]}",
            law_articles=[f"第{random.randint(1, 200)}条"],
            keywords=[keywords, law_name],
            publish_date=random.choice(["2020-05-28", "2021-01-01", "2018-10-26"]),
        )
    
    def _create_judicial_case(self, keywords: str) -> Any:
        """创建司法案例文档"""
        from legal_research_engine import LegalDocument
        
        return LegalDocument(
            doc_id=self._generate_doc_id("pkulaw"),
            title=f"{keywords}指导案例第{random.randint(1, 200)}号",
            content=f"【裁判要点】{keywords}的认定标准...",
            doc_type="judgment",
            source=self.name,
            url=f"https://www.pkulaw.com/case/{uuid.uuid4().hex[:16]}",
            court="最高人民法院",
            case_type="民事",
            law_articles=[f"《民法典》第{random.randint(100, 999)}条"],
            keywords=[keywords, "指导案例"],
            publish_date=self._random_date(2019, 2024),
        )
    
    def _create_journal_article(self, keywords: str) -> Any:
        """创建法学期刊文章"""
        from legal_research_engine import LegalDocument
        
        journals = [
            "中国法学", "法学研究", "中外法学", "政法论坛",
            "现代法学", "法学", "法制与社会发展"
        ]
        
        return LegalDocument(
            doc_id=self._generate_doc_id("pkulaw"),
            title=f"论{keywords}的法律适用",
            content=f"【摘要】{keywords}是司法实践中的热点问题...",
            doc_type="article",
            source=self.name,
            url=f"https://www.pkulaw.com/journal/{uuid.uuid4().hex[:16]}",
            keywords=[keywords, "学术研究"],
            publish_date=self._random_date(2020, 2024),
        )
    
    def _create_reference_document(self, keywords: str) -> Any:
        """创建专题参考文档"""
        from legal_research_engine import LegalDocument
        
        return LegalDocument(
            doc_id=self._generate_doc_id("pkulaw"),
            title=f"{keywords}司法解释理解与适用",
            content=f"一、{keywords}的立法背景...",
            doc_type="interpretation",
            source=self.name,
            url=f"https://www.pkulaw.com/reference/{uuid.uuid4().hex[:16]}",
            law_articles=[f"司法解释第{random.randint(1, 50)}条"],
            keywords=[keywords, "司法解释"],
            publish_date=self._random_date(2020, 2024),
        )
    
    def _random_date(self, start_year: int, end_year: int) -> str:
        """生成随机日期"""
        start = datetime(start_year, 1, 1)
        end = datetime(end_year, 12, 31)
        days = random.randint(0, (end - start).days)
        return (start + timedelta(days=days)).strftime("%Y-%m-%d")


# =============================================================================
# 法律法规数据库适配器
# =============================================================================

class LawDatabaseAdapter(LegalDataAdapter):
    """
    法律法规数据库适配器
    
    国家法律法规数据库 API 适配
    特点：官方权威，包含现行有效、已废止等状态标注
    """
    
    def __init__(self, api_key: Optional[str] = None):
        super().__init__(api_key)
        self.name = "lawdb"
        self.base_url = "https://flk.npc.gov.cn/api/v1"
    
    def search(self, query) -> List[Any]:
        """搜索法律法规数据库"""
        results = []
        keywords = query.keywords
        
        # 法律状态
        statuses = ["现行有效", "已废止", "部分失效", "尚未生效"]
        
        # 法律层级
        levels = ["宪法", "法律", "行政法规", "地方性法规", "部门规章", "司法解释"]
        
        for i in range(min(query.page_size // 3, 8)):
            level = random.choice(levels)
            status = random.choice(statuses)
            
            doc = self._create_document(keywords, level, status)
            results.append(doc)
        
        return results
    
    def get_document(self, doc_id: str) -> Optional[Any]:
        """获取法律法规详情"""
        return None
    
    def _create_document(self, keywords: str, level: str, status: str) -> Any:
        """创建法律法规文档"""
        from legal_research_engine import LegalDocument
        
        # 根据层级生成标题
        if level == "宪法":
            title = "中华人民共和国宪法"
            doc_type = "law"
        elif level == "法律":
            laws = ["民法典", "刑法", "公司法", "劳动合同法", "消费者权益保护法"]
            title = f"中华人民共和国{random.choice(laws)}"
            doc_type = "law"
        elif level == "行政法规":
            title = f"{keywords}条例"
            doc_type = "regulation"
        elif level == "司法解释":
            title = f"最高人民法院关于{keywords}的解释"
            doc_type = "interpretation"
        else:
            title = f"关于{keywords}的{level}"
            doc_type = "regulation"
        
        # 发布日期（根据状态推算）
        if status == "现行有效":
            pub_date = self._random_date(2018, 2024)
        elif status == "已废止":
            pub_date = self._random_date(2000, 2018)
        else:
            pub_date = self._random_date(2015, 2024)
        
        return LegalDocument(
            doc_id=self._generate_doc_id("lawdb"),
            title=title,
            content=f"【{status}】【{level}】本文规范{keywords}的相关事项...",
            doc_type=doc_type,
            source=self.name,
            url=f"https://flk.npc.gov.cn/detail/{uuid.uuid4().hex[:16]}",
            law_articles=[f"第{random.randint(1, 100)}条"] if doc_type in ["law", "regulation"] else [],
            keywords=[keywords, level, status],
            publish_date=pub_date,
        )
    
    def _random_date(self, start_year: int, end_year: int) -> str:
        """生成随机日期"""
        start = datetime(start_year, 1, 1)
        end = datetime(end_year, 12, 31)
        days = random.randint(0, (end - start).days)
        return (start + timedelta(days=days)).strftime("%Y-%m-%d")


# =============================================================================
# 适配器工厂
# =============================================================================

def create_adapter(source_name: str, api_key: Optional[str] = None) -> LegalDataAdapter:
    """
    创建适配器工厂函数
    
    Args:
        source_name: 数据源名称
        api_key: API 密钥
        
    Returns:
        适配器实例
    """
    adapters = {
        'wenshu': WenshuAdapter,
        'faxin': FaxinAdapter,
        'pkulaw': PkulawAdapter,
        'lawdb': LawDatabaseAdapter,
    }
    
    adapter_class = adapters.get(source_name)
    if not adapter_class:
        raise ValueError(f"Unknown source: {source_name}")
    
    return adapter_class(api_key)


# =============================================================================
# 测试入口
# =============================================================================

if __name__ == '__main__':
    # 简单测试
    print("测试法律数据源适配器")
    print("=" * 50)
    
    # 测试裁判文书网
    wenshu = WenshuAdapter()
    print(f"\n裁判文书网适配器: {wenshu.name}")
    
    # 测试法信
    faxin = FaxinAdapter()
    print(f"法信适配器: {faxin.name}")
    
    # 测试北大法宝
    pkulaw = PkulawAdapter()
    print(f"北大法宝适配器: {pkulaw.name}")
    
    # 测试法律法规库
    lawdb = LawDatabaseAdapter()
    print(f"法律法规库适配器: {lawdb.name}")
    
    print("\n适配器测试完成")
