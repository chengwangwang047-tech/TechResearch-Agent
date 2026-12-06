
import json
from budget import call_llm
from state import ResearchState


def generate_plan(state: ResearchState) -> list[str]:
    question = state.question
    messages = [
        {
            "role": "system",
            "content": (
                "你是一名技术调研助手。"
                "请将用户问题拆分为1到3个研究要点。"
                "私有项目实现先查本地知识库，通用技术原理使用公开资料，必要时混合检索。"
                "把需要核实但资料可能缺失的规则列为信息缺口，不预设结论。"
                '只返回JSON对象，格式为：{"plan": ["要点1", "要点2"]}。'
                "不要输出Markdown代码块或其他解释。"
            )
        },
        {
            "role": "user",
            "content": question
        }
    ]

    response = call_llm(state, messages)
    content = response["message"]["content"]

    data = json.loads(content)
    plan = data.get("plan") if isinstance(data, dict) else None

    if not isinstance(plan, list) or not 1 <= len(plan) <= 3:
        raise ValueError("研究计划格式错误")

    if not all(isinstance(item, str) and item.strip() for item in plan):
        raise ValueError("研究要点必须是非空字符串")

    return plan
