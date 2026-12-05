"""第 57 轮：检查 Lua 5.3 的 `...` 使用是否在 vararg 函数作用域内。

事故：第 57 轮把
    pcall(function() return self:UpdateApText(...) end)
写进热更文件，xLua 加载时报
    [string "3060/CommonAudioController"]:467: cannot use '...' outside a vararg function
**整包热更加载失败**，所有守卫静默失效。lua_balance.py 只做括号平衡，PASS。

算法（比上一版可靠）：
  · 先把源码里的字符串/注释抹成空白，保持行号；
  · 逐 token 扫描，维护一个「块栈」：
      - 'function' 压入 vararg 标记（看头部参数表是否含 ...）
      - 'if'/'for'/'while'/'do'/'repeat' 压入非 function 块（vararg 标记继承栈顶）
      - 'end'/'until' 弹出
  · 遇到 '...' 时，若当前栈顶（或任意外层，因为 vararg 可向上查找）
    存在 vararg=true 的函数 → 合法；否则报错。
  关键点：`...` 只能在其**直接外层**的 vararg 函数内使用；但 Lua 实际允许
  闭包捕获外层 vararg（5.3 起不再允许 —— 严格说是 "cannot use '...' outside
  a vararg function"，闭包里也不可用）。这里按**严格 5.3** 判定：
  只要最近一层 function 不是 vararg 就报错。

用法: python tools/lua_vararg_check.py <file.lua>
"""
import re
import sys
import io

# 词法：按出现顺序扫描
TOKEN = re.compile(
    r"--\[\[.*?\]\]"           # 长注释（跨行由 re.S 处理）
    r"|--[^\n]*"               # 行注释
    r"|\"(?:\\.|[^\"\\])*\""   # 双引号串
    r"|'(?:\\.|[^'\\])*'"      # 单引号串
    r"|\b(?:function|end|if|then|elseif|else|for|while|do|repeat|until|local|return)\b"
    r"|\.\.\."
    r"|[^\s]",
    re.S,
)


def mask_source(src):
    """把注释与字符串替换为等长空白，保证 token 位置与行号不变。"""
    def repl(m):
        t = m.group(0)
        if t.startswith("--"):
            return re.sub(r"[^\n]", " ", t)
        if t[:1] in "\"'":
            return " " * len(t)  # 整个字符串抹掉（内容不可能有意义）
        return t
    return TOKEN.sub(repl, src)


def main(path):
    src = io.open(path, encoding="utf-8", errors="replace").read()
    masked = mask_source(src)
    # 行号索引
    line_starts = [0]
    for i, ch in enumerate(masked):
        if ch == "\n":
            line_starts.append(i + 1)
    import bisect

    def line_of(pos):
        return bisect.bisect_right(line_starts, pos)

    # 栈元素：{'kind': 'function'|'block', 'vararg': bool, 'pos': int}
    stack = []
    pending_function = None  # 刚读到 function，等待参数表
    mask_until = -1          # 参数表区间（区间内的 ... 是声明，不是使用）
    problems = []

    for m in TOKEN.finditer(masked):
        tok = m.group(0)
        pos = m.start()
        if pos < mask_until:
            continue
        if tok == "function":
            # 直接从原文找函数名之后第一个 '(' 及匹配 ')'（参数表无嵌套括号）
            lp = masked.find("(", pos)
            rp = masked.find(")", lp + 1) if lp >= 0 else -1
            args = src[lp + 1:rp] if (lp >= 0 and rp > lp) else ""
            vararg = "..." in args
            stack.append({"kind": "function", "vararg": vararg, "pos": pos})
            if lp >= 0 and rp > lp:
                mask_until = rp + 1  # 参数表内的 ... 是声明，跳过
            continue
        if tok in ("if", "for", "while", "repeat"):
            parent = stack[-1]["vararg"] if stack else False
            stack.append({"kind": "block", "vararg": parent, "pos": pos})
            continue
        if tok == "do":
            # `for ... do` 已由 for 压栈；`do ... end` 独立块
            parent = stack[-1]["vararg"] if stack else False
            stack.append({"kind": "block", "vararg": parent, "pos": pos})
            continue
        if tok in ("end", "until"):
            if stack:
                stack.pop()
            continue
        if tok == "...":
            cur = stack[-1] if stack else None
            ok = cur is not None and cur["kind"] == "function" and cur["vararg"]
            if not ok:
                problems.append((line_of(pos), "use of '...' outside a vararg function"))
    if problems:
        print("FAIL")
        for ln, msg in problems:
            print("  line %d: %s" % (ln, msg))
        return 1
    print("PASS (no '...' scope violation)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
