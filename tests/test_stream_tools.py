import os
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
import litellm

def run():
    messages = [{"role": "user", "content": "I need you to use get_project_outline and read_file tools sequentially right now. Do not ask for permission."}]
    tools = [{
        "type": "function",
        "function": {
            "name": "get_project_outline",
            "description": "Gets outline",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}}
            }
        }
    }]
    
    response = litellm.completion(
        model="ollama/qwen3.5:4b", # Or whatever model is running
        messages=messages,
        tools=tools,
        stream=True,
        api_base="http://127.0.0.2:11434"
    )
    
    for chunk in response:
        delta = chunk.choices[0].delta # type: ignore
        if hasattr(delta, "tool_calls") and delta.tool_calls:
            for tc in delta.tool_calls:
                idx = getattr(tc, "index", "MISSING")
                id_ = getattr(tc, "id", "MISSING")
                func = getattr(tc, "function", None)
                name = getattr(func, "name", "MISSING") if func else "MISSING"
                args = getattr(func, "arguments", "MISSING") if func else "MISSING"
                print(f"ToolCall chunk -> idx: {idx}, id: {id_}, name: {name}, args: {args}")
        else:
            print(f"Content chunk -> {getattr(delta, 'content', None)} | {getattr(delta, 'reasoning_content', None)}")

if __name__ == "__main__":
    run()
