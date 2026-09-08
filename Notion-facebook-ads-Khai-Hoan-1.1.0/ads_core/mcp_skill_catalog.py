from __future__ import annotations

import base64
import hashlib
import mimetypes
from pathlib import Path
from typing import Any


SKILL_NAMESPACE = "khai-hoan-ads"
SKILL_NAME = "khai-hoan-meta-ads-planning"
SKILL_URI = f"skill://{SKILL_NAMESPACE}/{SKILL_NAME}/SKILL.md"
MAX_TEXT_RESOURCE_BYTES = 1024 * 1024
MAX_BINARY_RESOURCE_BYTES = 1024 * 1024
MAX_SKILL_FILE_BYTES = 256 * 1024
MAX_SKILL_TOTAL_BYTES = 5 * 1024 * 1024


class McpSkillCatalogError(ValueError):
    pass


def _skill_root(app_dir: Path) -> Path:
    return (Path(app_dir) / "skills" / SKILL_NAME).resolve()


def _resource_paths(app_dir: Path) -> tuple[Path, ...]:
    root = _skill_root(app_dir)
    skill_file = root / "SKILL.md"
    references = sorted((root / "references").glob("*.md"))
    agent_files = sorted((root / "agents").glob("*.yaml"))
    assets = sorted(
        path
        for path in (root / "assets").glob("*")
        if path.is_file() and path.suffix.casefold() in {".png", ".svg"}
    )
    paths = (skill_file, *agent_files, *references, *assets)
    if not skill_file.is_file():
        raise McpSkillCatalogError("Không tìm thấy bộ kỹ năng Meta Ads đã duyệt.")
    if skill_file.stat().st_size > MAX_SKILL_FILE_BYTES:
        raise McpSkillCatalogError("SKILL.md vượt quá 256 KiB.")
    total_size = 0
    for path in paths:
        resolved = path.resolve()
        if root not in resolved.parents or not resolved.is_file():
            raise McpSkillCatalogError("Tài nguyên skill không hợp lệ.")
        if resolved.stat().st_size > MAX_BINARY_RESOURCE_BYTES:
            raise McpSkillCatalogError(f"Tài nguyên skill vượt quá 1 MiB: {resolved.name}")
        total_size += resolved.stat().st_size
    if total_size > MAX_SKILL_TOTAL_BYTES:
        raise McpSkillCatalogError("Tổng tài nguyên skill vượt quá 5 MiB.")
    return tuple(path.resolve() for path in paths)


def _resource_uri(root: Path, path: Path) -> str:
    relative = path.relative_to(root).as_posix()
    return f"skill://{SKILL_NAMESPACE}/{SKILL_NAME}/{relative}"


def _parse_frontmatter(content: str) -> dict[str, str]:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        raise McpSkillCatalogError("SKILL.md thiếu front matter.")
    values: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, separator, raw_value = line.partition(":")
        key = key.strip()
        if not separator or not key or key in values:
            raise McpSkillCatalogError("Front matter của SKILL.md không hợp lệ.")
        value = raw_value.strip().strip('"').strip("'")
        if not value:
            raise McpSkillCatalogError("Front matter của SKILL.md có giá trị rỗng.")
        values[key] = value
    else:
        raise McpSkillCatalogError("SKILL.md chưa đóng front matter.")
    if values.get("name") != SKILL_NAME or not values.get("description"):
        raise McpSkillCatalogError("Tên hoặc mô tả skill không khớp thư mục đã duyệt.")
    return values


def _sha256(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def build_skill_entry(app_dir: Path) -> dict[str, Any]:
    root = _skill_root(app_dir)
    paths = _resource_paths(app_dir)
    skill_text = paths[0].read_text(encoding="utf-8")
    resources = [
        {
            "uri": _resource_uri(root, path),
            "digest": _sha256(path.read_bytes()),
        }
        for path in paths
    ]
    return {
        "uri": SKILL_URI,
        "frontmatter": _parse_frontmatter(skill_text),
        "resources": resources,
    }


def list_skills(app_dir: Path, params: Any) -> dict[str, Any]:
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise McpSkillCatalogError("skills/list params phải là object.")
    if params.get("cursor") not in {None, ""}:
        raise McpSkillCatalogError("Cursor skill không hợp lệ.")
    return {"skills": [build_skill_entry(app_dir)]}


def get_skill(app_dir: Path, params: Any) -> dict[str, Any]:
    if not isinstance(params, dict) or str(params.get("uri") or "") != SKILL_URI:
        raise McpSkillCatalogError("Không tìm thấy skill được yêu cầu.")
    return {"skill": build_skill_entry(app_dir)}


def read_skill_resource(app_dir: Path, params: Any) -> dict[str, Any]:
    requested_uri = str(params.get("uri") or "") if isinstance(params, dict) else ""
    root = _skill_root(app_dir)
    resources = {_resource_uri(root, path): path for path in _resource_paths(app_dir)}
    path = resources.get(requested_uri)
    if path is None:
        raise McpSkillCatalogError("Không tìm thấy tài nguyên skill được yêu cầu.")
    data = path.read_bytes()
    suffix = path.suffix.casefold()
    mime_type = mimetypes.guess_type(path.name)[0] or (
        "application/yaml" if suffix in {".yaml", ".yml"} else "application/octet-stream"
    )
    if suffix in {".md", ".svg", ".yaml", ".yml"}:
        if len(data) > MAX_TEXT_RESOURCE_BYTES:
            raise McpSkillCatalogError("Tài nguyên văn bản skill vượt quá 1 MiB.")
        try:
            content: dict[str, Any] = {
                "uri": requested_uri,
                "mimeType": mime_type,
                "text": data.decode("utf-8"),
            }
        except UnicodeDecodeError as exc:
            raise McpSkillCatalogError("Tài nguyên văn bản skill không phải UTF-8.") from exc
    else:
        content = {
            "uri": requested_uri,
            "mimeType": mime_type,
            "blob": base64.b64encode(data).decode("ascii"),
        }
    return {"contents": [content]}
