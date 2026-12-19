from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from .core import CACHE_PREFIX, CacheLocator

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PreviewError(RuntimeError):
    pass


class PreviewExtractor:
    def __init__(self, cache: CacheLocator, preview_dir: str | Path):
        self.cache = cache
        self.preview_dir = Path(preview_dir)
        self.preview_dir.mkdir(parents=True, exist_ok=True)

    def cached_preview(self, entry: dict[str, Any]) -> Path | None:
        key = str(entry.get("file", ""))
        if not key:
            return None
        p = self.preview_dir / f"{key}.png"
        return p if p.is_file() else None

    def extract(self, entry: dict[str, Any]) -> Path:
        key = str(entry.get("file", ""))
        if not key:
            raise PreviewError("索引条目没有 file 键。")
        existing = self.cached_preview(entry)
        if existing:
            return existing
        source = self.cache.locate(entry)
        if source.path is None:
            raise PreviewError("本地缓存中不存在该资源。")
        try:
            with source.path.open("rb") as stream:
                data = stream.read()
        except OSError as exc:
            raise PreviewError(f"读取缓存失败：{exc}") from exc

        target = self.preview_dir / f"{key}.png"
        if data.startswith(PNG_SIGNATURE):
            target.write_bytes(data)
            return target
        if data.startswith(CACHE_PREFIX):
            data = data[4:]

        try:
            import UnityPy  # type: ignore
        except Exception as exc:
            raise PreviewError("缺少 UnityPy。请运行 Setup_Optional_Dependencies.bat 安装预览依赖。") from exc

        try:
            env = UnityPy.load(io.BytesIO(data))
            wanted = Path(str(entry.get("name", ""))).stem.lower()
            candidates = []
            for obj in env.objects:
                type_name = getattr(getattr(obj, "type", None), "name", "")
                if type_name not in {"Texture2D", "Sprite"}:
                    continue
                try:
                    asset = obj.read()
                    image = getattr(asset, "image", None)
                    if image is None:
                        continue
                    object_name = str(getattr(asset, "m_Name", "") or "").lower()
                    score = 2 if wanted and wanted in object_name else 0
                    candidates.append((score, image.copy()))
                except Exception:
                    continue
            if not candidates:
                raise PreviewError("资源包中没有可导出的 Texture2D / Sprite。")
            candidates.sort(key=lambda x: x[0], reverse=True)
            image = candidates[0][1]
            image.save(target, format="PNG")
            return target
        except PreviewError:
            raise
        except Exception as exc:
            raise PreviewError(f"Unity 贴图解析失败：{type(exc).__name__}: {exc}") from exc
