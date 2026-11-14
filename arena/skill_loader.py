"""Skill Loader（角色設定載入器）：讀 skills/ 底下的 Markdown，組成每位玩家的 system prompt。"""
from pathlib import Path


def parse_md(path):
    """讀一份 Markdown，拆成 (frontmatter dict, 內文)。只支援簡單的 key: value 和 [a, b] 清單。"""
    text = Path(path).read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        for line in fm.strip().splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                value = [v.strip() for v in value[1:-1].split(",") if v.strip()]
            meta[key.strip()] = value
    return meta, body.strip()


class SkillLoader:
    def __init__(self, root="skills"):
        self.root = Path(root)

    def build_prompt(self, role, persona=None):
        """共用規則 + 角色 skill（+ 個性 skill）→ 一份 system prompt。"""
        _, common = parse_md(self.root / "common" / "SKILL.md")
        meta, role_body = parse_md(self.root / "roles" / f"{role}.md")
        parts = [common, role_body]
        if persona:
            _, persona_body = parse_md(self.root / "personas" / f"{persona}.md")
            parts.append(persona_body)
        return "\n\n---\n\n".join(parts), meta
