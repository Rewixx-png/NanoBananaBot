"""Live Telegram status formatting and progress tracking for the ReAct agent."""

import html
import time
from typing import Tuple

TOOL_STATUS: dict[str, str] = {
    "think": "Формулирую план",
    "web_search": "Веб-поиск",
    "scrape_url": "Читаю страницу",
    "fetch_json": "Запрашиваю данные",
    "generate_project": "Генерирую проект",
    "list_image_models": "Запрашиваю модели",
    "generate_image": "Рисую",
    "search_and_send_image": "Ищу картинку",
    "download_image": "Скачиваю картинку",
    "search_and_send_video": "Ищу видео",
    "download_video": "Скачиваю видео",
    "text_to_speech": "Озвучиваю",
    "run_python": "Запускаю Python",
    "analyze_audio": "Анализирую аудио",
    "analyze_image": "Анализирую фото",
    "run_shell": "Выполняю команду",
    "playwright_browse": "Открываю браузер",
    "write_file": "Записываю файл",
    "read_bot_logs": "Читаю логи бота",
    "read_file": "Читаю файл",
    "calculate": "Считаю",
    "translate": "Перевожу",
    "qr_code": "Генерирую QR",
    "create_file": "Создаю файл",
    "send_workspace_file": "Отправляю файл",
    "send_with_buttons": "Отправляю кнопки",
    "reply": "Формулирую ответ",
}

DETAIL_FIELDS: dict[str, str] = {
    "web_search": "query", "scrape_url": "url", "fetch_json": "url",
    "generate_project": "prompt", "playwright_browse": "url",
    "write_file": "path", "read_file": "path",
    "create_file": "filename", "send_workspace_file": "path",
    "run_shell": "command", "run_python": "code",
    "generate_image": "prompt", "search_and_send_image": "query",
    "search_and_send_video": "query", "download_video": "url",
    "download_image": "url", "calculate": "expression",
    "translate": "target_language",
}

THINK_STAGES_INITIAL = (
    (0, "Формулирую план", "Анализирую запрос и выбираю инструменты"),
    (6, "Продумываю решение", "Разбираю задачу и структуру ответа"),
    (15, "Пишу код и собираю ответ", "Генерирую содержимое и аргументы инструмента"),
    (30, "Собираю большой ответ", "Дописываю логику и проверяю структуру"),
    (60, "Финализирую генерацию", "Упаковываю результат для отправки"),
)

THINK_STAGES_FOLLOWUP = (
    (0, "Анализирую результат", "Обрабатываю данные от инструмента"),
    (6, "Готовлю следующий шаг", "Решаю, нужны ли ещё действия или финальный ответ"),
    (15, "Формирую итоговый ответ", "Собираю результат для отправки"),
)


def extract_user_task_preview(raw_task: str) -> str:
    """Strip injected chat history / reply metadata headers from task for status display."""
    text = str(raw_task or "").strip()
    if "[Конец истории]" in text:
        text = text.split("[Конец истории]", 1)[1].strip()
    if "[Новый запрос/правки пользователя:]" in text:
        text = text.split("[Новый запрос/правки пользователя:]", 1)[1].strip()
    while text.startswith("[") and "]\n" in text:
        text = text.split("]\n", 1)[1].strip()
    cleaned = " ".join(text.split())
    if len(cleaned) > 96:
        cleaned = cleaned[:95] + "…"
    return cleaned


class AgentStatusTracker:
    """Encapsulates live status rendering, streaming progress, and completed step log."""

    def __init__(self, raw_task: str):
        self.task_preview = extract_user_task_preview(raw_task)
        self.last_tool: str = "think"
        self.last_args: dict = {}
        self.current_substatus: str = ""
        self.completed_steps: list[str] = []
        now = time.monotonic()
        self.start_ts: float = now
        self.step_ts: float = now

    def reset_step_timer(self) -> None:
        self.step_ts = time.monotonic()
        self.current_substatus = ""

    def clean_detail(self, name: str, args: dict) -> str:
        detail = str(args.get(DETAIL_FIELDS.get(name, ""), "")).strip()
        detail = " ".join(detail.split())
        if len(detail) > 120:
            detail = detail[:119] + "…"
        return detail

    def _active_think_stage(self) -> Tuple[str, str]:
        step_elapsed = int(time.monotonic() - self.step_ts)
        stages = THINK_STAGES_FOLLOWUP if self.completed_steps else THINK_STAGES_INITIAL
        chosen_label, chosen_hint = stages[0][1], stages[0][2]
        for threshold, lbl, hint in stages:
            if step_elapsed >= threshold:
                chosen_label, chosen_hint = lbl, hint
        return chosen_label, chosen_hint

    def fmt_status(self, name: str, args: dict) -> str:
        label = TOOL_STATUS.get(name, name.replace("_", " "))
        elapsed = int(time.monotonic() - self.start_ts)
        minutes, seconds = divmod(elapsed, 60)
        duration = f"{minutes}м {seconds}с" if minutes else f"{seconds}с"
        detail = self.clean_detail(name, args)
        stage_hint = ""
        if name == "think":
            label, stage_hint = self._active_think_stage()
            if not detail:
                detail = f"Задача: {self.task_preview}" if (self.task_preview and not self.completed_steps) else stage_hint
        lines: list[str] = list(self.completed_steps[-5:])
        lines.append(f"<b>{html.escape(label)}</b>")
        if detail:
            lines.append(f"└ <i>{html.escape(detail)}</i>")
        if name == "think" and stage_hint and detail != stage_hint and not self.current_substatus:
            lines.append(f"└ <i>{html.escape(stage_hint)}</i>")
        if self.current_substatus:
            if "<pre>" in self.current_substatus or "<code>" in self.current_substatus:
                lines.append(self.current_substatus)
            else:
                sub_clean = " ".join(self.current_substatus.split())
                if sub_clean and sub_clean != detail and sub_clean != label:
                    lines.append(f"└ <i>{html.escape(sub_clean[:140])}</i>")
        lines.append(f"<i>Работаю · {duration}</i>")
        return "\n".join(lines)

    def on_llm_progress(self, info: dict) -> None:
        if info.get("retry_attempt"):
            tok = info.get("max_tokens", 0)
            self.current_substatus = f"Расширяю лимит до {tok // 1024}К токенов и продолжаю генерацию…"
            return
        t_name = str(info.get("tool_name") or "").strip()
        t_args = info.get("tool_args") if isinstance(info.get("tool_args"), dict) else {}
        args_chars = int(info.get("args_chars") or 0)
        content_chars = int(info.get("content_chars") or 0)
        reasoning_chars = int(info.get("reasoning_chars") or 0)
        if t_name and t_name in TOOL_STATUS:
            self.last_tool = t_name
            if t_args:
                self.last_args = t_args
            if args_chars > 80:
                kb = args_chars / 1024.0
                size_str = f"{kb:.1f} КБ" if kb >= 1.0 else f"{args_chars} симв."
                if t_name in ("create_file", "write_file", "generate_project", "run_python"):
                    self.current_substatus = f"Пишу код в реальном времени ({size_str})…"
                elif t_name == "reply":
                    self.current_substatus = f"Пишу текст ответа ({size_str})…"
                else:
                    self.current_substatus = f"Передаю параметры ({size_str})…"
        elif content_chars > 40:
            self.last_tool = "reply"
            self.current_substatus = f"Пишу ответ ({content_chars} симв.)…"
        elif reasoning_chars > 0:
            self.current_substatus = f"Размышляю над решением ({reasoning_chars} симв.)…"

    def record_completed(self, name: str, args: dict) -> None:
        if name in ("think", "reply"):
            return
        label = TOOL_STATUS.get(name, name.replace("_", " "))
        detail = self.clean_detail(name, args)
        if len(detail) > 48:
            detail = detail[:47] + "…"
        suffix = f": <i>{html.escape(detail)}</i>" if detail else ""
        self.completed_steps.append(f"✓ {html.escape(label)}{suffix}")
