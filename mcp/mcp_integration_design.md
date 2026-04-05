# 白泽平台 MCP 协议集成设计方案

## 1. 概述

本文档描述白泽平台的 MCP (Model Context Protocol) 协议集成设计方案，参考 deer-flow 的 MCP Integration 实现。

### 设计目标
- **多协议支持**: 支持 stdio、SSE、HTTP 三种传输协议
- **多服务器管理**: 统一管理多个 MCP Server
- **懒加载机制**: 按需加载 MCP 工具，减少启动开销
- **缓存失效**: 基于配置文件 mtime 的缓存失效机制
- **工具动态发现**: 运行时动态加载和更新工具

---

## 2. 配置格式设计

### 2.1 配置文件结构

配置文件采用 YAML 格式（`mcp_config.yaml`），支持环境变量注入。

```yaml
# MCP 服务器配置
mcp_servers:
  # stdio 类型示例 - 本地命令启动
  filesystem:
    enabled: true
    type: stdio
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
    env:
      NODE_ENV: production
    description: 文件系统访问工具
  
  # SSE 类型示例 - 服务器推送事件
  remote-sse:
    enabled: true
    type: sse
    url: http://localhost:3000/sse
    headers:
      X-API-Key: $REMOTE_API_KEY
    oauth:
      enabled: true
      token_url: https://auth.example.com/oauth/token
      grant_type: client_credentials
      client_id: $CLIENT_ID
      client_secret: $CLIENT_SECRET
      scope: mcp:read mcp:write
    description: 远程 SSE MCP 服务
  
  # HTTP 类型示例 - HTTP API 调用
  remote-http:
    enabled: true
    type: http
    url: https://api.example.com/mcp
    headers:
      Authorization: Bearer $API_TOKEN
    description: 远程 HTTP MCP 服务

# Skill 状态配置（可选）
skills:
  web_search:
    enabled: true
  image_generation:
    enabled: false
```

### 2.2 配置字段详解

#### McpServerConfig

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| enabled | bool | 否 | true | 是否启用该服务器 |
| type | str | 否 | stdio | 传输类型: stdio/sse/http |
| command | str | 条件 | - | stdio 类型时必填，启动命令 |
| args | list | 否 | [] | stdio 类型时，命令参数 |
| env | dict | 否 | {} | 环境变量配置 |
| url | str | 条件 | - | sse/http 类型时必填，服务端点 |
| headers | dict | 否 | {} | HTTP 请求头 |
| oauth | McpOAuthConfig | 否 | - | OAuth 认证配置 |
| description | str | 否 | "" | 服务器描述 |

#### McpOAuthConfig (HTTP/SSE 专用)

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| enabled | bool | 否 | true | 是否启用 OAuth |
| token_url | str | 是 | - | OAuth Token 端点 |
| grant_type | str | 否 | client_credentials | 授权类型 |
| client_id | str | 条件 | - | 客户端 ID |
| client_secret | str | 条件 | - | 客户端密钥 |
| refresh_token | str | 条件 | - | refresh_token 授权时必填 |
| scope | str | 否 | - | 授权范围 |
| audience | str | 否 | - | 受众标识 |
| token_field | str | 否 | access_token | Token 字段名 |
| token_type_field | str | 否 | token_type | Token 类型字段名 |
| expires_in_field | str | 否 | expires_in | 过期时间字段名 |
| default_token_type | str | 否 | Bearer | 默认 Token 类型 |
| refresh_skew_seconds | int | 否 | 60 | 提前刷新秒数 |
| extra_token_params | dict | 否 | {} | 额外 Token 请求参数 |

### 2.3 环境变量注入

支持 `$VAR_NAME` 语法在配置中引用环境变量：

```yaml
servers:
  api:
    type: http
    url: https://api.example.com
    headers:
      Authorization: Bearer $API_TOKEN  # 从环境变量读取
```

环境变量解析规则：
- 以 `$` 开头的值视为环境变量引用
- 未定义的变量解析为空字符串
- 支持递归解析嵌套结构

---

## 3. MultiServerMCPClient 设计

### 3.1 架构概述

```
┌─────────────────────────────────────────────────────────┐
│                    MultiServerMCPClient                  │
├─────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────┐  │
│  │ MCP Server  │  │ MCP Server  │  │   MCP Server    │  │
│  │  (stdio)    │  │   (sse)     │  │    (http)       │  │
│  │             │  │             │  │                 │  │
│  │ filesystem  │  │ remote-sse  │  │   remote-http   │  │
│  └──────┬──────┘  └──────┬──────┘  └────────┬────────┘  │
│         │                │                  │           │
│         └────────────────┼──────────────────┘           │
│                          ▼                              │
│                ┌─────────────────┐                      │
│                │   Tool Registry │                      │
│                │                 │                      │
│                │  - tool1/fs     │                      │
│                │  - tool2/sse    │                      │
│                │  - tool3/http   │                      │
│                └─────────────────┘                      │
└─────────────────────────────────────────────────────────┘
```

### 3.2 核心组件

#### 3.2.1 MCPClient (基础客户端)

```python
class MCPClient:
    """单个 MCP Server 的客户端封装"""
    
    def __init__(self, server_name: str, config: McpServerConfig):
        self.server_name = server_name
        self.config = config
        self.session: ClientSession | None = None
        
    async def connect(self) -> None:
        """建立连接"""
        if self.config.type == "stdio":
            await self._connect_stdio()
        elif self.config.type in ("sse", "http"):
            await self._connect_http()
            
    async def list_tools(self) -> list[Tool]:
        """获取工具列表"""
        if not self.session:
            raise RuntimeError("Not connected")
        return await self.session.list_tools()
        
    async def invoke_tool(self, tool_name: str, args: dict) -> Any:
        """调用工具"""
        if not self.session:
            raise RuntimeError("Not connected")
        return await self.session.call_tool(tool_name, args)
```

#### 3.2.2 MultiServerMCPClient (多服务器管理)

```python
class MultiServerMCPClient:
    """管理多个 MCP Server 的客户端"""
    
    def __init__(
        self,
        servers_config: dict[str, McpServerConfig],
        tool_interceptors: list[Callable] | None = None,
        tool_name_prefix: bool = True
    ):
        self.servers_config = servers_config
        self.tool_interceptors = tool_interceptors or []
        self.tool_name_prefix = tool_name_prefix
        self._clients: dict[str, MCPClient] = {}
        self._tools: dict[str, BaseTool] = {}
        
    async def initialize(self) -> None:
        """初始化所有启用的服务器连接"""
        for name, config in self.servers_config.items():
            if not config.enabled:
                continue
            client = MCPClient(name, config)
            await client.connect()
            self._clients[name] = client
            
    async def get_tools(self) -> list[BaseTool]:
        """获取所有服务器的工具"""
        all_tools = []
        for server_name, client in self._clients.items():
            tools = await client.list_tools()
            for tool in tools:
                # 添加服务器前缀避免命名冲突
                if self.tool_name_prefix:
                    tool.name = f"{server_name}/{tool.name}"
                all_tools.append(tool)
        return all_tools
        
    async def close(self) -> None:
        """关闭所有连接"""
        for client in self._clients.values():
            await client.close()
```

### 3.3 服务器参数构建

```python
def build_server_params(server_name: str, config: McpServerConfig) -> dict[str, Any]:
    """构建服务器连接参数"""
    transport_type = config.type or "stdio"
    params: dict[str, Any] = {"transport": transport_type}
    
    if transport_type == "stdio":
        if not config.command:
            raise ValueError(f"stdio server '{server_name}' requires 'command'")
        params["command"] = config.command
        params["args"] = config.args or []
        if config.env:
            params["env"] = config.env
            
    elif transport_type in ("sse", "http"):
        if not config.url:
            raise ValueError(f"{transport_type} server '{server_name}' requires 'url'")
        params["url"] = config.url
        if config.headers:
            params["headers"] = config.headers
    else:
        raise ValueError(f"Unsupported transport type: {transport_type}")
        
    return params
```

---

## 4. 懒加载与缓存机制

### 4.1 懒加载设计

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   首次请求   │────▶│ 检查缓存状态 │────▶│ 未初始化/失效 │
└─────────────┘     └─────────────┘     └──────┬──────┘
                                                │
                                                ▼
                                        ┌─────────────┐
                                        │  初始化连接  │
                                        │ 加载工具    │
                                        │ 更新缓存    │
                                        └──────┬──────┘
                                               │
                                               ▼
                                        ┌─────────────┐
                                        │  返回工具列表 │
                                        └─────────────┘
```

### 4.2 缓存管理器

```python
class MCPToolsCache:
    """MCP 工具缓存管理器"""
    
    def __init__(self):
        self._tools: list[BaseTool] | None = None
        self._initialized: bool = False
        self._lock: asyncio.Lock = asyncio.Lock()
        self._config_mtime: float | None = None
        
    def _get_config_mtime(self) -> float | None:
        """获取配置文件修改时间"""
        config_path = self._resolve_config_path()
        if config_path and config_path.exists():
            return os.path.getmtime(config_path)
        return None
        
    def _is_cache_stale(self) -> bool:
        """检查缓存是否过期"""
        if not self._initialized:
            return False
        current_mtime = self._get_config_mtime()
        if self._config_mtime is None or current_mtime is None:
            return False
        return current_mtime > self._config_mtime
        
    async def get_tools(self) -> list[BaseTool]:
        """获取工具（懒加载 + 缓存）"""
        # 检查缓存是否过期
        if self._is_cache_stale():
            await self.reset()
            
        if self._initialized:
            return self._tools or []
            
        async with self._lock:
            if self._initialized:  # 双重检查
                return self._tools or []
            
            # 执行初始化
            self._tools = await self._initialize_tools()
            self._initialized = True
            self._config_mtime = self._get_config_mtime()
            
        return self._tools or []
        
    async def reset(self) -> None:
        """重置缓存"""
        async with self._lock:
            self._tools = None
            self._initialized = False
            self._config_mtime = None
```

### 4.3 mtime 缓存失效机制

```python
class MCPCacheWatcher:
    """配置文件变更监听器"""
    
    def __init__(self, cache: MCPToolsCache, check_interval: int = 30):
        self.cache = cache
        self.check_interval = check_interval
        self._last_mtime: float | None = None
        self._running: bool = False
        
    async def start(self) -> None:
        """启动监听循环"""
        self._running = True
        while self._running:
            await asyncio.sleep(self.check_interval)
            await self._check_and_reload()
            
    async def _check_and_reload(self) -> None:
        """检查并重新加载"""
        current_mtime = self._get_config_mtime()
        if self._last_mtime and current_mtime and current_mtime > self._last_mtime:
            logger.info(f"Config changed ({self._last_mtime} -> {current_mtime}), reloading...")
            await self.cache.reset()
            await self.cache.get_tools()  # 触发重新加载
        self._last_mtime = current_mtime
```

---

## 5. 工具发现与动态加载

### 5.1 工具发现流程

```
┌─────────────────┐
│   启动/刷新请求  │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│  读取配置文件    │
│  解析服务器列表  │
└────────┬────────┘
         │
         ▼
┌─────────────────────────────────────────┐
│          遍历所有启用服务器              │
└────────┬────────┬────────┬──────────────┘
         │        │        │
         ▼        ▼        ▼
    ┌────────┐ ┌────────┐ ┌────────┐
    │stdio连接│ │sse连接 │ │http连接│
    └───┬────┘ └───┬────┘ └───┬────┘
        │          │          │
        └──────────┼──────────┘
                   ▼
        ┌──────────────────────┐
        │  发送 tools/list 请求 │
        │  获取服务器工具列表   │
        └──────────┬───────────┘
                   │
                   ▼
        ┌──────────────────────┐
        │  转换为统一 Tool 格式 │
        │  添加服务器前缀      │
        └──────────┬───────────┘
                   │
                   ▼
        ┌──────────────────────┐
        │  注册到 Tool Registry │
        └──────────────────────┘
```

### 5.2 工具注册器

```python
class MCPToolRegistry:
    """MCP 工具注册器"""
    
    def __init__(self):
        self._tools: dict[str, BaseTool] = {}
        self._server_tools: dict[str, list[str]] = {}  # server_name -> tool_names
        
    def register(self, server_name: str, tools: list[BaseTool]) -> None:
        """注册服务器工具"""
        tool_names = []
        for tool in tools:
            # 确保工具名唯一
            prefixed_name = f"{server_name}/{tool.name}"
            tool.name = prefixed_name
            self._tools[prefixed_name] = tool
            tool_names.append(prefixed_name)
        self._server_tools[server_name] = tool_names
        
    def unregister_server(self, server_name: str) -> None:
        """注销服务器及其工具"""
        if server_name in self._server_tools:
            for tool_name in self._server_tools[server_name]:
                del self._tools[tool_name]
            del self._server_tools[server_name]
            
    def get_tool(self, name: str) -> BaseTool | None:
        """获取指定工具"""
        return self._tools.get(name)
        
    def list_tools(self) -> list[BaseTool]:
        """列出所有工具"""
        return list(self._tools.values())
```

### 5.3 同步/异步兼容层

```python
def make_sync_tool_wrapper(coro: Callable[..., Any], tool_name: str) -> Callable[..., Any]:
    """为异步工具创建同步包装器"""
    
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
            
        try:
            if loop is not None and loop.is_running():
                # 在运行中的事件循环中使用线程池
                future = _SYNC_EXECUTOR.submit(asyncio.run, coro(*args, **kwargs))
                return future.result()
            else:
                return asyncio.run(coro(*args, **kwargs))
        except Exception as e:
            logger.error(f"Tool '{tool_name}' invocation failed: {e}")
            raise
            
    return sync_wrapper
```

---

## 6. OAuth 认证支持

### 6.1 OAuth Token 管理

```python
class OAuthTokenManager:
    """OAuth Token 管理器"""
    
    def __init__(self, oauth_configs: dict[str, McpOAuthConfig]):
        self._configs = oauth_configs
        self._tokens: dict[str, _OAuthToken] = {}
        self._locks: dict[str, asyncio.Lock] = {
            name: asyncio.Lock() for name in oauth_configs
        }
        
    async def get_authorization_header(self, server_name: str) -> str | None:
        """获取授权头"""
        oauth = self._configs.get(server_name)
        if not oauth:
            return None
            
        token = self._tokens.get(server_name)
        if token and not self._is_expiring(token, oauth):
            return f"{token.token_type} {token.access_token}"
            
        # 获取或刷新 Token
        lock = self._locks[server_name]
        async with lock:
            token = self._tokens.get(server_name)
            if token and not self._is_expiring(token, oauth):
                return f"{token.token_type} {token.access_token}"
                
            fresh_token = await self._fetch_token(oauth)
            self._tokens[server_name] = fresh_token
            return f"{fresh_token.token_type} {fresh_token.access_token}"
            
    async def _fetch_token(self, oauth: McpOAuthConfig) -> _OAuthToken:
        """从 Token 端点获取新 Token"""
        data = {
            "grant_type": oauth.grant_type,
            **oauth.extra_token_params
        }
        
        if oauth.grant_type == "client_credentials":
            data.update({
                "client_id": oauth.client_id,
                "client_secret": oauth.client_secret
            })
        elif oauth.grant_type == "refresh_token":
            data["refresh_token"] = oauth.refresh_token
            
        if oauth.scope:
            data["scope"] = oauth.scope
            
        async with httpx.AsyncClient() as client:
            response = await client.post(oauth.token_url, data=data)
            response.raise_for_status()
            payload = response.json()
            
        return _OAuthToken(
            access_token=payload[oauth.token_field],
            token_type=payload.get(oauth.token_type_field, oauth.default_token_type),
            expires_at=datetime.now(UTC) + timedelta(seconds=payload.get(oauth.expires_in_field, 3600))
        )
```

### 6.2 工具拦截器

```python
async def oauth_tool_interceptor(request: ToolRequest, handler: Callable) -> Any:
    """OAuth 工具拦截器 - 自动注入 Authorization 头"""
    token_manager = get_token_manager()
    auth_header = await token_manager.get_authorization_header(request.server_name)
    
    if auth_header:
        updated_headers = dict(request.headers or {})
        updated_headers["Authorization"] = auth_header
        request = request.override(headers=updated_headers)
        
    return await handler(request)
```

---

## 7. 核心 API 设计

### 7.1 公共接口

```python
# mcp/__init__.py

__all__ = [
    # 配置相关
    "McpServerConfig",
    "McpOAuthConfig", 
    "MCPConfigLoader",
    
    # 客户端相关
    "MCPClient",
    "MultiServerMCPClient",
    "build_server_params",
    
    # 工具相关
    "MCPToolRegistry",
    "get_mcp_tools",
    "get_cached_mcp_tools",
    
    # 缓存相关
    "MCPToolsCache",
    "initialize_mcp_tools",
    "reset_mcp_tools_cache",
]
```

### 7.2 使用示例

```python
# 基本使用
from mcp import get_cached_mcp_tools

# 懒加载获取工具
tools = get_cached_mcp_tools()

# 调用工具
for tool in tools:
    result = tool.invoke({"query": "hello"})
```

```python
# 高级使用 - 自定义配置
from mcp import MultiServerMCPClient, MCPConfigLoader

config = MCPConfigLoader.load("custom_mcp_config.yaml")
client = MultiServerMCPClient(config.get_enabled_servers())

await client.initialize()
tools = await client.get_tools()
```

---

## 8. 目录结构

```
mcp/
├── __init__.py          # 公共接口导出
├── client.py            # MCPClient & MultiServerMCPClient
├── config.py            # 配置模型和加载器
├── tools.py             # 工具发现和加载
├── cache.py             # 缓存管理
├── oauth.py             # OAuth 认证
├── server/              # 服务器连接实现
│   ├── __init__.py
│   ├── stdio.py         # stdio 传输实现
│   ├── sse.py           # SSE 传输实现
│   └── http.py          # HTTP 传输实现
└── interceptors/        # 工具拦截器
    ├── __init__.py
    └── oauth.py         # OAuth 拦截器
```

---

## 9. 参考实现

本设计参考以下开源实现：

- [deer-flow MCP Integration](https://github.com/bytedance/deer-flow/tree/main/backend/packages/harness/deerflow/mcp)
- [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters)
- [Model Context Protocol Spec](https://modelcontextprotocol.io/)

---

## 10. 附录

### 10.1 传输协议对比

| 特性 | stdio | SSE | HTTP |
|------|-------|-----|------|
| 适用场景 | 本地命令 | 实时推送 | REST API |
| 连接方式 | 子进程 | 长连接 | 短连接 |
| 双向通信 | 是 | 单向(服务器→客户端) | 请求-响应 |
| 认证支持 | 环境变量 | OAuth/Header | OAuth/Header |
| 性能 | 高 | 中 | 中 |
| 部署复杂度 | 低 | 中 | 低 |

### 10.2 错误处理策略

| 错误类型 | 处理方式 |
|---------|---------|
| 配置解析错误 | 抛出异常，阻止启动 |
| 连接失败 | 记录警告，跳过该服务器 |
| 工具调用超时 | 返回超时错误 |
| Token 过期 | 自动刷新，重试一次 |
| 服务器断开 | 标记为不可用，定期重连 |
