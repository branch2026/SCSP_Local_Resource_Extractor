from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

FILE_KEY_RE = re.compile(r"^[A-Z2-7]{26}$")
CACHE_PREFIX = b"\xBA\x01\x00\x00"


class DataError(ValueError):
    """Invalid or incompatible SCSP metadata."""


def read_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        with p.open("r", encoding="utf-8-sig") as f:
            value = json.load(f)
    except json.JSONDecodeError as exc:
        raise DataError(f"JSON 格式错误：{p.name}（第 {exc.lineno} 行，第 {exc.colno} 列）") from exc
    except OSError as exc:
        raise DataError(f"无法读取文件：{p}\n{exc}") from exc
    if not isinstance(value, dict):
        raise DataError(f"JSON 根节点必须是对象：{p.name}")
    return value


def load_index(path: str | Path) -> dict[str, Any]:
    data = read_json(path)
    if data.get("schema") != 1:
        raise DataError(f"不支持的索引 schema：{data.get('schema')!r}，当前只支持 schema=1。")
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise DataError("索引缺少 entries 数组。请导入 SCSP Resource Indexer 生成的 scsp-index.json。")
    by_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_file: dict[str, dict[str, Any]] = {}
    valid = 0
    invalid_keys = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        rid = str(entry.get("id") or "")
        name = str(entry.get("name") or "")
        file_key = str(entry.get("file") or "")
        if rid:
            by_id[rid] = entry
        if name:
            by_name[name].append(entry)
            by_name[Path(name).name].append(entry)
        if FILE_KEY_RE.fullmatch(file_key):
            by_file[file_key] = entry
            valid += 1
        else:
            invalid_keys += 1
    if not entries:
        raise DataError("索引 entries 为空。")
    if valid == 0:
        raise DataError("索引中没有有效的 26 位 Base32 file 键，文件可能不是 SCSP Resource Indexer 的索引。")
    data["_by_id"] = by_id
    data["_by_name"] = by_name
    data["_by_file"] = by_file
    data["_valid_file_keys"] = valid
    data["_invalid_file_keys"] = invalid_keys
    data["_source_path"] = str(Path(path).resolve())
    return data


def load_wardrobe(path: str | Path) -> dict[str, Any]:
    data = read_json(path)
    records = data.get("records")
    sets = data.get("sets", [])
    if not isinstance(records, list) or not isinstance(sets, list):
        raise DataError("换装数据必须包含 records 和 sets 数组。")
    allowed = {"dress", "hair", "accessory"}
    for row in records:
        if not isinstance(row, dict) or row.get("group") not in allowed:
            continue
        row.setdefault("models", [])
        row.setdefault("textures", [])
        row.setdefault("appearance_prefabs", [])
        row.setdefault("materials", [])
    data["_source_path"] = str(Path(path).resolve())
    return data


def load_character_names(path: str | Path | None) -> tuple[dict[str, str], str | None]:
    if not path:
        return {}, None
    data = read_json(path)
    chars = data.get("characters", {})
    if not isinstance(chars, dict):
        return {}, data.get("resource_version")
    return {str(k).zfill(2): str(v) for k, v in chars.items()}, data.get("resource_version")


def identifier_key(value: Any) -> str:
    """Normalize mixed numeric/string MasterData IDs without coercing named IDs to int."""
    if value is None:
        return ""
    text = str(value).strip()
    if text.isdecimal():
        return str(int(text))
    return text.casefold()


def wardrobe_record_key(group: Any, record_id: Any) -> tuple[str, str]:
    return (str(group or "").strip().casefold(), identifier_key(record_id))


def build_wardrobe_lookup(records: Iterable[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Build an O(1) lookup for outfit parts; handles IDs like headwear-21-15400."""
    result: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        if isinstance(record, dict):
            result[wardrobe_record_key(record.get("group"), record.get("id"))] = record
    return result


def find_wardrobe_record(
    lookup: dict[tuple[str, str], dict[str, Any]], group: Any, record_id: Any
) -> dict[str, Any] | None:
    return lookup.get(wardrobe_record_key(group, record_id))


def version_match(index: dict[str, Any], wardrobe: dict[str, Any] | None) -> bool | None:
    if not wardrobe:
        return None
    return str(index.get("resource_version", "")) == str(wardrobe.get("resource_version", ""))


def safe_name(value: str, max_len: int = 100) -> str:
    value = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", str(value)).strip(" ._")
    return (value or "unnamed")[:max_len]


def classify_type(entry: dict[str, Any]) -> str:
    t = str(entry.get("type", "")).lower().lstrip(".")
    name = str(entry.get("name", "")).lower()
    if t in {"png", "jpg", "jpeg", "tga", "bmp", "webp", "texture", "sprite"}:
        return "图片/贴图"
    if t in {"prefab", "mesh", "fbx", "obj", "model"} or "m_dress_" in name or "m_hair_" in name:
        return "模型/Prefab"
    if t in {"anim", "controller", "overridecontroller", "avatar"}:
        return "动作/动画"
    if t in {"acb", "awb", "wav", "ogg", "mp3", "m4a"}:
        return "音频"
    if t in {"unity", "scene", "bytes", "assetbundle"} or name.endswith(".unity"):
        return "场景/Unity"
    if t in {"mat", "shader", "compute", "cginc"}:
        return "材质/Shader"
    return "其他"


@dataclass(frozen=True)
class CacheResult:
    path: Path | None
    status: str
    actual_size: int | None = None
    expected_size: int | None = None
    has_prefix: bool = False


class CacheLocator:
    """Resolve catalog Base32 keys against the DMM LocalLow cache."""

    def __init__(self, root: str | Path | None):
        self.root = Path(root).expanduser() if root else None
        self._memo: dict[str, CacheResult] = {}

    def set_root(self, root: str | Path | None) -> None:
        self.root = Path(root).expanduser() if root else None
        self._memo.clear()

    def locate(self, entry: dict[str, Any]) -> CacheResult:
        key = str(entry.get("file", ""))
        if key in self._memo:
            return self._memo[key]
        expected = int(entry.get("size", 0) or 0)
        if not self.root or not self.root.is_dir() or not FILE_KEY_RE.fullmatch(key):
            result = CacheResult(None, "missing", None, expected, False)
            self._memo[key] = result
            return result
        candidates = [self.root / key, self.root / key[:2] / key, self.root / key[:2] / key[2:]]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            result = CacheResult(None, "missing", None, expected, False)
        else:
            actual = path.stat().st_size
            try:
                with path.open("rb") as stream:
                    prefix = stream.read(4) == CACHE_PREFIX
            except OSError:
                prefix = False
            exact = actual == expected
            prefixed = prefix and actual == expected + 4
            result = CacheResult(path, "cached" if exact or prefixed else "size_mismatch", actual, expected, prefix)
        self._memo[key] = result
        return result

    def clear(self) -> None:
        self._memo.clear()


class ResourceCatalog:
    def __init__(self, index: dict[str, Any]):
        self.index = index
        self.entries: list[dict[str, Any]] = index["entries"]
        self.by_id: dict[str, dict[str, Any]] = index["_by_id"]
        self.by_name: dict[str, list[dict[str, Any]]] = index["_by_name"]
        self.by_file: dict[str, dict[str, Any]] = index["_by_file"]

    def resolve(self, reference: str, source: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        ref = str(reference or "").strip()
        if not ref:
            return None, "empty"
        if ref in self.by_id:
            return self.by_id[ref], "exact_id"
        matches = self.by_name.get(ref, [])
        unique = {str(e.get("id")): e for e in matches if e.get("id")}
        if len(unique) == 1:
            return next(iter(unique.values())), "exact_name"
        if len(unique) > 1:
            return None, "ambiguous_name"
        if source:
            catalog = str(source.get("catalog", ""))
            qualified = f"{catalog}/{ref}" if catalog else ref
            if qualified in self.by_id:
                return self.by_id[qualified], "same_catalog"
        base = Path(ref).name
        matches = self.by_name.get(base, [])
        unique = {str(e.get("id")): e for e in matches if e.get("id")}
        if len(unique) == 1:
            return next(iter(unique.values())), "unique_basename"
        if len(unique) > 1:
            return None, "ambiguous_basename"
        return None, "not_found"

    def dependency_closure(self, roots: Iterable[dict[str, Any]], max_items: int = 10000) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        queue = deque(roots)
        seen: set[str] = set()
        resolved: list[dict[str, Any]] = []
        unresolved: list[dict[str, str]] = []
        while queue:
            entry = queue.popleft()
            rid = str(entry.get("id") or entry.get("file") or "")
            if not rid or rid in seen:
                continue
            seen.add(rid)
            if len(seen) > max_items:
                unresolved.append({"reference": "<dependency-limit>", "reason": f"依赖数量超过安全上限 {max_items}"})
                break
            resolved.append(entry)
            for dep in entry.get("dependencies", []) or []:
                target, reason = self.resolve(str(dep), entry)
                if target:
                    queue.append(target)
                else:
                    unresolved.append({"reference": str(dep), "reason": reason, "from": rid})
        return resolved, unresolved


def wardrobe_references(record: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for field in ("models", "textures", "appearance_prefabs", "materials"):
        for item in record.get(field, []) or []:
            if isinstance(item, dict):
                ref = item.get("id") or item.get("name")
            else:
                ref = item
            if ref:
                refs.append(str(ref))
    if record.get("icon"):
        refs.append(str(record["icon"]))
    return list(dict.fromkeys(refs))


def export_entries(
    catalog: ResourceCatalog,
    cache: CacheLocator,
    entries: Iterable[dict[str, Any]],
    output_dir: str | Path,
    label: str,
    include_dependencies: bool = True,
) -> dict[str, Any]:
    roots = list(entries)
    if include_dependencies:
        resolved, unresolved = catalog.dependency_closure(roots)
    else:
        resolved, unresolved = roots, []
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    bundles_dir = out / "bundles"
    unity_dir = out / "unity"
    bundles_dir.mkdir(exist_ok=True)
    unity_dir.mkdir(exist_ok=True)
    copied, missing, mismatched = [], [], []
    for entry in resolved:
        result = cache.locate(entry)
        if result.path is None:
            missing.append({"id": entry.get("id"), "file": entry.get("file"), "name": entry.get("name")})
            continue
        key = str(entry.get("file"))
        base = safe_name(str(entry.get("name") or entry.get("id") or key))
        target = bundles_dir / f"{base}__{key}.cache"
        if not target.exists():
            shutil.copy2(result.path, target)
        normalized = None
        try:
            with result.path.open("rb") as stream:
                head = stream.read(4)
            if head == CACHE_PREFIX:
                normalized = unity_dir / f"{base}__{key}.unity3d"
                if not normalized.exists():
                    with result.path.open("rb") as src, normalized.open("wb") as dst:
                        src.seek(4)
                        shutil.copyfileobj(src, dst)
        except OSError:
            pass
        if result.status == "size_mismatch":
            mismatched.append({"id": entry.get("id"), "expected": result.expected_size, "actual": result.actual_size})
        copied.append({
            "id": entry.get("id"), "name": entry.get("name"), "type": entry.get("type"),
            "file": key, "expected_size": result.expected_size, "actual_size": result.actual_size,
            "cache_file": str(target.relative_to(out)),
            "unity_file": str(normalized.relative_to(out)) if normalized else None,
        })
    manifest = {
        "tool": "SCSP Local Resource Extractor",
        "schema": 1,
        "label": label,
        "game_version": catalog.index.get("game_version"),
        "resource_version": catalog.index.get("resource_version"),
        "dependency_count": len(resolved),
        "copied_count": len(copied),
        "missing_count": len(missing),
        "size_mismatch_count": len(mismatched),
        "unresolved_dependencies": unresolved,
        "missing_resources": missing,
        "size_mismatches": mismatched,
        "resources": copied,
    }
    (out / "export-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
