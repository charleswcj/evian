# ============================================
# 第 1 步：导入必要的模块
# ============================================
from typing import TypedDict
from langgraph.graph import StateGraph, START, END


# ============================================
# 第 2 步：定义 State（状态）—— 图中流转的数据结构
# ============================================
class State(TypedDict):
    """
    State 是图中所有节点共享的数据结构。
    使用 TypedDict 定义，提供类型安全和 IDE 提示。

    这里定义了两个字段：
    - name: 用户输入的名字
    - greeting: 生成的问候语（初始为空）
    """
    name: str
    greeting: str


# TypedDict 是 Python 的类型提示工具，它定义了字典中每个键对应的值类型。
# LangGraph 用 TypedDict 来声明 State 的结构，这样 IDE 可以自动补全字段名，
# 也能在编写代码时检查类型错误。

# ============================================
# 第 3 步：定义 Node（节点）—— 执行具体操作的函数
# ============================================
def greet(state: State) -> dict:
    """
    节点函数签名规则：
    - 参数：接收当前 State 作为输入
    - 返回值：返回一个 dict，包含要更新的 State 字段

    注意：只需返回要更新的字段，不需要返回完整 State！
    LangGraph 会自动将返回值合并到当前 State 中。
    """
    print(f"   [greet 节点] 收到名字: {state['name']}")
    # 从 State 中读取 name，生成问候语，返回更新
    return {"greeting": f"你好, {state['name']}!"}


# ============================================
# 第 4 步：构建 Graph（图）—— 把节点和边组合起来
# ============================================
# 创建 StateGraph 构建器，传入 State 类型
builder = StateGraph(State)

# 注册节点：给 greet 函数起名为 "greet"
builder.add_node("greet", greet)

# 添加边（流程控制）：
# START → greet → END
# 表示从图入口开始，执行 greet 节点，然后结束
builder.add_edge(START, "greet")
builder.add_edge("greet", END)

# 编译图：将构建器"冻结"为可执行的图对象
graph = builder.compile()

# ============================================
# 第 5 步：运行 Graph
# ============================================
print("=== 执行 Graph ===")
# invoke() 方法传入初始状态，返回最终状态
result = graph.invoke({"name": "小明"})
print(f"=== 结果: {result['greeting']}")

# ============================================
# 运行输出：
# === 执行 Graph ===
#    [greet 节点] 收到名字: 小明
# === 结果: 你好, 小明!
# ============================================
