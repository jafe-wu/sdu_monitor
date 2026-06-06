"""写入 Obsidian Vault —— 从微信反向添加待办事项"""
import os
from datetime import datetime

VAULT = "/root/obsidian-vault"
DIARY_DIR = os.path.join(VAULT, "日记-每日代办")


def _ensure_dir(path):
    os.makedirs(path, exist_ok=True)


def _obsidian_date(date_str):
    """"2026-05-30" → 2026/05/30.md"""
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return dt.strftime("%Y/%m/%d")


def _obsidian_frontmatter(date_str, weekday_cn):
    """生成日记文件的 Obsidian frontmatter"""
    return f"""---
tags: [日记]
created: {date_str}
---

## 今日待办

"""


def _weekday_cn(date_str):
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    return ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][dt.weekday()]


def add_todo(date_str, todo_text):
    """
    向指定日期的日记文件中添加待办事项。
    如果文件不存在，自动创建（带模板）。

    参数:
        date_str: "2026-05-30"
        todo_text: "完成电路作业"

    返回:
        (success: bool, message: str, file_path: str)
    """
    # 校验日期
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return False, f"日期格式错误: {date_str}，需要 YYYY-MM-DD", ""

    # 构建路径
    subpath = _obsidian_date(date_str)  # 2026/05/30
    file_path = os.path.join(DIARY_DIR, f"{subpath}.md")

    todo_line = f"- [ ] {todo_text}\n"

    if os.path.exists(file_path):
        # 文件存在 → 追加到 ## 今日待办 下面
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()

        if "## 今日待办" in content:
            # 在 ## 今日待办 段落末尾插入
            lines = content.split("\n")
            new_lines = []
            in_todo_section = False
            inserted = False

            for i, line in enumerate(lines):
                new_lines.append(line)
                if line.startswith("## 今日待办"):
                    in_todo_section = True
                    continue
                if in_todo_section:
                    # 当下一个 ## 标题出现时，todo 段落结束
                    if line.startswith("## ") and not inserted:
                        new_lines.insert(len(new_lines) - 1, todo_line)
                        inserted = True
                        in_todo_section = False
                    # 如果是最后一行也插入
                    elif i == len(lines) - 1 and not inserted:
                        new_lines.append(todo_line)
                        inserted = True

            if not inserted:
                # 兜底：文件有 ## 今日待办 但格式特殊，追加到末尾
                new_lines.append(todo_line)

            content = "\n".join(new_lines)
        else:
            # 没有 ## 今日待办 标题，添加到末尾
            content += f"\n{todo_line}"

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)

        return True, f"已追加到 {subpath}.md", file_path

    else:
        # 文件不存在 → 创建
        _ensure_dir(os.path.dirname(file_path))
        weekday = _weekday_cn(date_str)
        frontmatter = _obsidian_frontmatter(date_str, weekday)

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(frontmatter)
            f.write(todo_line)
            f.write("\n## 学习记录\n- \n\n## 反思\n- \n")

        return True, f"已创建 {subpath}.md 并添加待办", file_path


def list_todos(date_str):
    """读取指定日期的待办列表"""
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return None, f"日期格式错误: {date_str}"

    subpath = _obsidian_date(date_str)
    file_path = os.path.join(DIARY_DIR, f"{subpath}.md")

    if not os.path.exists(file_path):
        return [], f"该日期尚无日记文件 ({subpath}.md)"

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    todos = []
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith("- [ ]"):
            todos.append({"text": stripped[5:].strip(), "done": False})
        elif stripped.startswith("- [x]") or stripped.startswith("- [X]"):
            todos.append({"text": stripped[5:].strip(), "done": True})

    return todos, file_path
