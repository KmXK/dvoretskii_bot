from steward.framework import text as tg
from steward.framework.text import expandable as spoiler_block, spoiler as spoiler_inline


def escape_markdown(text: str) -> str:
    return (
        text.replace("_", "\\_")
        .replace("*", "\\*")
        .replace("`", "\\`")
        .replace("[", "\\[")
    )


def format_lined_list[T](items: list[tuple[T, str]], delimiter: str = ". "):
    width = max((len(str(key)) for key, _ in items), default=0)
    return tg.join(*(tg.join(tg.code(str(key).rjust(width)), delimiter, value)
                     for key, value in items), sep="\n")


def union_lists[T](lists: list[list[T] | T]) -> list[T]:
    result = []
    for x in lists:
        if isinstance(x, list):
            result.extend(x)
        else:
            result.append(x)
    print(result)
    return result
