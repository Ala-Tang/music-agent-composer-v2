"""Skills：按需加载的能力包（Agent Skills 规范，https://agentskills.io/specification）。

每个 skill 是 skills/<name>/SKILL.md：开头的 YAML frontmatter 写 name 和 description，
正文是具体做法。加载分三层（progressive disclosure，渐进式披露）：
1. 只把每个 skill 的 name 和 description（每个约 100 个 token）放进系统提示词；
2. 模型觉得用得上时调用 load_skill(name)，这时才把正文放进上下文；
3. 正文里提到的更多资料，需要时再读（这里的 skill 没有附带额外文件）。

和“把所有说明都塞进系统提示词”相比，用不上的说明不占上下文。这对应第二轮实验的结论：
模型用不上的工具定义白白占 token，说明文字也一样。

规范里的校验规则（这里照着实现）：name 必填，最多 64 个字符，只能是小写字母、数字和连字符，
并且和目录名一致；description 必填，最多 1024 个字符，要写清做什么、什么时候用；
正文建议少于 500 行。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    path: Path


class SkillError(ValueError):
    pass


def parse_skill(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise SkillError(f"{path}: SKILL.md must start with YAML frontmatter")
    try:
        _, front, body = text.split("---", 2)
    except ValueError as exc:
        raise SkillError(f"{path}: frontmatter is not closed with ---") from exc
    meta = yaml.safe_load(front) or {}
    name, description = meta.get("name"), meta.get("description")
    problems = []
    if not isinstance(name, str) or not name:
        problems.append("name is required")
    elif len(name) > 64 or not _NAME_RE.match(name):
        problems.append("name must be at most 64 lowercase letters, digits and single hyphens")
    elif name != path.parent.name:
        problems.append(f"name '{name}' must match the directory name '{path.parent.name}'")
    if not isinstance(description, str) or not description.strip():
        problems.append("description is required")
    elif len(description) > 1024:
        problems.append("description must be at most 1024 characters")
    body = body.strip()
    if body.count("\n") >= 500:
        problems.append("body should be under 500 lines")
    if problems:
        raise SkillError(f"{path}: " + "; ".join(problems))
    return Skill(name=name, description=description.strip(), body=body, path=path)


def load_skills(directory: Path = SKILLS_DIR) -> dict[str, Skill]:
    skills = {}
    for path in sorted(directory.glob("*/SKILL.md")):
        skill = parse_skill(path)
        skills[skill.name] = skill
    return skills


def catalog(skills: dict[str, Skill]) -> str:
    """第一层：只有名字和说明，放进系统提示词。"""
    if not skills:
        return ""
    lines = [
        "Skills are available. Each one is a short guide for a specific kind of problem. "
        "When a problem matches a skill's description, call load_skill with its name before editing:"
    ]
    lines += [f"- {s.name}: {s.description}" for s in skills.values()]
    return "\n".join(lines)


LOAD_SKILL_SPEC: dict[str, Any] = {
    "name": "load_skill",
    "description": "Load the full guide of one skill listed in the system prompt, by name.",
    "input_schema": {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "The skill's name"}},
        "required": ["name"],
        "additionalProperties": False,
    },
    "strict": True,
}


def read_skill(skills: dict[str, Skill], name: str):
    """第二层：模型要用时才把正文交给它。"""
    from composer.tools import ToolResult

    skill = skills.get(name)
    if skill is None:
        return ToolResult(f"no skill named '{name}'; available: {sorted(skills)}", is_error=True)
    return ToolResult(skill.body)
