from __future__ import annotations

from typing import TYPE_CHECKING
from pathlib import Path

from cachetools import TTLCache
from nonebot.adapters import Bot

if TYPE_CHECKING:
    from nonebot_plugin_alconna.uniseg import Target

MessageKey = tuple[str, str, str, str, bool, bool, str]
_history: TTLCache[MessageKey, Path, float] = TTLCache(maxsize=2000, ttl=3600)


def _key(bot: Bot, target: Target, message_id: str) -> MessageKey:
    # Target.source identifies an event, not the conversation.
    return (
        bot.adapter.get_name(),
        bot.self_id,
        target.parent_id,
        target.id,
        target.channel,
        target.private,
        str(message_id),
    )


def remember(bot: Bot, target: Target, message_id: str, path: Path) -> None:
    _history[_key(bot, target, message_id)] = path


def lookup(bot: Bot, target: Target, message_id: str) -> Path | None:
    return _history.get(_key(bot, target, message_id))


def forget(path: Path) -> None:
    for key, cached in list(_history.items()):
        if cached == path:
            _history.pop(key, None)
