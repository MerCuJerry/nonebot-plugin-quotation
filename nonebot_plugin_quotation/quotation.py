import ssl
import random
import hashlib
from json import JSONDecoder, JSONEncoder, JSONDecodeError
from pathlib import Path

from httpx import AsyncClient
from nonebot import require

from . import history

require("nonebot_plugin_localstore")
import nonebot_plugin_localstore as store


class AlreadyExistsError(Exception):
    pass


class NeedUpdateError(Exception):
    pass


class EmptyQuotationError(Exception):
    pass


class DownloadImageError(Exception):
    pass


QUOTATION_DATA_DIR = store.get_plugin_data_dir()
QUOTATION_CACHE_DIR = store.get_plugin_cache_dir()
QUOTATION_CONFIG_DIR = store.get_plugin_config_dir()


def _pictures(directory: Path) -> list[str]:
    return [item.name for item in directory.iterdir() if item.is_file()]


def _index(directory: Path) -> Path:
    return QUOTATION_CONFIG_DIR / f"{directory.name}.json"


async def init_quotation():
    for directory in QUOTATION_DATA_DIR.iterdir():
        if directory.is_dir() and not directory.is_symlink():
            _index(directory).write_text(
                JSONEncoder().encode(_pictures(directory)), encoding="u8"
            )


async def send_quo(args: str) -> Path:
    directory = (QUOTATION_DATA_DIR / args).resolve()
    index = _index(directory)
    try:
        remaining = JSONDecoder().decode(index.read_text(encoding="u8"))
        if not remaining:
            remaining = _pictures(directory)
    except FileNotFoundError as e:
        raise NeedUpdateError() from e
    if not remaining:
        raise EmptyQuotationError()
    name = random.choice(remaining)
    remaining.remove(name)
    index.write_text(JSONEncoder().encode(remaining), encoding="u8")
    return directory / name


def delete_quo(path: Path) -> bool:
    # send_quo already resolved aliases. Reject a directory replaced since then.
    directory = path.parent
    if (
        directory != directory.resolve()
        or directory.parent != QUOTATION_DATA_DIR.resolve()
    ):
        raise ValueError("Invalid quotation directory")
    index = _index(directory)
    try:
        remaining = JSONDecoder().decode(index.read_text(encoding="u8"))
    except (FileNotFoundError, JSONDecodeError):
        remaining = None
    if not isinstance(remaining, list):
        remaining = _pictures(directory) if directory.is_dir() else []

    try:
        path.unlink()
    except FileNotFoundError:
        deleted = False
    else:
        deleted = True

    history.forget(path)
    remaining = [name for name in remaining if name != path.name]
    index.write_text(JSONEncoder().encode(remaining), encoding="u8")
    return deleted


async def return_index() -> list[str]:
    try:
        return [key.name for key in QUOTATION_DATA_DIR.iterdir()]
    except ValueError as e:
        raise e from e


async def download_pic(url: str) -> tuple[bytes, str]:
    ctx = ssl.create_default_context()
    ctx.set_ciphers(
        "@SECLEVEL=2:ECDH+AESGCM:ECDH+CHACHA20:ECDH+AES:DHE+AES:AESGCM:!aNULL:!eNULL:!aDSS:!SHA1:!AESCCM:!PSK"
    )
    async with AsyncClient(verify=ctx) as client:
        image = await client.get(url)
        if image.status_code != 200:
            raise DownloadImageError()
        return image.content, hashlib.md5(image.content).hexdigest()


async def save_pic(arg: str, path: Path | None = None, url: str | None = None):
    assert arg != ""
    assert arg is not None
    QUO_DIR = QUOTATION_DATA_DIR / arg
    if not QUO_DIR.exists():
        QUO_DIR.mkdir(parents=False)
    if path is not None:
        path.rename(QUO_DIR / path.name)
    elif url is not None:
        raw_bytes, md5_hex = await download_pic(url)
        PIC_PATH = QUO_DIR / str(md5_hex + ".jpg")
        PIC_PATH.write_bytes(raw_bytes)


async def save_pic_audit(
    arg: str, sender: str, path: Path | None = None, url: str | None = None
):
    assert arg != ""
    assert arg is not None
    list_return = [key.name for key in QUOTATION_CACHE_DIR.glob("*@" + sender + "@*")]
    if len(list_return) != 0:
        raise AlreadyExistsError()
    if path is not None:
        path.rename(
            QUOTATION_CACHE_DIR
            / str(arg + "@" + sender + "@" + path.name + path.suffix)
        )
    elif url is not None:
        image_bytes, md5_hex = await download_pic(url)
        (
            QUOTATION_CACHE_DIR / str(arg + "@" + sender + "@" + md5_hex + ".jpg")
        ).write_bytes(image_bytes)


async def rename_pic(path: Path):
    assert path is not None
    QUO_DIR = QUOTATION_DATA_DIR / path.name.split("@", -1)[0]
    if not QUO_DIR.exists():
        QUO_DIR.mkdir(parents=False)
    NEW_PATH = QUO_DIR / path.name.split("@", -1)[2]
    path.rename(NEW_PATH)


async def audit() -> Path | None:
    list_return = list(QUOTATION_CACHE_DIR.iterdir())
    if len(list_return) == 0:
        return None
    randompic = random.choice(list_return)
    return randompic


async def return_symlink() -> dict[Path, Path]:
    return {
        dir: dir.readlink() for dir in QUOTATION_DATA_DIR.iterdir() if dir.is_symlink()
    }


async def create_symlink(dir: str, target: str):
    SYMLINK_PATH = QUOTATION_DATA_DIR / dir
    assert not SYMLINK_PATH.exists()
    TGT_PATH = QUOTATION_DATA_DIR / target
    SYMLINK_PATH.symlink_to(TGT_PATH.name, True)


async def del_symlink(arg: str):
    SYMLINK_PATH = QUOTATION_DATA_DIR / arg
    assert SYMLINK_PATH.exists()
    assert SYMLINK_PATH.is_symlink()
    SYMLINK_PATH.unlink()
