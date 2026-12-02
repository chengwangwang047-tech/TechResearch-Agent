from unittest.mock import patch
from agent import run_agent

fake_response = {
    "message": {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_001",
                "type": "function",
                "function": {
                    "name": "search",
                    "arguments": '{"query":"Redis"}'
                }
            }
        ]
    },
    "finish_reason": "tool_calls",
    "usage": {
        "total_tokens": 100
    }
}

with patch("agent.chat", return_value=fake_response) as mock_chat:
    with patch("agent.execute_tool",
               return_value={"results": []}) as mock_tool:

        result = run_agent(
            "测试无限循环",
            max_rounds=2,
            max_model_calls=5,
            max_tool_calls=10
        )

        print("\n最终结果：", result)
        print("模型调用次数：", mock_chat.call_count)
        print("工具调用次数：", mock_tool.call_count)

        assert mock_chat.call_count == 3
        assert mock_tool.call_count == 2
        assert "轮数上限" in result

        print("测试通过")
from agent import execute_tool

cases = [
    ("search", '{"query": ""}'),
    ("search", '{"query": 123}'),
    ("search", '{}'),
    ("search", '{"query":'),
    ("delete_file", '{}'),
    ("fetch", '{"url": ""}')
]

for name, arguments in cases:
    tool_call = {
        "id": "test_call",
        "type": "function",
        "function": {
            "name": name,
            "arguments": arguments
        }
    }

    result = execute_tool(tool_call)

    print(name, arguments, "=>", result)

    assert "error" in result

print("非法工具与参数测试全部通过")