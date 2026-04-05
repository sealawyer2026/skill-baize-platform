"""
白泽平台 MCP 协议集成 - 核心实现示例
基于 deer-flow MCP Integration 设计
"""

from __future__ import annotations

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

# 全局线程池，用于同步工具调用
_SYNC_EXECUTOR = ThreadPoolExecutor(max_workers=10, thread_name_prefix="mcp-sync-")


# ============================================
# 1. 配置模型定义
# ============================================

class McpOAuthConfig(BaseModel):
    """OAuth 配置模型"""
    
    enabled: bool = Field(default=True)
    token_url: str
    grant_type: Literal["client_credentials", "refresh_token"] = "client_credentials"
    client_id: str | None = None
    client_secret: str | None = None
    refresh_token: str | None = None
    scope: str | None = None
    audience: str | None = None
    token_field: str = "access_token"
    token_type_field: str = "token_type"
    expires_in_field: str = "expires_in"
    default_token_type: str = "Bearer"
    refresh_skew_seconds: int = 60
    extra_token_params: dict[str, str] = Field(default_factory=dict)


class McpServerConfig(BaseModel):
    """MCP 服务器配置模型"""
    
    enabled: bool = Field(default=True)
    type: Literal["stdio", "sse", "http"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    oauth: McpOAuthConfig | None = None
    description: str = ""


class MCPConfig(BaseModel):
    """MCP 整体配置模型"""
    
    mcp_servers: dict[str, McpServerConfig] = Field(default_factory=dict)
    skills: dict[str, dict[str, Any]] = Field(default_factory=dict)
    
    @classmethod
    def from_file(cls, config_path: str | None = None) -> MCPConfig:
        """从 YAML 文件加载配置"""
        path = cls._resolve_config_path(config_path)
        if not path:
            return cls()
        
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        
        # 解析环境变量
        cls._resolve_env_variables(data)
        return cls.model_validate(data)
    
    @classmethod
    def _resolve_config_path(cls, config_path: str | None = None) -> Path | None:
        """解析配置文件路径"""
        if config_path:
            path = Path(config_path)
            return path if path.exists() else None
        
        # 默认搜索路径
        search_paths = [
            Path("mcp_config.yaml"),
            Path("config/mcp_config.yaml"),
            Path.home() / ".baize" / "mcp_config.yaml",
            Path("/etc/baize/mcp_config.yaml"),
        ]
        
        for path in search_paths:
            if path.exists():
                return path
        return None
    
    @classmethod
    def _resolve_env_variables(cls, obj: Any) -> None:
        """递归解析环境变量"""
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, str) and value.startswith("$"):
                    env_name = value[1:]
                    obj[key] = os.getenv(env_name, "")
                else:
                    cls._resolve_env_variables(value)
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                if isinstance(item, str) and item.startswith("$"):
                    obj[i] = os.getenv(item[1:], "")
                else:
                    cls._resolve_env_variables(item)
    
    def get_enabled_servers(self) -> dict[str, McpServerConfig]:
        """获取启用的服务器"""
        return {name: cfg for name, cfg in self.mcp_servers.items() if cfg.enabled}


# ============================================
# 2. OAuth Token 管理
# ============================================

@dataclass
class _OAuthToken:
    """OAuth Token 内部表示"""
    access_token: str
    token_type: str
    expires_at: datetime


class OAuthTokenManager:
    """OAuth Token 管理器"""
    
    def __init__(self, oauth_configs: dict[str, McpOAuthConfig]):
        self._configs = oauth_configs
        self._tokens: dict[str, _OAuthToken] = {}
        self._locks: dict[str, asyncio.Lock] = {
            name: asyncio.Lock() for name in oauth_configs
        }
    
    @classmethod
    def from_config(cls, config: MCPConfig) -> OAuthTokenManager:
        """从配置创建管理器"""
        oauth_configs = {}
        for name, server_config in config.get_enabled_servers().items():
            if server_config.oauth and server_config.oauth.enabled:
                oauth_configs[name] = server_config.oauth
        return cls(oauth_configs)
    
    def has_oauth_servers(self) -> bool:
        """是否有 OAuth 服务器"""
        return bool(self._configs)
    
    def server_names(self) -> list[str]:
        """获取 OAuth 服务器名称列表"""
        return list(self._configs.keys())
    
    async def get_authorization_header(self, server_name: str) -> str | None:
        """获取授权头"""
        oauth = self._configs.get(server_name)
        if not oauth:
            return None
        
        token = self._tokens.get(server_name)
        if token and not self._is_expiring(token, oauth):
            return f"{token.token_type} {token.access_token}"
        
        # 需要获取/刷新 Token
        lock = self._locks[server_name]
        async with lock:
            # 双重检查
            token = self._tokens.get(server_name)
            if token and not self._is_expiring(token, oauth):
                return f"{token.token_type} {token.access_token}"
            
            fresh = await self._fetch_token(oauth)
            self._tokens[server_name] = fresh
            logger.info(f"Refreshed OAuth token for: {server_name}")
            return f"{fresh.token_type} {fresh.access_token}"
    
    def _is_expiring(self, token: _OAuthToken, oauth: McpOAuthConfig) -> bool:
        """检查 Token 是否即将过期"""
        now = datetime.now(UTC)
        return token.expires_at <= now + timedelta(seconds=oauth.refresh_skew_seconds)
    
    async def _fetch_token(self, oauth: McpOAuthConfig) -> _OAuthToken:
        """从 Token 端点获取 Token"""
        data: dict[str, str] = {
            "grant_type": oauth.grant_type,
            **oauth.extra_token_params
        }
        
        if oauth.grant_type == "client_credentials":
            if not oauth.client_id or not oauth.client_secret:
                raise ValueError("client_credentials requires client_id and client_secret")
            data["client_id"] = oauth.client_id
            data["client_secret"] = oauth.client_secret
        elif oauth.grant_type == "refresh_token":
            if not oauth.refresh_token:
                raise ValueError("refresh_token grant requires refresh_token")
            data["refresh_token"] = oauth.refresh_token
            if oauth.client_id:
                data["client_id"] = oauth.client_id
            if oauth.client_secret:
                data["client_secret"] = oauth.client_secret
        
        if oauth.scope:
            data["scope"] = oauth.scope
        if oauth.audience:
            data["audience"] = oauth.audience
        
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(oauth.token_url, data=data)
            response.raise_for_status()
            payload = response.json()
        
        access_token = payload.get(oauth.token_field)
        if not access_token:
            raise ValueError(f"Missing '{oauth.token_field}' in token response")
        
        token_type = payload.get(oauth.token_type_field, oauth.default_token_type)
        expires_in = payload.get(oauth.expires_in_field, 3600)
        try:
            expires_in = int(expires_in)
        except (TypeError, ValueError):
            expires_in = 3600
        
        expires_at = datetime.now(UTC) + timedelta(seconds=max(expires_in, 1))
        return _OAuthToken(access_token, token_type, expires_at)
    
    async def get_all_headers(self) -> dict[str, str]:
        """获取所有 OAuth 服务器的授权头"""
        headers = {}
        for server_name in self.server_names():
            header = await self.get_authorization_header(server_name)
            if header:
                headers[server_name] = header
        return headers


# ============================================
# 3. 服务器参数构建
# ============================================

def build_server_params(server_name: str, config: McpServerConfig) -> dict[str, Any]:
    """构建服务器连接参数"""
    transport_type = config.type
    params: dict[str, Any] = {"transport": transport_type}
    
    if transport_type == "stdio":
        if not config.command:
            raise ValueError(f"stdio server '{server_name}' requires 'command'")
        params["command"] = config.command
        params["args"] = config.args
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


def build_servers_config(config: MCPConfig) -> dict[str, dict[str, Any]]:
    """构建所有启用的服务器配置"""
    enabled_servers = config.get_enabled_servers()
    
    if not enabled_servers:
        logger.info("No enabled MCP servers found")
        return {}
    
    servers_config = {}
    for name, server_config in enabled_servers.items():
        try:
            servers_config[name] = build_server_params(name, server_config)
            logger.info(f"Configured MCP server: {name}")
        except Exception as e:
            logger.error(f"Failed to configure '{name}': {e}")
    
    return servers_config


# ============================================
# 4. 缓存管理
# ============================================

class MCPToolsCache:
    """MCP 工具缓存管理器"""
    
    _instance: MCPToolsCache | None = None
    _instance_lock: asyncio.Lock = asyncio.Lock()
    
    def __init__(self):
        self._tools: list[Any] | None = None
        self._initialized: bool = False
        self._lock: asyncio.Lock = asyncio.Lock()
        self._config_mtime: float | None = None
        self._config_path: Path | None = None
    
    @classmethod
    async def get_instance(cls) -> MCPToolsCache:
        """获取单例实例"""
        if cls._instance is None:
            async with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
    
    def _get_config_mtime(self) -> float | None:
        """获取配置文件修改时间"""
        if self._config_path is None:
            self._config_path = MCPConfig._resolve_config_path()
        if self._config_path and self._config_path.exists():
            return os.path.getmtime(self._config_path)
        return None
    
    def _is_cache_stale(self) -> bool:
        """检查缓存是否过期"""
        if not self._initialized:
            return False
        current_mtime = self._get_config_mtime()
        if self._config_mtime is None or current_mtime is None:
            return False
        return current_mtime > self._config_mtime
    
    async def get_tools(self) -> list[Any]:
        """获取工具（懒加载 + 缓存）"""
        # 检查缓存是否过期
        if self._is_cache_stale():
            logger.info("MCP cache is stale, resetting...")
            await self.reset()
        
        if self._initialized:
            return self._tools or []
        
        async with self._lock:
            if self._initialized:
                return self._tools or []
            
            # 初始化工具
            self._tools = await self._initialize_tools()
            self._initialized = True
            self._config_mtime = self._get_config_mtime()
            logger.info(f"MCP tools initialized: {len(self._tools or [])} tools loaded")
        
        return self._tools or []
    
    async def _initialize_tools(self) -> list[Any]:
        """初始化工具（实际实现需集成 langchain-mcp-adapters）"""
        try:
            # 这里应该调用实际的 MCP 工具加载逻辑
            # 示例返回空列表
            config = MCPConfig.from_file()
            # 实际实现: 使用 MultiServerMCPClient 加载工具
            # from langchain_mcp_adapters.client import MultiServerMCPClient
            # client = MultiServerMCPClient(build_servers_config(config))
            # return await client.get_tools()
            return []
        except Exception as e:
            logger.error(f"Failed to initialize MCP tools: {e}")
            return []
    
    async def reset(self) -> None:
        """重置缓存"""
        async with self._lock:
            self._tools = None
            self._initialized = False
            self._config_mtime = None
            logger.info("MCP tools cache reset")


# ============================================
# 5. 公共 API
# ============================================

def get_cached_mcp_tools() -> list[Any]:
    """获取缓存的 MCP 工具（同步接口）"""
    cache = asyncio.run(MCPToolsCache.get_instance())
    
    # 检查缓存是否过期
    if cache._is_cache_stale():
        asyncio.run(cache.reset())
    
    if not cache._initialized:
        # 懒加载
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # 在运行的事件循环中，使用线程池
                future = _SYNC_EXECUTOR.submit(asyncio.run, cache.get_tools())
                return future.result()
            else:
                return loop.run_until_complete(cache.get_tools())
        except RuntimeError:
            return asyncio.run(cache.get_tools())
    
    return cache._tools or []


async def initialize_mcp_tools() -> list[Any]:
    """初始化 MCP 工具（异步接口）"""
    cache = await MCPToolsCache.get_instance()
    return await cache.get_tools()


def reset_mcp_tools_cache() -> None:
    """重置 MCP 工具缓存"""
    cache = asyncio.run(MCPToolsCache.get_instance())
    asyncio.run(cache.reset())


# ============================================
# 6. 使用示例
# ============================================

async def main():
    """使用示例"""
    # 1. 加载配置
    config = MCPConfig.from_file()
    print(f"Loaded {len(config.mcp_servers)} MCP servers")
    
    # 2. 获取启用的服务器
    enabled = config.get_enabled_servers()
    print(f"Enabled servers: {list(enabled.keys())}")
    
    # 3. 构建服务器配置
    servers_config = build_servers_config(config)
    print(f"Servers config: {servers_config}")
    
    # 4. OAuth Token 管理（如果有 OAuth 服务器）
    token_manager = OAuthTokenManager.from_config(config)
    if token_manager.has_oauth_servers():
        headers = await token_manager.get_all_headers()
        print(f"OAuth headers: {headers}")
    
    # 5. 获取 MCP 工具
    tools = await initialize_mcp_tools()
    print(f"Loaded {len(tools)} MCP tools")


if __name__ == "__main__":
    asyncio.run(main())
