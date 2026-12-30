from pydantic import ValidationError
from dotenv import load_dotenv
import json
import time
import logging

import anthropic

from .assistant_tools import TOOLS, TOOLS_MAP
from .agent_settings import AnthropicSettings, BudgetAnthropic


load_dotenv()

logger = logging.getLogger('Anthropic')


def format_errors(error: ValidationError) -> str:
    # форматування повідомлення про помилку при валідації аргументів
    lines = []
    for err in error.errors():
        field = ".".join(str(p) for p in err["loc"]) or "(корінь)"
        lines.append(f"- поле {field}: {err['msg']}")
    return "\n".join(lines)


def execute_tool(user, tool_name: str, tool_input: dict) -> dict:
    # виклик інструменту

    # валідація tool name
    tool = TOOLS_MAP.get(tool_name)
    if tool is None:
        raise ValueError(f"Unknown tool: {tool_name}")

    args_validate = tool["validation"]
    tool_function = tool["function"]

    # валідація аргументів
    try:
        args_validate.model_validate(tool_input)
    except ValidationError as e:
        raise ValueError("Invalid tool arguments:\n" + format_errors(e))

    # безпосередньо виклик інструменту
    if tool["need_user_info"]:
        return tool_function(user, **tool_input)
    else:
        return tool_function(**tool_input)


def validate_response(res):
    stop_reason = res.stop_reason

    if stop_reason in ["end_turn", "tool_use"]:
        return
    elif stop_reason == "refusal":
        return f"{stop_reason}: {res.stop_details}"
    else:
        return stop_reason


def get_response_text(res) -> str:
    # отримання тексту відповіді
    return "".join(
        block.text for block in res.content if block.type == "text"
    )


def send_message(messages_history, system_text=None):
    client = anthropic.Anthropic(timeout=30.0, max_retries=2)

    try:
        response = client.messages.create(
            model=AnthropicSettings.MODEL,
            max_tokens=AnthropicSettings.MAX_TOKENS,
            system=system_text if system_text else AnthropicSettings.SYSTEM,
            tools=TOOLS if system_text is None else [],
            messages=messages_history,
            tool_choice=AnthropicSettings.TOOL_CHOICE,
        )
    except anthropic.RateLimitError:
        logger.warning("Rate limit, спроби SDK вичерпано")
        return None
    except anthropic.APITimeoutError:
        logger.warning("Timeout запиту")
        return None
    except anthropic.APIConnectionError:
        logger.error("Проблема з мережею")
        return None
    except anthropic.InternalServerError:
        logger.error("Проблема на боці сервера")
        return None
    except anthropic.AuthenticationError:
        logger.critical("Невалідний API-ключ")
        return None
    except anthropic.BadRequestError:
        logger.critical("Некоректний запит")
        return None
    except anthropic.APIStatusError as e:
        logger.error("Помилка API: %s %s", e.status_code, e.message)
        return None

    return response


def serialize_content(content) -> list[dict]:
    """Блоки відповіді моделі перетворює в прості словники (для JSONField і для повторного надсилання)."""
    return [block.model_dump(exclude_none=True) for block in content]


def strip_thinking(messages: list[dict]) -> list[dict]:
    cleaned = []
    for m in messages:
        if m["role"] == "assistant" and isinstance(m["content"], list):
            content = [b for b in m["content"] if b.get("type") not in {"thinking", "redacted_thinking"}]
            if not content:        # повідомлення, що складалось лише з міркування
                continue
            cleaned.append({**m, "content": content})
        else:
            cleaned.append(m)
    return cleaned


def summary_history(messages: list[dict]):
    """
    Підсумовування історії повідомлень, якщо кількість ходів перевищує MAX_TURNS_IN_CONTEXT.
    Хід починається зі звичайного текстового повідомлення користувача.
    """
    starts = [i for i, m in enumerate(messages)
              if m["role"] == "user" and isinstance(m["content"], str)]

    # зберігаємо останній хід
    last_turn_messages = messages[starts[-1]:]

    # чистимо повідомлення від міркувань
    messages = messages[:starts[-1]]
    messages = strip_thinking(messages)

    if len(starts) <= AnthropicSettings.MAX_TURNS_IN_CONTEXT:
        messages.extend(last_turn_messages)
        return {
            "messages": messages,
            "input_tokens": 0,
            "output_tokens": 0,
            "time": 0.0,
        }

    messages.append({"role": "user", "content": "Зроби підсумок усіх попередніх повідомлень"})

    summary_start = time.monotonic()

    response = send_message(messages, AnthropicSettings.SUMMARY_HISTORY_SYSTEM)

    summary_time = time.monotonic() - summary_start

    if not response:
        logger.error("Summary history: error")
        return

    # валідація відповіді

    response_validate_error = validate_response(response)

    if response_validate_error or response.stop_reason == "tool_use":
        logger.warning(f"Summary history: Invalid response")
        return

    # обробка відповіді
    res_messages = messages[-1:]
    res_messages.append({"role": "assistant", "content": serialize_content(response.content)})
    res_messages = strip_thinking(res_messages)
    res_messages.extend(last_turn_messages)

    # підрахунок токенів

    input_tokens = response.usage.input_tokens
    output_tokens = response.usage.output_tokens
    cost = (input_tokens * AnthropicSettings.PRICE_IN + output_tokens * AnthropicSettings.PRICE_OUT) / 1_000_000

    logger.info(f"Summary history: input tokens: {input_tokens}")
    logger.info(f"Summary history: output tokens: {output_tokens}")
    logger.info(f"Summary history: cost (Anthropic): {cost}")

    return {
        "messages": res_messages,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "time": summary_time,
    }


def run_agent(user, message: str, history: list[dict] | None = None) -> dict | None:
    """
    Відповідає за надсилання запитів до Anthropic і отримання відповіді
    (виклик необхідних інструментів та надсилання результатів їх виконання).
    В history передається історія діалогу (якщо є).
    """

    if not isinstance(message, str):
        raise TypeError(f"run_agent: message must be str. got {type(message)}")

    logger.info(f'User: {message}')

    messages_history = list(history or [])
    messages_history.append({"role": "user", "content": message})

    total_input_tokens = total_output_tokens = 0
    total_time = 0.0

    summary_res = summary_history(messages_history)
    if not summary_res:
        return

    total_input_tokens += summary_res["input_tokens"]
    total_output_tokens += summary_res["output_tokens"]
    total_cost = (total_input_tokens * AnthropicSettings.PRICE_IN +
                  total_output_tokens * AnthropicSettings.PRICE_OUT) / 1_000_000
    total_time += summary_res["time"]

    if total_cost > BudgetAnthropic.max_cost_usd:
        logger.warning("Budget: exceeded max_cost_usd")
        return
    if total_time > BudgetAnthropic.max_seconds:
        logger.warning("Budget: timeout")
        return None

    messages_history = summary_res["messages"]

    for i in range(BudgetAnthropic.max_steps):
        time_started = time.monotonic()

        response = send_message(messages_history)

        total_time += time.monotonic() - time_started
        if total_time > BudgetAnthropic.max_seconds:
            logger.warning("Budget: timeout")
            return None

        if not response:
            # якщо виникла помилка при запиті
            return

        # підрахунок токенів

        total_input_tokens += response.usage.input_tokens
        total_output_tokens += response.usage.output_tokens

        total_cost = (total_input_tokens * AnthropicSettings.PRICE_IN +
                      total_output_tokens * AnthropicSettings.PRICE_OUT) / 1_000_000

        if total_cost > BudgetAnthropic.max_cost_usd:
            logger.warning("Budget: exceeded max_cost_usd")
            return

        # валідація відповіді

        response_validate_error = validate_response(response)

        if response_validate_error:
            logger.warning(f"Invalid response {response_validate_error}")
            return

        # обробка відповіді
        messages_history.append({"role": "assistant", "content": serialize_content(response.content)})

        if response.stop_reason == "end_turn":
            break

        if i == BudgetAnthropic.max_steps - 1:
            # якщо це був останній запит з дозволеної кількості і потрібне виконання інструменту - завершуємо
            logger.warning(f"Tool use limit. Content: {response.content}")
            return

        # викликаємо інструменти та записуємо результат
        results = []
        tool_blocks = [b for b in response.content if b.type == "tool_use"]
        for idx, block in enumerate(tool_blocks):
            if idx > AnthropicSettings.MAX_TOOL_CALLS_PER_RESPONSE:
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": "Ліміт викликів за один крок перевищено. Повтори запит пізніше або звузь його.",
                    "is_error": True,
                })
                continue
            try:
                output = execute_tool(user, block.name, block.input)
            except (TypeError, ValueError) as e:
                logger.error(f"tool {block.name} with {block.input} ERROR: {e}")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": f"ERROR: {e}",
                    "is_error": True,
                })
                continue
            except Exception as e:
                # якщо виникла помилка, яка не пов'язана з валідацією аргументів -
                # немає сенсу робити наступні запити
                logger.error(f"tool {block.name} with {block.input} ERROR: {e}")
                return
            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(output, ensure_ascii=False),
            })
            logger.info(f"Toll {block.name} result: {output}")

        messages_history.append({"role": "user", "content": results})

    # отримання тексту відповіді

    response_text = get_response_text(response)

    if not response_text:
        logger.warning(f"No response text. Content: {response.content}")
        return

    logger.info(f'response: {response_text}')
    logger.info(f"total input tokens: {total_input_tokens}")
    logger.info(f"total output tokens: {total_output_tokens}")
    logger.info(f"cost (Anthropic): {total_cost}")
    AnthropicSettings.cost.cost_anthropic += total_cost
    logger.info(f"Total cost (Assistant): {AnthropicSettings.cost.total}")
    AnthropicSettings.cost.reset_result()

    return {"text": response_text, "messages": messages_history}
