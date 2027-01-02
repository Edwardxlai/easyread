"""设置页的保存类接口（POST）。server.py 按路径转过来，每个函数收请求体、返回要回给页面的 JSON。"""
from __future__ import annotations

from urllib.parse import urlsplit

from ..chat import answer_styles, chat_models
from ..app import config
from ..app.api_keys import resolve, saved_keys
from ..engines import engines, openai_api
from ..translate import figure_images, langs, instructions, prompt_style
from ..app.i18n import tr


def save_config(patch: dict) -> dict:
    patch.pop("answer_prompts", None)  # Template changes use their own endpoint.
    patch.pop("translation_prompt_default", None)
    patch.pop("translation_prompt_effective", None)
    patch.pop("translation_extra", None)  # Task-only instructions must never become global.
    if "translation_prompt" in patch:
        patch["translation_prompt"] = prompt_style.validate(patch["translation_prompt"])
    if "translate_figure_text" in patch and type(patch["translate_figure_text"]) is not bool:
        raise ValueError("translate_figure_text must be a boolean")
    if "translation_instructions" in patch:
        patch["translation_instructions"] = instructions.validate(patch["translation_instructions"])
    patch.pop("library_dir", None)
    if "page_cap" in patch and (type(patch["page_cap"]) is not int or patch["page_cap"] < 0):
        raise ValueError(tr("页数确认上限必须是非负整数"))
    if "paper_concurrency" in patch and (type(patch["paper_concurrency"]) is not int
                                         or not 1 <= patch["paper_concurrency"] <= 4):
        raise ValueError(tr("同时翻译的论文数必须是 1 到 4 的整数"))
    if "target" in patch:
        patch["target"] = langs.valid(patch["target"])
    if isinstance(patch.get("openai"), dict):
        patch["openai"] = config.with_key(patch["openai"])
    if "figure_images" in patch:
        options = patch["figure_images"]
        if not isinstance(options, dict):
            raise ValueError("figure_images must be an object")
        if "enabled" in options and type(options["enabled"]) is not bool:
            raise ValueError("figure_images.enabled must be a boolean")
        if options.pop("inline", False):
            raise ValueError(tr("译图服务已变化，请刷新后重试"))
        if "provider" in options and options["provider"] not in figure_images.PROVIDERS:
            raise ValueError("figure_images.provider must be one of " + ", ".join(figure_images.PROVIDERS))
        for key in ("base_url", "api_key", "model"):
            if key in options:
                if not isinstance(options[key], str):
                    raise ValueError(f"figure_images.{key} must be a string")
                options[key] = options[key].strip()
        if options.get("base_url"):
            url = urlsplit(options["base_url"])
            if url.scheme not in ("http", "https") or not url.netloc or url.username or url.password:
                raise ValueError(tr("译图接口地址必须是 HTTP 或 HTTPS 地址"))
        if "timeout" in options and (type(options["timeout"]) is not int or options["timeout"] <= 0):
            raise ValueError("figure_images.timeout must be a positive integer")
        patch["figure_images"] = config.with_key(options, "figure_images")
    return {"config": config.public(config.save(patch))}


def save_answer_template(body: dict) -> dict:
    action = body.get("action", "create")
    key = body.get("id")
    if action not in ("create", "update", "delete") or not answer_styles.custom_id(key):
        raise ValueError(tr("无效的回答方式"))
    row = None if action == "delete" else answer_styles.validate_prompts({"templates": [body]})["templates"][0]
    with config.write_lock:
        saved = config.load()["answer_prompts"]
        entries = {t["id"]: t for t in saved["templates"]}
        existing = entries.get(key)
        if existing == row:
            return saved
        if (action == "create" and existing is not None) or (action == "update" and existing is None):
            raise ValueError(tr("模板已变更，请重新打开模板管理"))
        if action != "create" and "previous" in body and body["previous"] != existing:
            raise ValueError(tr("模板已变更，请重新打开模板管理"))
        if action == "delete":
            del entries[key]
            if saved["default"] == key:
                saved["default"] = answer_styles.DEFAULT
        else:
            entries[key] = row
        saved["templates"] = list(entries.values())
        config.save({"answer_prompts": saved})
        return saved


def save_chat_models(body: dict) -> dict:
    """保存“问 AI”的名单和默认模型；或面板里只改默认。"""
    patch = {}
    if "models" in body:
        patch["models"] = chat_models.sanitize(body["models"])
    if body.get("default"):
        patch["default"] = str(body["default"])
    full = {"chat": patch}
    if isinstance(body.get("keys"), dict):  # 设置里给某家 API 填的 Key，和翻译那边共用
        keys = saved_keys(config.load()["openai"])
        keys.update({str(k): str(v).strip() for k, v in body["keys"].items() if v and not str(v).startswith("••••")})
        full["openai"] = {"keys": keys}
    config.save(full)
    return chat_models.listing(config.load())


def test_engine(body: dict) -> dict:
    cfg = config.load()
    if body.get("engine"):
        cfg["engine"] = body["engine"]
    return engines.test(cfg)


def list_models(body: dict) -> dict:
    """设置页“获取模型列表”：{base_url, preset, api_key}；Key 留空或打码时用这家已存的。"""
    key = str(body.get("api_key") or "").strip()
    if not key or key.startswith("••••"):
        key = resolve(config.load()["openai"], str(body.get("preset") or ""), str(body.get("base_url") or ""))
    try:
        return {"ok": True, "models": openai_api.models({"base_url": body.get("base_url"), "api_key": key})}
    except engines.EngineError as e:
        return {"ok": False, "message": str(e)[:300]}


POST = {"/api/config": save_config, "/api/chat/models": save_chat_models,
        "/api/chat/templates": save_answer_template,
        "/api/config/test": test_engine, "/api/models/list": list_models}
