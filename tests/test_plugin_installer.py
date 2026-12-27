# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""PluginInstaller 单元测试：归档安全解压、SSRF/SHA256 校验、本地/远程安装与卸载"""

from __future__ import annotations

import io
import stat
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bot.errors import PluginInstallError
from bot.plugin import installer as installer_mod
from bot.plugin.installer import (
    PluginInstaller,
    is_valid_plugin_name,
    sha256_file,
    sniff_archive_format,
)


def _make_installer() -> tuple[PluginInstaller, list[str], list[str]]:
    loaded: list[str] = []
    unloaded: list[str] = []

    async def _load_external(mod: str, _bot: Any) -> bool:
        loaded.append(mod)
        return True

    async def _unload(name: str) -> None:
        unloaded.append(name)

    mgr = SimpleNamespace(load_external=_load_external, unload=_unload)
    return PluginInstaller(mgr), loaded, unloaded  # type: ignore[arg-type]


def _write_plugin_zip(
    path: Path, *, wrap_dir: str = "my_plugin", symlink: bool = False, traversal: bool = False
) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        prefix = f"{wrap_dir}/" if wrap_dir else ""
        zf.writestr(f"{prefix}__init__.py", "# plugin\n")
        zf.writestr(f"{prefix}plugin.json", '{"name":"my_plugin"}')
        if traversal:
            zf.writestr("../escape.py", "evil")
        if symlink:
            info = zipfile.ZipInfo(f"{prefix}link")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return path


def _write_plugin_tar(path: Path, *, wrap_dir: str = "my_tar") -> Path:
    with tarfile.open(path, "w:gz") as tf:
        data = b"# tar plugin\n"
        ti = tarfile.TarInfo(f"{wrap_dir}/__init__.py")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    return path


# ──────────────────────────────────────────────────────────────────
# 工具函数与目录定位
# ──────────────────────────────────────────────────────────────────


def test_helpers_valid_name_sha256_and_sniff(tmp_path):
    assert is_valid_plugin_name("my_plugin-1") is True
    assert is_valid_plugin_name("../evil") is False
    assert is_valid_plugin_name("-bad") is False
    assert is_valid_plugin_name("") is False

    f = tmp_path / "payload"
    f.write_bytes(b"hello")
    assert len(sha256_file(f)) == 64
    assert sniff_archive_format(f) is None
    assert sniff_archive_format(tmp_path / "missing") is None

    z = _write_plugin_zip(tmp_path / "noext_zip")
    assert sniff_archive_format(z) == "zip"
    t = _write_plugin_tar(tmp_path / "noext_tar")
    assert sniff_archive_format(t) == "tar"


def test_locate_plugin_dir_layouts(tmp_path):
    inst, _, _ = _make_installer()

    # 根目录本身是插件
    root_p = tmp_path / "root_p"
    root_p.mkdir()
    (root_p / "__init__.py").write_text("", encoding="utf-8")
    assert inst._locate_plugin_dir(root_p) == root_p

    # 按 name 匹配嵌套目录
    repo = tmp_path / "repo"
    target = repo / "plugins" / "special"
    target.mkdir(parents=True)
    (target / "plugin.json").write_text("{}", encoding="utf-8")
    assert inst._locate_plugin_dir(repo, "special") == target

    # 嵌套两层无 name 自动发现
    assert inst._locate_plugin_dir(repo) == target

    # 直接子目录
    flat = tmp_path / "flat"
    sub = flat / "alpha"
    sub.mkdir(parents=True)
    (sub / "__init__.py").write_text("", encoding="utf-8")
    assert inst._locate_plugin_dir(flat) == sub

    # 空目录返回 None
    empty = tmp_path / "empty"
    empty.mkdir()
    assert inst._locate_plugin_dir(empty) is None


# ──────────────────────────────────────────────────────────────────
# 安全解压（Zip Slip / Symlink / 炸弹 / 格式）
# ──────────────────────────────────────────────────────────────────


async def test_extract_archive_valid_and_security_guards(tmp_path, monkeypatch):
    inst, _, _ = _make_installer()

    # 正常 zip（含单包装目录自动解包）
    z_ok = _write_plugin_zip(tmp_path / "ok.zip", wrap_dir="wrapped")
    out_z = await inst._extract_archive(z_ok, tmp_path / "out_z")
    assert out_z == tmp_path / "out_z" / "wrapped"

    # 正常 tar.gz（无扩展名也能嗅探）
    t_ok = _write_plugin_tar(tmp_path / "ok_tar_noext")
    out_t = await inst._extract_archive(t_ok, tmp_path / "out_t")
    assert (out_t / "__init__.py").is_file()

    # Zip Slip
    z_slip = _write_plugin_zip(tmp_path / "slip.zip", traversal=True)
    with pytest.raises(PluginInstallError, match="非法路径"):
        await inst._extract_archive(z_slip, tmp_path / "out_slip")

    # Zip Symlink
    z_sym = _write_plugin_zip(tmp_path / "sym.zip", symlink=True)
    with pytest.raises(PluginInstallError, match="符号链接"):
        await inst._extract_archive(z_sym, tmp_path / "out_sym")

    # Zip / Tar 炸弹防护
    monkeypatch.setattr(installer_mod, "_MAX_EXTRACT_BYTES", 5)
    with pytest.raises(PluginInstallError, match="过大"):
        await inst._extract_archive(z_ok, tmp_path / "out_bomb_z")
    with pytest.raises(PluginInstallError, match="过大"):
        await inst._extract_archive(t_ok, tmp_path / "out_bomb_t")

    # 不支持格式
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"not an archive")
    with pytest.raises(PluginInstallError, match="不支持的归档格式"):
        await inst._extract_archive(bad, tmp_path / "out_bad")


# ──────────────────────────────────────────────────────────────────
# 复制、下载与子进程
# ──────────────────────────────────────────────────────────────────


async def test_copy_plugin_dir_ignores_noise_and_overwrites(tmp_path):
    inst, _, _ = _make_installer()
    src = tmp_path / "src_plugin"
    (src / ".git").mkdir(parents=True)
    (src / "__pycache__").mkdir()
    (src / "__init__.py").write_text("# v2\n", encoding="utf-8")

    pdir = tmp_path / "plugins"
    pdir.mkdir()
    old = pdir / "demo"
    old.mkdir()
    (old / "stale.py").write_text("# stale\n", encoding="utf-8")

    # 非法名称拒绝
    assert await inst._copy_plugin_dir(src, "../bad", pdir) == ("", None)

    name, target = await inst._copy_plugin_dir(src, "demo", pdir)
    assert name == "demo" and target == old
    assert (target / "__init__.py").is_file()
    assert not (target / ".git").exists()
    assert not (target / "__pycache__").exists()
    assert not (target / "stale.py").exists()


async def test_download_archive_ssrf_size_limits_and_error(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request

    inst, _, _ = _make_installer()
    dest = tmp_path / "dl.zip"

    # 私网/环回地址拒绝
    assert await inst._download_archive("http://127.0.0.1/evil.zip", dest) is False

    class _FakeResp:
        def __init__(self, chunks: list[bytes], content_length: str | None = None):
            self._chunks = list(chunks)
            self.headers = {"Content-Length": content_length} if content_length is not None else {}

        def read(self, _n: int) -> bytes:
            return self._chunks.pop(0) if self._chunks else b""

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

    class _FakeOpener:
        def __init__(self, resp: Any):
            self._resp = resp

        def open(self, _req: Any, timeout: int = 60) -> Any:
            if isinstance(self._resp, BaseException):
                raise self._resp
            return self._resp

    monkeypatch.setattr("bot.plugin.ssrf.is_private_url", lambda _url: False)

    # 正常下载
    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *_a: _FakeOpener(_FakeResp([b"abc", b"def"], "6"))
    )
    assert await inst._download_archive("https://example.com/p.zip", dest) is True
    assert dest.read_bytes() == b"abcdef"

    # Content-Length 超限
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_a: _FakeOpener(_FakeResp([b"x"], str(installer_mod._MAX_ARCHIVE_BYTES + 1))),
    )
    assert await inst._download_archive("https://example.com/big.zip", dest) is False

    # 流式实际体积超限
    monkeypatch.setattr(installer_mod, "_MAX_ARCHIVE_BYTES", 4)
    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *_a: _FakeOpener(_FakeResp([b"12345"]))
    )
    assert await inst._download_archive("https://example.com/stream.zip", dest) is False

    # 网络异常
    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_a: _FakeOpener(urllib.error.URLError("down")),
    )
    assert await inst._download_archive("https://example.com/err.zip", dest) is False


async def test_run_subprocess_outcomes(monkeypatch):
    inst, _, _ = _make_installer()

    async def _ok(_cmd: list[str]) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, timed_out=False, stdout=b"ok")

    async def _fail(_cmd: list[str]) -> SimpleNamespace:
        return SimpleNamespace(returncode=1, timed_out=False, stdout=b"err")

    async def _timeout(_cmd: list[str]) -> SimpleNamespace:
        return SimpleNamespace(returncode=-1, timed_out=True, stdout=b"")

    async def _missing(_cmd: list[str]) -> SimpleNamespace:
        raise OSError("not found")

    monkeypatch.setattr(installer_mod, "run_command", _ok)
    assert await inst._run_subprocess(["git", "version"]) is True
    monkeypatch.setattr(installer_mod, "run_command", _fail)
    assert await inst._run_subprocess(["git", "clone"]) is False
    monkeypatch.setattr(installer_mod, "run_command", _timeout)
    assert await inst._run_subprocess(["git", "clone"]) is False
    monkeypatch.setattr(installer_mod, "run_command", _missing)
    assert await inst._run_subprocess(["git", "clone"]) is False


# ──────────────────────────────────────────────────────────────────
# install() 与 remove() 全链路
# ──────────────────────────────────────────────────────────────────


async def test_install_local_http_sha256_git_and_unsupported(tmp_path, monkeypatch):
    inst, loaded, _ = _make_installer()
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    monkeypatch.setattr("bot.paths.plugins_dir", lambda: pdir)

    deps_called: list[Path] = []

    async def _fake_deps(path: Path) -> None:
        deps_called.append(path)

    monkeypatch.setattr(installer_mod, "ensure_dependencies", _fake_deps)

    # 本地目录
    src_dir = tmp_path / "local_demo"
    src_dir.mkdir()
    (src_dir / "__init__.py").write_text("# local\n", encoding="utf-8")

    # allow_local=False 必须拒绝
    assert await inst.install(SimpleNamespace(), str(src_dir), allow_local=False) is False
    assert await inst.install(SimpleNamespace(), str(src_dir), allow_local=True) is True
    assert "plugins.local_demo" in loaded
    assert deps_called and deps_called[-1] == pdir / "local_demo"

    # 本地 zip
    z_path = _write_plugin_zip(tmp_path / "pkg.zip", wrap_dir="zip_demo")
    assert (
        await inst.install(SimpleNamespace(), str(z_path), name="zip_demo", allow_local=True)
        is True
    )
    assert "plugins.zip_demo" in loaded

    # 远程 HTTP 归档 + sha256 校验（不匹配拒绝，匹配成功）
    valid_zip = z_path.read_bytes()
    valid_sha = sha256_file(z_path)

    async def _fake_dl(_url: str, dest: Path) -> bool:
        dest.write_bytes(valid_zip)
        return True

    monkeypatch.setattr(inst, "_download_archive", _fake_dl)
    assert (
        await inst.install(
            SimpleNamespace(),
            "https://example.com/pkg.zip",
            name="http_bad",
            expected_sha256="0" * 64,
        )
        is False
    )
    assert (
        await inst.install(
            SimpleNamespace(),
            "https://example.com/pkg.zip",
            name="http_ok",
            expected_sha256=valid_sha,
        )
        is True
    )
    assert "plugins.http_ok" in loaded

    # 远程 git：拒绝 file:// 与私网；允许安全 https 并经 mock clone 成功
    assert await inst.install(SimpleNamespace(), "git+file:///tmp/repo") is False
    assert await inst.install(SimpleNamespace(), "https://127.0.0.1/repo.git") is False

    async def _fake_git(cmd: list[str]) -> bool:
        dest = Path(cmd[-1])
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "__init__.py").write_text("# git\n", encoding="utf-8")
        return True

    monkeypatch.setattr("bot.plugin.ssrf.is_private_url", lambda _url: False)
    monkeypatch.setattr(inst, "_run_subprocess", _fake_git)
    assert (
        await inst.install(SimpleNamespace(), "https://example.com/repo.git", name="git_ok") is True
    )
    assert "plugins.git_ok" in loaded

    # 不支持协议
    assert await inst.install(SimpleNamespace(), "ftp://example.com/x.zip") is False


async def test_remove_normal_merged_purge_and_traversal(tmp_path, monkeypatch):
    inst, _, unloaded = _make_installer()

    # 1) 分离目录：purge=False 删代码保留数据；purge=True 全删并调 cleanup_dependencies
    pdir = tmp_path / "plugins"
    droot = tmp_path / "data"
    code_dir = pdir / "alpha"
    data_dir = droot / "plugins" / "alpha"
    code_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    monkeypatch.setattr("bot.paths.plugins_dir", lambda: pdir)
    monkeypatch.setattr("bot.paths.data_root", lambda: droot)

    cleaned: list[str] = []
    monkeypatch.setattr("bot.plugin.deps.cleanup_dependencies", lambda name: cleaned.append(name))

    await inst.remove("alpha", purge=False)
    assert "alpha" in unloaded
    assert not code_dir.exists()
    assert data_dir.exists()

    code_dir.mkdir(parents=True)
    await inst.remove("alpha", purge=True)
    assert not code_dir.exists()
    assert not data_dir.exists()
    assert cleaned == ["alpha"]

    # 2) 实例模式（代码与数据重合）：purge=False 仅卸载不删文件
    merged_root = tmp_path / "inst"
    merged_dir = merged_root / "plugins" / "beta"
    merged_dir.mkdir(parents=True)
    monkeypatch.setattr("bot.paths.plugins_dir", lambda: merged_root / "plugins")
    monkeypatch.setattr("bot.paths.data_root", lambda: merged_root)

    await inst.remove("beta", purge=False)
    assert merged_dir.exists()

    # 3) 路径穿越拒绝
    with pytest.raises(PluginInstallError, match="非法插件删除路径"):
        await inst.remove("../outside", purge=True)
