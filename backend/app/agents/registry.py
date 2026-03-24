from typing import Callable, Awaitable, Dict
import httpx

# Agent function signature:
# async def agent_fn(client, task, context, goal) -> str
AgentFn = Callable[[httpx.AsyncClient, dict, dict, str], Awaitable[str]]

_REGISTRY: Dict[str, AgentFn] = {}


def register(name: str, fn: AgentFn) -> None:
    _REGISTRY[name.lower()] = fn


def get_agent(name: str) -> AgentFn:
    key = (name or "").lower()
    if key not in _REGISTRY:
        raise KeyError(f"Unknown agent '{name}'. Registered: {sorted(_REGISTRY.keys())}")
    return _REGISTRY[key]


def registered_agents():
    return sorted(_REGISTRY.keys())