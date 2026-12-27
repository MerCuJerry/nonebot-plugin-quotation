import json
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock, patch

import nonebot
from cachetools import TTLCache
from nonebot.exception import FinishedException

nonebot.init(driver="~none")
nonebot.require("nonebot_plugin_quotation")

from nonebot_plugin_alconna.uniseg import Reply, Target, Receipt, UniMessage

import nonebot_plugin_quotation as plugin
from nonebot_plugin_quotation import history, quotation


class DeletionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        data = root / "data"
        self.directory = data / "person"
        self.directory.mkdir(parents=True)
        self.path = self.directory / "a.jpg"
        self.path.write_bytes(b"image")
        self.index = root / "person.json"
        dirs = patch.multiple(
            quotation, QUOTATION_DATA_DIR=data, QUOTATION_CONFIG_DIR=root
        )
        dirs.start()
        self.addCleanup(dirs.stop)
        self.addCleanup(history._history.clear)
        self.bot = Mock(self_id="bot")
        self.bot.adapter.get_name.return_value = "adapter"
        self.target = Target("group")
        self.matcher = AsyncMock()
        self.matcher.finish.side_effect = FinishedException

    async def asyncSetUp(self):
        await quotation.init_quotation()

    async def test_permission(self):
        extension = plugin.QuotationTrustedUserPermissionExtension()
        self.bot.config.superusers = {"admin"}
        event = Mock()
        with patch.object(plugin.quotation_plugin_config, "trusted_user", ["trusted"]):
            for user in ("admin", "trusted", "other"):
                event.get_user_id.return_value = user
                allowed = await extension.permission_check(self.bot, event, None)
                assert allowed == (user != "other")

    def test_scope(self):
        history.remember(self.bot, self.target, "1", self.path)
        for target in (
            Target("other"),
            Target("group", private=True),
            Target("group", channel=True),
            Target("group", parent_id="guild"),
        ):
            assert history.lookup(self.bot, target, "1") is None
        assert history.lookup(self.bot, self.target, "2") is None
        self.bot.self_id = "other"
        assert history.lookup(self.bot, self.target, "1") is None
        self.bot.self_id = "bot"
        self.bot.adapter.get_name.return_value = "other"
        assert history.lookup(self.bot, self.target, "1") is None

    def test_expiration(self):
        cache = history._history
        assert (cache.maxsize, cache.ttl) == (2000, 3600)
        clock = Mock(return_value=0)
        with patch.object(history, "_history", TTLCache(2000, 3600, timer=clock)):
            history.remember(self.bot, self.target, "1", self.path)
            clock.return_value = 3600
            assert history.lookup(self.bot, self.target, "1") is None

    async def send(self, exporter):
        receipt = Receipt(self.bot, self.target, exporter, ["bot-id"], UniMessage)
        with (
            patch.object(UniMessage, "send", return_value=receipt) as send,
            patch.object(plugin, "get_target", return_value=self.target),
        ):
            await plugin.qm_handler(
                self.matcher,
                SimpleNamespace(result="person"),
                "user-id",
                self.bot,
                Mock(),
            )
            send.assert_awaited_once()
            self.matcher.finish.assert_not_awaited()

    async def test_reply_deletes_bot_message_only(self):
        exporter = Mock()
        exporter.get_reply.side_effect = Reply
        await self.send(exporter)
        target = Target("group", source="another-event")
        for message in (UniMessage(), UniMessage(Reply("user-id"))):
            with self.assertRaises(FinishedException):
                await plugin.quotation_delete_handler(
                    self.matcher, self.bot, target, message
                )
            assert self.path.exists()
        with self.assertRaises(FinishedException):
            await plugin.quotation_delete_handler(
                self.matcher, self.bot, target, UniMessage(Reply("bot-id"))
            )
        assert not self.path.exists()

    async def test_unsupported_receipt(self):
        exporter = Mock()
        for error in (NotImplementedError, ValueError):
            exporter.get_reply.side_effect = error
            await self.send(exporter)
        assert not history._history

    async def test_alias_and_last_picture(self):
        await quotation.create_symlink("alias", "person")
        path = await quotation.send_quo("alias")
        await quotation.del_symlink("alias")
        await quotation.create_symlink("second", "person")
        history.remember(self.bot, self.target, "1", path)
        history.remember(self.bot, Target("other"), "2", self.path)
        assert quotation.delete_quo(path)
        assert not history._history
        assert json.loads(self.index.read_text()) == []
        with self.assertRaises(quotation.EmptyQuotationError):
            await quotation.send_quo("second")

    async def test_missing_file_preserves_draw_progress(self):
        other = self.directory / "b.jpg"
        other.touch()
        (self.directory / "drawn.jpg").touch()
        self.index.write_text(json.dumps([self.path.name, other.name]))
        history.remember(self.bot, self.target, "1", self.path)
        history.remember(self.bot, self.target, "2", other)
        self.path.unlink()
        assert not quotation.delete_quo(self.path)
        assert json.loads(self.index.read_text()) == [other.name]
        assert history.lookup(self.bot, self.target, "1") is None
        assert history.lookup(self.bot, self.target, "2") == other

    async def test_replaced_directory(self):
        path = await quotation.send_quo("person")
        self.directory.rename(self.directory.with_name("other"))
        await quotation.create_symlink("person", "other")
        with self.assertRaises(ValueError):
            quotation.delete_quo(path)
        assert path.exists()
