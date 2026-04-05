# 白泽平台 Memory System 设计文档

> **参考来源**: deer-flow Memory System  
> **设计理念**: 分层记忆、置信度管理、防抖更新、智能注入

---

## 1. 系统架构概览

```
┌─────────────────────────────────────────────────────────────┐
│                    白泽平台 Memory System                    │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │ User Context│  │   History   │  │       Facts         │ │
│  ├─────────────┤  ├─────────────┤  ├─────────────────────┤ │
│  │ workContext │  │recentMonths │  │ • 离散事实存储      │ │
│  │personalCtx  │  │earlierCtx   │  │ • 置信度管理        │ │
│  │ topOfMind   │  │longTermBg   │  │ • 分类标签          │ │
│  └─────────────┘  └─────────────┘  └─────────────────────┘ │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │ UpdateQueue │  │   Updater   │  │   Prompt Injector   │ │
│  │  (Debounce) │  │  (LLM驱动)  │  │   (系统提示注入)    │ │
│  └─────────────┘  └─────────────┘  └─────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. User Context 结构设计

### 2.1 三层上下文模型

| 层级 | 字段 | 用途 | 更新频率 | 长度建议 |
|------|------|------|----------|----------|
| **工作层** | `workContext` | 职业角色、公司、主要项目、技术栈 | 中 | 2-3句话 |
| **个人层** | `personalContext` | 语言、沟通偏好、个人兴趣 | 低 | 1-2句话 |
| **当前焦点** | `topOfMind` | 多个并行关注点和优先级 | 高 | 3-5句话 |

### 2.2 结构定义

```typescript
interface UserContext {
  workContext: {
    summary: string;      // 示例："张律师是拥有1000万+粉丝的自媒体人，专注于法律知识科普，使用LangGraph开发AI Agent"
    updatedAt: string;    // ISO 8601 UTC
  };
  personalContext: {
    summary: string;      // 示例："使用中英文双语，沟通风格直接务实，偏好结构化输出"
    updatedAt: string;
  };
  topOfMind: {
    summary: string;      // 示例："1) 开发白泽平台Memory系统；2) 筹备第九章币融资方案；3) 优化律师助手Agent的提示词"
    updatedAt: string;
  };
}
```

### 2.3 更新策略

- **workContext**: 当用户提及工作变动、新项目、技术栈调整时更新
- **personalContext**: 较少变动，仅在用户明确提及偏好变化时更新
- **topOfMind**: 高频更新，整合新的关注点，移除已完成/放弃的事项，保持3-5个并行主题

---

## 3. Facts 存储设计

### 3.1 事实结构

```typescript
interface Fact {
  id: string;              // 格式：fact_xxxxxxxx (8位hex)
  content: string;         // 事实内容，要求具体、可量化
  category: FactCategory;  // 分类标签
  confidence: number;      // 置信度 0.0-1.0
  createdAt: string;       // ISO 8601 UTC
  source: string;          // 来源对话ID
  sourceError?: string;    // 仅correction类型使用：记录之前犯的错误
}

type FactCategory = 
  | "preference"   // 偏好：工具、风格、方法的选择
  | "knowledge"    // 知识：专业技能、掌握的技术
  | "context"      // 上下文：背景信息、职位、项目
  | "behavior"     // 行为：工作模式、沟通习惯
  | "goal"         // 目标：学习目标、项目愿景
  | "correction";  // 纠正：用户明确纠正过的错误
```

### 3.2 置信度分级

| 范围 | 级别 | 含义 | 示例 |
|------|------|------|------|
| 0.9-1.0 | 高置信 | 用户明确陈述 | "我是Python开发者" |
| 0.7-0.8 | 中高置信 | 强烈暗示 | 用户多次使用React |
| 0.5-0.6 | 中等置信 | 推断模式 | 用户偏好早晨开会 |
| <0.5 | 低置信 | 应丢弃 | 模糊猜测 |

**配置阈值**: `fact_confidence_threshold = 0.5` （低于此值的事实不存储）

### 3.3 分类说明

| 分类 | 描述 | 示例 |
|------|------|------|
| `preference` | 用户的偏好和厌恶 | "偏好Markdown格式输出"、"不喜欢冗长解释" |
| `knowledge` | 用户的知识和技能 | "精通Python异步编程"、"熟悉LangGraph框架" |
| `context` | 背景上下文信息 | "在律所工作"、"负责公众号内容运营" |
| `behavior` | 行为模式和习惯 | "习惯先给大框架再细化"、"喜欢深夜工作" |
| `goal` | 目标和愿景 | "计划开发AI法律助手"、"目标Q3完成MVP" |
| `correction` | 错误纠正（高优先级） | "不要用函数调用方式，用direct模式" |

### 3.4 事实去重与淘汰

- **去重**: 基于 content 的归一化字符串进行去重
- **容量限制**: `max_facts = 100`（可配置）
- **淘汰策略**: 按置信度排序，超出容量时丢弃低置信度事实
- **过期检查**: LLM定期评估并建议删除过时事实

---

## 4. 记忆更新队列（Debounce 机制）

### 4.1 架构设计

```
对话结束 ──► [加入队列] ──► 等待debounce_seconds ──► [批量处理] ──► LLM更新
                              │                         │
                              ▼                         ▼
                         新对话到达                 逐个处理线程
                         (重置计时器)               生成记忆更新
```

### 4.2 核心实现

```python
class MemoryUpdateQueue:
    def __init__(self):
        self._queue: list[ConversationContext] = []
        self._timer: threading.Timer | None = None
        self._debounce_seconds = 30  # 可配置

    def add(self, thread_id: str, messages: list):
        # 相同thread_id的对话会被替换为最新
        # 重置防抖计时器
        pass

    def _process_queue(self):
        # 批量处理所有待更新对话
        # 逐个调用MemoryUpdater
        pass
```

### 4.3 配置参数

```yaml
memory:
  enabled: true
  debounce_seconds: 30        # 防抖等待时间
  max_facts: 100              # 最大事实数量
  fact_confidence_threshold: 0.5  # 最小置信度阈值
  model_name: "kimi-k2.5"     # 用于记忆更新的模型
```

### 4.4 特性

- **防抖机制**: 避免高频对话触发过多LLM调用
- **批量处理**: 同一窗口内的多个对话合并处理
- **线程安全**: 使用 threading.Lock 保护队列操作
- **强制刷新**: 支持 `flush()` 方法立即处理（用于优雅关闭）

---

## 5. 记忆注入系统提示词

### 5.1 注入格式

系统提示词中通过特定占位符注入记忆：

```
[SYSTEM PROMPT TEMPLATE]

你是白泽，一位专业的AI助手...

## 用户记忆

{memory_injection}

## 当前对话
...
```

### 5.2 格式化输出

`format_memory_for_injection(memory_data, max_tokens=2000)` 输出格式：

```
User Context:
- Work: 张律师是拥有1000万+粉丝的自媒体人，专注于法律知识科普，使用LangGraph开发AI Agent
- Personal: 使用中英文双语，沟通风格直接务实，偏好结构化输出
- Current Focus: 1) 开发白泽平台Memory系统；2) 筹备第九章币融资方案；3) 优化律师助手Agent的提示词

History:
- Recent: 近期主要在设计Agent架构，研究了deer-flow的记忆系统实现，同时推进多个商业文档的编写
- Earlier: 之前专注于法律知识内容创作，建立了完整的自媒体运营体系
- Background: 资深律师，技术爱好者，善于将法律专业知识与AI技术结合

Facts:
- [preference | 0.95] 偏好Markdown格式输出
- [knowledge | 0.92] 精通Python异步编程和LangGraph框架
- [context | 0.90] 在律所工作，负责公众号和抖音内容运营
- [behavior | 0.85] 习惯先给大框架再细化
- [goal | 0.88] 计划开发AI法律助手
- [correction | 0.98] 不要用函数调用方式，用direct模式 (避免: 错误的function call实现)
```

### 5.3 处理逻辑

1. **token 计算**: 使用 tiktoken 精确计算token数量
2. **事实排序**: 按置信度降序排列
3. **动态截断**: 在 max_tokens 限制内尽可能多地包含事实
4. **优先级**: User Context > History > Facts（低置信度事实先被截断）

### 5.4 代码示例

```python
def format_memory_for_injection(
    memory_data: dict[str, Any], 
    max_tokens: int = 2000
) -> str:
    sections = []
    
    # 1. 格式化 User Context
    user_data = memory_data.get("user", {})
    # ... 拼接 workContext, personalContext, topOfMind
    
    # 2. 格式化 History
    history_data = memory_data.get("history", {})
    # ... 拼接 recentMonths, earlierContext, longTermBackground
    
    # 3. 格式化 Facts（按置信度排序）
    facts = memory_data.get("facts", [])
    ranked_facts = sorted(
        facts, 
        key=lambda f: f.get("confidence", 0), 
        reverse=True
    )
    
    # 4. 在token限制内添加事实
    fact_lines = []
    for fact in ranked_facts:
        line = f"- [{category} | {confidence:.2f}] {content}"
        if fits_in_token_budget(line):
            fact_lines.append(line)
        else:
            break
    
    return "\n\n".join(sections)
```

---

## 6. LLM 记忆更新流程

### 6.1 更新触发条件

- 对话自然结束（用户无新消息超过 debounce_seconds）
- 用户明确说"记住这个"
- 检测到纠正信号（用户说"不对"、"错了"等）

### 6.2 提示词模板

```
You are a memory management system...

Current Memory State:
{current_memory}

New Conversation to Process:
{conversation}

Instructions:
1. Analyze the conversation for important information
2. Extract relevant facts with specific details
3. Update memory sections as needed

Structured Reflection:
1. Error/Retry Detection: 是否遇到错误/重试？
2. User Correction Detection: 用户是否纠正了Agent？
3. Project Constraint Discovery: 是否发现项目约束？

Output Format (JSON):
{
  "user": {
    "workContext": { "summary": "...", "shouldUpdate": true/false },
    "personalContext": { "summary": "...", "shouldUpdate": true/false },
    "topOfMind": { "summary": "...", "shouldUpdate": true/false }
  },
  "history": {
    "recentMonths": { "summary": "...", "shouldUpdate": true/false },
    "earlierContext": { "summary": "...", "shouldUpdate": true/false },
    "longTermBackground": { "summary": "...", "shouldUpdate": true/false }
  },
  "newFacts": [
    { "content": "...", "category": "...", "confidence": 0.0-1.0, "sourceError": "..." }
  ],
  "factsToRemove": ["fact_id_1", "fact_id_2"]
}
```

### 6.3 纠正检测增强

当检测到用户纠正时：
- 新事实的 `category` 设为 `"correction"`
- `confidence` 设为 `>= 0.95`
- 可选 `sourceError` 字段记录错误做法

---

## 7. 存储层设计

### 7.1 接口定义

```python
class MemoryStorage(ABC):
    @abstractmethod
    def load(self, agent_name: str | None = None) -> dict[str, Any]:
        """加载记忆数据"""
        pass

    @abstractmethod
    def save(self, memory_data: dict, agent_name: str | None = None) -> bool:
        """保存记忆数据"""
        pass
```

### 7.2 文件存储实现（默认）

- **全局记忆**: `~/.baize/memory.json`
- **Agent专属记忆**: `~/.baize/agents/{agent_name}/memory.json`
- **原子写入**: 使用临时文件 + replace 操作保证原子性
- **缓存机制**: 基于文件mtime的读取缓存

### 7.3 文件示例

```json
{
  "version": "1.0",
  "lastUpdated": "2026-04-05T12:26:00Z",
  "user": {
    "workContext": {
      "summary": "张律师是拥有1000万+粉丝的自媒体人，专注于法律知识科普",
      "updatedAt": "2026-04-05T10:00:00Z"
    },
    "personalContext": {
      "summary": "使用中文，沟通风格直接，偏好Markdown输出",
      "updatedAt": "2026-04-01T08:00:00Z"
    },
    "topOfMind": {
      "summary": "1) 设计白泽Memory系统；2) 第九章币融资方案；3) 律师助手Agent优化",
      "updatedAt": "2026-04-05T12:00:00Z"
    }
  },
  "facts": [
    {
      "id": "fact_a1b2c3d4",
      "content": "偏好Markdown格式输出",
      "category": "preference",
      "confidence": 0.95,
      "createdAt": "2026-04-05T10:00:00Z",
      "source": "thread_12345"
    },
    {
      "id": "fact_e5f6g7h8",
      "content": "不要用函数调用方式，用direct模式",
      "category": "correction",
      "confidence": 0.98,
      "createdAt": "2026-04-05T11:30:00Z",
      "source": "thread_12345",
      "sourceError": "错误的function call实现"
    }
  ]
}
```

---

## 8. 与 deer-flow 的差异

| 特性 | deer-flow | 白泽平台 |
|------|-----------|----------|
| 历史分层 | recentMonths/earlierContext/longTermBackground | 可选简化版 |
| 纠正处理 | 基础支持 | 增强sourceError追踪 |
| Agent隔离 | 支持per-agent记忆 | 支持，默认全局 |
| 存储后端 | 文件存储 | 文件存储，可扩展 |
| 更新触发 | 对话结束debounce | 相同 |
| Token计算 | tiktoken | tiktoken |

---

## 9. 未来扩展

1. **向量检索**: 对facts建立向量索引，支持语义检索
2. **时间衰减**: 引入事实的时间衰减因子
3. **多用户**: 支持用户级别的记忆隔离
4. **云端同步**: 记忆数据云端备份与同步
5. **记忆可视化**: Web界面查看和管理记忆

---

## 10. 关键设计原则

1. **分层存储**: 摘要 + 离散事实，兼顾上下文和细节
2. **置信度管理**: 每个事实都有可信度评分
3. **防抖更新**: 避免频繁调用LLM进行记忆更新
4. **智能注入**: 根据token预算动态调整注入内容
5. **纠正优先**: 用户纠正的事实高置信度存储，避免重复犯错
